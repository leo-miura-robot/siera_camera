#!/usr/bin/env python3
"""
カメラせどりアシスタント - ローカルWebサーバー

ダッシュボードを配信 + eBay検索APIプロキシを提供
Seleniumでebayのページを取得し、パースした結果をJSONで返す

Usage:
    python3 server.py              # http://localhost:8080 で起動
    python3 server.py --port 9090  # ポート指定
"""

import os
import sys
import re
import json
import time
import argparse
import threading
import socket
from http.server import HTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, quote

os.environ["PYTHONUNBUFFERED"] = "1"

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PROJECT_DIR)

# Selenium (遅延インポート)
_driver = None
_driver_lock = threading.Lock()


def create_driver():
    """Seleniumドライバーを新規作成"""
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options

    print("[SERVER] Chrome起動中...", flush=True)
    options = Options()
    options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--window-size=1920,1080")
    options.add_argument("--lang=en-US")
    options.add_argument(
        "--user-agent=Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)

    driver = webdriver.Chrome(options=options)
    driver.execute_cdp_cmd(
        "Page.addScriptToEvaluateOnNewDocument",
        {"source": "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"}
    )
    print("[SERVER] Chrome起動完了", flush=True)
    return driver


def parse_ebay_page(page_source: str) -> list[dict]:
    """eBayの検索結果HTMLをパースして商品リストを返す"""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(page_source, "lxml")
    items = []

    # パターン1: s-item (従来)
    for el in soup.select("li.s-item, div.s-item__wrapper"):
        title_el = el.select_one("span[role='heading'], .s-item__title span, .s-item__title")
        price_el = el.select_one("span.s-item__price")
        link_el = el.select_one("a.s-item__link")
        img_el = el.select_one("img.s-item__image-img, img")

        if not title_el or not price_el:
            continue

        title = title_el.get_text(strip=True)
        if title.lower().startswith("shop on ebay") or not title:
            continue

        price_text = price_el.get_text(strip=True)
        price_usd = _extract_price_usd(price_text)
        if price_usd is None or price_usd < 30:
            continue

        items.append({
            "title": title,
            "price_usd": price_usd,
            "price_text": price_text,
            "url": link_el.get("href", "") if link_el else "",
            "image": (img_el.get("src", "") or img_el.get("data-src", "")) if img_el else "",
        })

    # パターン2: s-card (新しいUI)
    if not items:
        for el in soup.select("[class*='s-card']"):
            # カード内のリンク
            link_el = el.select_one("a[href*='ebay.com/itm/'], a[href*='/itm/']")
            if not link_el:
                continue

            # タイトル
            title_el = el.select_one("[class*='title'] span, [class*='title']")
            title = ""
            if title_el:
                title = title_el.get_text(strip=True)
            if not title:
                title = link_el.get_text(strip=True)
            if not title or len(title) < 3:
                continue

            # 価格
            price_text = ""
            price_usd = None
            # テキスト全体から価格を探す
            card_text = el.get_text(" ", strip=True)

            # USD
            usd_m = re.search(r'\$([\d,]+\.?\d*)', card_text)
            if usd_m:
                price_text = "$" + usd_m.group(1)
                try:
                    price_usd = float(usd_m.group(1).replace(",", ""))
                except ValueError:
                    pass

            # JPY (円)
            if price_usd is None:
                jpy_m = re.search(r'([\d,]+)\s*円', card_text)
                if jpy_m:
                    try:
                        jpy = float(jpy_m.group(1).replace(",", ""))
                        price_usd = round(jpy / 150.0, 2)
                        price_text = jpy_m.group(0)
                    except ValueError:
                        pass

            if price_usd is None or price_usd < 30:
                continue

            img_el = el.select_one("img")
            image = ""
            if img_el:
                image = img_el.get("src", "") or img_el.get("data-src", "")

            items.append({
                "title": title[:200],
                "price_usd": price_usd,
                "price_text": price_text,
                "url": link_el.get("href", ""),
                "image": image,
            })

    # パターン3: 汎用フォールバック - item links
    if not items:
        for link_el in soup.select("a[href*='/itm/']"):
            href = link_el.get("href", "")
            if "/itm/" not in href:
                continue

            parent = link_el.find_parent(["li", "div"])
            if not parent:
                continue

            title = link_el.get_text(strip=True)
            if not title or len(title) < 5:
                img = link_el.select_one("img")
                if img:
                    title = img.get("alt", "")
            if not title or len(title) < 5:
                continue

            # 親要素テキストから価格抽出
            parent_text = parent.get_text(" ", strip=True)
            price_usd = None
            price_text = ""

            usd_m = re.search(r'\$([\d,]+\.?\d*)', parent_text)
            if usd_m:
                try:
                    price_usd = float(usd_m.group(1).replace(",", ""))
                    price_text = "$" + usd_m.group(1)
                except ValueError:
                    pass

            if price_usd is None:
                jpy_m = re.search(r'([\d,]+)\s*円', parent_text)
                if jpy_m:
                    try:
                        jpy = float(jpy_m.group(1).replace(",", ""))
                        price_usd = round(jpy / 150.0, 2)
                        price_text = jpy_m.group(0)
                    except ValueError:
                        pass

            if price_usd is None or price_usd < 30:
                continue

            img_el = parent.select_one("img")
            image = ""
            if img_el:
                image = img_el.get("src", "") or img_el.get("data-src", "")

            # 重複チェック
            if not any(i["url"] == href for i in items):
                items.append({
                    "title": title[:200],
                    "price_usd": price_usd,
                    "price_text": price_text,
                    "url": href,
                    "image": image,
                })

    return items


def _extract_price_usd(text: str):
    """テキストからUSD価格を抽出"""
    # "$1,234.56"
    m = re.search(r'\$([\d,]+\.?\d*)', text)
    if m:
        try:
            return float(m.group(1).replace(",", ""))
        except ValueError:
            return None

    # "32,826 円"
    m = re.search(r'([\d,]+)\s*円', text)
    if m:
        try:
            jpy = float(m.group(1).replace(",", ""))
            return round(jpy / 150.0, 2)
        except ValueError:
            return None

    return None


def fetch_ebay_results(keyword: str) -> dict:
    """Seleniumでebay検索結果を取得してパース"""
    try:
        driver = create_driver()
    except Exception as e:
        return {"error": f"Chrome起動エラー: {str(e)}", "items": []}

    url = (
        f"https://www.ebay.com/sch/i.html?"
        f"_nkw={quote(keyword)}&LH_Complete=1&LH_Sold=1"
        f"&_sacat=31388&_ipg=120&_udlo=50"
        f"&LH_LocatedIn=1&_salic=104"  # 所在国: 日本のみ
    )

    try:
        print(f"[SERVER] eBay検索: {keyword}", flush=True)
        driver.get(url)
        time.sleep(5)

        page_source = driver.page_source

        if "checking your browser" in page_source.lower():
            print("[SERVER] ボットチェック検出、追加待機...", flush=True)
            time.sleep(8)
            page_source = driver.page_source

        items = parse_ebay_page(page_source)
        print(f"[SERVER] → {len(items)}件取得", flush=True)

        return {
            "keyword": keyword,
            "url": url,
            "count": len(items),
            "items": items,
        }
    except Exception as e:
        print(f"[SERVER] エラー: {e}", flush=True)
        return {"error": str(e), "keyword": keyword, "items": []}
    finally:
        try:
            driver.quit()
        except Exception:
            pass


def fetch_mercari_results(keyword: str) -> dict:
    """Seleniumでメルカリ検索結果を取得してパース"""
    try:
        driver = get_driver()
    except Exception as e:
        return {"error": f"Chrome起動エラー: {str(e)}", "items": []}

    url = (
        f"https://jp.mercari.com/search?"
        f"keyword={quote(keyword)}&status=on_sale&category_id=79"
        f"&order=desc&sort=created_time"
    )

    try:
        print(f"[MERCARI] 検索: {keyword}", flush=True)
        driver.get(url)
        time.sleep(5)  # SPA読み込み待ち

        # ページソース取得
        html = driver.page_source
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "lxml")

        items = []
        seen_ids = set()

        # メルカリのアイテムリンクを探す
        item_links = soup.select('a[href*="/item/m"]')
        print(f"[MERCARI] リンク数: {len(item_links)}", flush=True)

        for link in item_links:
            href = link.get("href", "")
            id_match = re.search(r'/item/(m\w+)', href)
            if not id_match:
                continue
            item_id = id_match.group(1)
            if item_id in seen_ids:
                continue
            seen_ids.add(item_id)

            # タイトル取得
            title = ""
            img = link.select_one("img")
            if img:
                title = img.get("alt", "")
            if not title:
                title = link.get("aria-label", "")
            if not title:
                all_text = link.get_text(strip=True)
                if all_text:
                    title = all_text[:100]
            if not title:
                continue

            # 価格取得
            price_jpy = None
            spans = link.find_all(["span", "p", "div"])
            for span in spans:
                text = span.get_text(strip=True)
                if "¥" in text or "￥" in text:
                    cleaned = re.sub(r'[¥￥,\s円]', '', text)
                    try:
                        val = int(cleaned)
                        if val >= 1000:
                            price_jpy = val
                            break
                    except ValueError:
                        pass

            if not price_jpy:
                continue

            # 画像URL
            image_url = ""
            if img:
                image_url = img.get("src", "") or img.get("data-src", "")

            item_url = f"https://jp.mercari.com{href}" if href.startswith("/") else href

            items.append({
                "id": item_id,
                "title": title,
                "price_jpy": price_jpy,
                "url": item_url,
                "image": image_url,
            })

        print(f"[MERCARI] 商品数: {len(items)}", flush=True)
        return {"items": items, "keyword": keyword}

    except Exception as e:
        print(f"[MERCARI] エラー: {e}", flush=True)
        return {"error": str(e), "items": []}
    finally:
        try:
            driver.quit()
        except Exception:
            pass


class DashboardHandler(SimpleHTTPRequestHandler):
    """ダッシュボード配信 + API エンドポイント"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=PROJECT_DIR, **kwargs)

    def do_GET(self):
        parsed = urlparse(self.path)

        # API: eBay検索
        if parsed.path == "/api/ebay-search":
            self._handle_ebay_search(parsed)
            return

        # API: 相場データ
        if parsed.path == "/api/ebay-prices":
            self._handle_get_prices()
            return

        # API: キーワード一覧
        if parsed.path == "/api/keywords":
            self._handle_get_keywords()
            return

        # API: メルカリ検索
        if parsed.path == "/api/mercari-search":
            self._handle_mercari_search(parsed)
            return

        # ルート → dashboard.html
        if parsed.path == "/":
            self.path = "/dashboard.html"

        super().do_GET()

    def do_POST(self):
        parsed = urlparse(self.path)

        if parsed.path == "/api/save-prices":
            self._handle_save_prices()
            return

        if parsed.path == "/api/keywords":
            self._handle_save_keywords()
            return

        self.send_error(404)

    def _handle_ebay_search(self, parsed):
        params = parse_qs(parsed.query)
        keyword = params.get("keyword", [""])[0]

        if not keyword:
            self._json_response({"error": "keyword required"}, 400)
            return

        result = fetch_ebay_results(keyword)
        self._json_response(result)

    def _handle_mercari_search(self, parsed):
        params = parse_qs(parsed.query)
        keyword = params.get("keyword", [""])[0]

        if not keyword:
            self._json_response({"error": "キーワードが指定されていません", "items": []})
            return

        result = fetch_mercari_results(keyword)
        self._json_response(result)

    def _handle_get_prices(self):
        filepath = os.path.join(PROJECT_DIR, "data", "ebay_prices.json")
        if os.path.exists(filepath):
            with open(filepath, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._json_response(data)
        else:
            self._json_response({"prices": [], "updated_at": ""})

    def _handle_save_prices(self):
        content_length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(content_length)

        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            self._json_response({"error": "Invalid JSON"}, 400)
            return

        os.makedirs(os.path.join(PROJECT_DIR, "data"), exist_ok=True)
        filepath = os.path.join(PROJECT_DIR, "data", "ebay_prices.json")

        # 既存データを読み込み
        existing_prices = []
        if os.path.exists(filepath):
            with open(filepath, "r", encoding="utf-8") as f:
                existing = json.load(f)
                existing_prices = existing.get("prices", [])

        # 同じキーワードのエントリを更新 or 追加
        new_entry = data.get("entry", {})
        updated = False
        for i, ep in enumerate(existing_prices):
            if (ep.get("brand") == new_entry.get("brand") and
                ep.get("category") == new_entry.get("category") and
                ep.get("keyword") == new_entry.get("keyword")):
                existing_prices[i] = new_entry
                updated = True
                break

        if not updated:
            existing_prices.append(new_entry)

        from datetime import datetime
        output = {
            "updated_at": datetime.now().isoformat(),
            "prices": existing_prices,
        }
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(output, f, ensure_ascii=False, indent=2)

        print(f"[SERVER] 相場保存: {new_entry.get('keyword')} (${new_entry.get('median_price_usd')})", flush=True)
        self._json_response({"ok": True, "total": len(existing_prices)})

    def _handle_get_keywords(self):
        filepath = os.path.join(PROJECT_DIR, "data", "keywords.json")
        if os.path.exists(filepath):
            with open(filepath, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._json_response(data)
        else:
            self._json_response({"keywords": [], "custom": True})

    def _handle_save_keywords(self):
        content_length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(content_length)
        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            self._json_response({"error": "Invalid JSON"}, 400)
            return

        os.makedirs(os.path.join(PROJECT_DIR, "data"), exist_ok=True)
        filepath = os.path.join(PROJECT_DIR, "data", "keywords.json")

        from datetime import datetime
        output = {
            "updated_at": datetime.now().isoformat(),
            "keywords": data.get("keywords", []),
        }
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(output, f, ensure_ascii=False, indent=2)

        count = len(output["keywords"])
        print(f"[SERVER] キーワード保存: {count}件", flush=True)
        self._json_response({"ok": True, "count": count})

    def _json_response(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        # APIリクエスト以外のログを抑制
        try:
            msg = str(args[0]) if args else ""
            if "/api/" in msg:
                print(f"[SERVER] {msg}", flush=True)
        except Exception:
            pass


def get_local_ip():
    """LAN IPアドレスを取得"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "不明"


def main():
    parser = argparse.ArgumentParser(description="カメラせどり ダッシュボードサーバー")
    parser.add_argument("--port", type=int, default=8080, help="ポート番号")
    args = parser.parse_args()

    local_ip = get_local_ip()
    print(f"", flush=True)
    print(f"📷 カメラせどりダッシュボード サーバー", flush=True)
    print(f"   PC:     http://localhost:{args.port}", flush=True)
    print(f"   スマホ:  http://{local_ip}:{args.port}", flush=True)
    print(f"   Ctrl+C で終了", flush=True)
    print(f"", flush=True)

    # SO_REUSEADDR: Address already in use エラー防止
    class ReusableHTTPServer(HTTPServer):
        allow_reuse_address = True

    server = ReusableHTTPServer(("0.0.0.0", args.port), DashboardHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[SERVER] 終了中...", flush=True)
    finally:
        if _driver:
            _driver.quit()
            print("[SERVER] Chrome終了", flush=True)
        server.server_close()


if __name__ == "__main__":
    main()
