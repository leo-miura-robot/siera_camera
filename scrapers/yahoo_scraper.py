"""
ヤフオク（Yahoo!オークション）スクレイパー
ヤフオクの検索結果から商品情報を取得
"""

import re
import time
import os
from typing import Optional
from urllib.parse import quote

import requests
from bs4 import BeautifulSoup

from core.models import CameraListing

# ヤフオク検索URL
YAHOO_SEARCH_URL = "https://auctions.yahoo.co.jp/search/search"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ja-JP,ja;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Referer": "https://auctions.yahoo.co.jp/",
}

# ヤフオクカテゴリID: カメラ、光学機器 > デジタルカメラ
YAHOO_CATEGORY_ID = "23336"


def build_yahoo_url(keyword: str, page: int = 1) -> str:
    """ヤフオク検索URLを構築"""
    params = {
        "p": keyword,
        "auccat": YAHOO_CATEGORY_ID,
        "va": keyword,
        "is_postage_mode": "1",
        "dest_pref_code": "13",  # 東京
        "exflg": "1",
        "b": str(1 + (page - 1) * 50),  # ページオフセット
        "n": "50",               # 1ページ50件
        "s1": "new",             # 新着順
        "o1": "d",               # 降順
    }
    query_string = "&".join(f"{k}={quote(str(v))}" for k, v in params.items())
    return f"{YAHOO_SEARCH_URL}?{query_string}"


def parse_yahoo_price(price_text: str) -> Optional[int]:
    """価格テキストから数値を抽出"""
    cleaned = re.sub(r'[,\s円]', '', price_text)
    try:
        return int(cleaned)
    except ValueError:
        return None


def scrape_yahoo(keyword: str, brand: str, category: str,
                 max_pages: int = 2, delay: float = 3.0) -> list[CameraListing]:
    """ヤフオクの検索結果をスクレイピング

    Args:
        keyword: 検索キーワード
        brand: ブランド名
        category: カテゴリ (dslr/mirrorless)
        max_pages: 最大ページ数
        delay: リクエスト間隔(秒)

    Returns:
        CameraListing のリスト
    """
    listings = []

    for page in range(1, max_pages + 1):
        url = build_yahoo_url(keyword, page)
        try:
            response = requests.get(url, headers=HEADERS, timeout=15)
            response.raise_for_status()
        except requests.RequestException as e:
            print(f"  [ERROR] ヤフオク request failed (page {page}): {e}")
            break

        soup = BeautifulSoup(response.text, "lxml")

        # ヤフオクの商品リスト要素
        items = soup.select('.Product')

        if not items:
            # フォールバック: 別のセレクタを試行
            items = soup.select('[class*="Product"], .js-product')

        if not items:
            # さらにフォールバック: aタグベースで検索
            item_links = soup.select('a[href*="page.auctions.yahoo.co.jp/jp/auction/"]')
            if not item_links:
                item_links = soup.select('a[href*="auctions.yahoo.co.jp"][href*="/auction/"]')

            for link in item_links:
                href = link.get("href", "")
                if not href:
                    continue

                # オークションIDを抽出
                auction_id_match = re.search(r'/auction/(\w+)', href)
                if not auction_id_match:
                    continue
                auction_id = auction_id_match.group(1)

                # タイトル
                title = link.get("title", "") or link.get_text(strip=True)
                if not title or len(title) < 3:
                    continue

                # 親要素から価格を探す
                parent = link.find_parent("li") or link.find_parent("div")
                price = None
                if parent:
                    price_elem = parent.select_one(
                        '[class*="price"], [class*="Price"], '
                        '.Product__priceValue, .Product__price'
                    )
                    if price_elem:
                        price = parse_yahoo_price(price_elem.get_text(strip=True))

                if not price or price < 1000:
                    continue

                # 画像URL
                image_url = ""
                img = None
                if parent:
                    img = parent.select_one("img")
                if not img:
                    img = link.select_one("img")
                if img:
                    image_url = img.get("src", "") or img.get("data-src", "")

                listing = CameraListing(
                    title=title[:200],
                    price_jpy=price,
                    url=href,
                    source="yahoo",
                    brand=brand,
                    category=category,
                    image_url=image_url,
                    listing_id=auction_id,
                )
                if not any(l.listing_id == auction_id for l in listings):
                    listings.append(listing)

            if page < max_pages:
                time.sleep(delay)
            continue

        # Product要素が見つかった場合
        for item in items:
            # タイトル取得
            title_elem = item.select_one(
                '.Product__titleLink, .Product__title a, '
                '[class*="title"] a'
            )
            if not title_elem:
                continue

            title = title_elem.get_text(strip=True)
            href = title_elem.get("href", "")

            if not title or not href:
                continue

            # オークションIDを抽出
            auction_id_match = re.search(r'/auction/(\w+)', href)
            if not auction_id_match:
                continue
            auction_id = auction_id_match.group(1)

            # 価格取得
            price = None
            price_elem = item.select_one(
                '.Product__priceValue, .Product__price, '
                '[class*="priceValue"], [class*="price"]'
            )
            if price_elem:
                price = parse_yahoo_price(price_elem.get_text(strip=True))

            if not price or price < 1000:
                continue

            # 画像URL
            image_url = ""
            img = item.select_one("img")
            if img:
                image_url = img.get("src", "") or img.get("data-src", "")

            listing = CameraListing(
                title=title[:200],
                price_jpy=price,
                url=href,
                source="yahoo",
                brand=brand,
                category=category,
                image_url=image_url,
                listing_id=auction_id,
            )
            if not any(l.listing_id == auction_id for l in listings):
                listings.append(listing)

        if page < max_pages:
            time.sleep(delay)

    return listings


def scan_yahoo(config: dict, delay: float = 3.0) -> list[CameraListing]:
    """全カメラのヤフオク出品を取得

    Args:
        config: config.yaml設定
        delay: リクエスト間隔

    Returns:
        CameraListing のリスト
    """
    cameras = config.get("cameras", {})
    all_listings = []

    for brand_key, brand_data in cameras.items():
        brand_name = brand_data.get("name", brand_key)

        for cat_key in ["dslr", "mirrorless"]:
            cat_data = brand_data.get(cat_key, {})
            keywords = cat_data.get("yahoo_keywords", [])

            cat_label = "一眼レフ" if cat_key == "dslr" else "ミラーレス"

            for keyword in keywords:
                print(f"  ヤフオク検索: [{brand_name} {cat_label}] {keyword}")
                listings = scrape_yahoo(
                    keyword=keyword,
                    brand=brand_key,
                    category=cat_key,
                    max_pages=1,
                    delay=delay,
                )
                # 重複排除して追加
                for l in listings:
                    if not any(existing.listing_id == l.listing_id for existing in all_listings):
                        all_listings.append(l)

                print(f"    → {len(listings)}件")
                time.sleep(delay)

    return all_listings


# --- スタンドアロン実行用 ---
if __name__ == "__main__":
    test_keyword = "Canon EOS 5D"
    print(f"テスト: ヤフオク検索 '{test_keyword}'")
    results = scrape_yahoo(test_keyword, "canon", "dslr", max_pages=1)
    print(f"\n取得件数: {len(results)}")
    for r in results[:5]:
        print(f"  {r.title[:50]} - ¥{r.price_jpy:,} - {r.url}")
