"""
メルカリ スクレイパー
メルカリの検索結果から商品情報を取得
"""

import re
import time
import json
import os
from typing import Optional
from datetime import datetime
from urllib.parse import quote

import requests
from bs4 import BeautifulSoup

from core.models import CameraListing

# メルカリ検索URL
MERCARI_SEARCH_URL = "https://jp.mercari.com/search"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ja-JP,ja;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Referer": "https://jp.mercari.com/",
}

# メルカリのカテゴリID
# カメラ・光学機器 > デジタルカメラ
MERCARI_CATEGORY_ID = "79"


def build_mercari_url(keyword: str, page: int = 1) -> str:
    """メルカリ検索URLを構築"""
    params = {
        "keyword": keyword,
        "status": "on_sale",         # 販売中のみ
        "category_id": MERCARI_CATEGORY_ID,
        "order": "desc",
        "sort": "created_time",      # 新着順
    }
    if page > 1:
        params["page_token"] = f"v1:{page}"

    query_string = "&".join(f"{k}={quote(str(v))}" for k, v in params.items())
    return f"{MERCARI_SEARCH_URL}?{query_string}"


def parse_mercari_price(price_text: str) -> Optional[int]:
    """価格テキストから数値を抽出"""
    # "¥12,345" や "￥12,345" や単に "12345" のような形式
    cleaned = re.sub(r'[¥￥,\s円]', '', price_text)
    try:
        return int(cleaned)
    except ValueError:
        return None


def scrape_mercari(keyword: str, brand: str, category: str,
                   max_pages: int = 2, delay: float = 3.0) -> list[CameraListing]:
    """メルカリの検索結果をスクレイピング

    Args:
        keyword: 検索キーワード
        brand: ブランド名
        category: カテゴリ (dslr/mirrorless)
        max_pages: 最大取得ページ数
        delay: リクエスト間遅延(秒)

    Returns:
        CameraListing のリスト
    """
    listings = []

    for page in range(1, max_pages + 1):
        url = build_mercari_url(keyword, page)
        try:
            response = requests.get(url, headers=HEADERS, timeout=15)
            response.raise_for_status()
        except requests.RequestException as e:
            print(f"  [ERROR] メルカリ request failed (page {page}): {e}")
            break

        soup = BeautifulSoup(response.text, "lxml")

        # 商品アイテムを検索 - メルカリのHTML構造に基づく
        # メルカリはSPAのためSSR結果を解析
        items = soup.select('[data-testid="item-cell"]')

        # フォールバック: 一般的なリンクパターンで検索
        if not items:
            items = soup.select('li[data-testid]')

        if not items:
            # さらにフォールバック: aタグでアイテムリンクを探す
            item_links = soup.select('a[href*="/item/"]')
            for link in item_links:
                href = link.get("href", "")
                if not href or "/item/m" not in href:
                    continue

                # アイテムIDを抽出
                item_id_match = re.search(r'/item/(m\w+)', href)
                if not item_id_match:
                    continue
                item_id = item_id_match.group(1)

                # タイトル取得
                title = ""
                title_elem = link.select_one('[class*="itemName"], [class*="ItemName"]')
                if title_elem:
                    title = title_elem.get_text(strip=True)
                else:
                    # aria-labelやalt等からタイトルを取得
                    img = link.select_one("img")
                    if img:
                        title = img.get("alt", "")
                    if not title:
                        title = link.get("aria-label", "")
                    if not title:
                        title = link.get_text(strip=True)[:100]

                if not title:
                    continue

                # 価格取得
                price = None
                price_elem = link.select_one('[class*="price"], [class*="Price"]')
                if price_elem:
                    price = parse_mercari_price(price_elem.get_text(strip=True))

                if not price:
                    # ページ全体から価格パターンを探す
                    price_spans = link.find_all("span")
                    for span in price_spans:
                        text = span.get_text(strip=True)
                        if "¥" in text or "￥" in text:
                            price = parse_mercari_price(text)
                            if price:
                                break

                if not price or price < 1000:
                    continue

                # 画像URL
                image_url = ""
                img = link.select_one("img")
                if img:
                    image_url = img.get("src", "") or img.get("data-src", "")

                item_url = f"https://jp.mercari.com{href}" if href.startswith("/") else href

                listing = CameraListing(
                    title=title,
                    price_jpy=price,
                    url=item_url,
                    source="mercari",
                    brand=brand,
                    category=category,
                    image_url=image_url,
                    listing_id=item_id,
                )
                # 重複チェック
                if not any(l.listing_id == item_id for l in listings):
                    listings.append(listing)

            if page < max_pages:
                time.sleep(delay)
            continue

        # data-testid ベースのアイテムが見つかった場合
        for item in items:
            link = item.select_one("a")
            if not link:
                continue

            href = link.get("href", "")
            item_id_match = re.search(r'/item/(m\w+)', href)
            if not item_id_match:
                continue
            item_id = item_id_match.group(1)

            title = ""
            title_elem = item.select_one('[class*="itemName"], [class*="ItemName"]')
            if title_elem:
                title = title_elem.get_text(strip=True)
            if not title:
                img = item.select_one("img")
                if img:
                    title = img.get("alt", "")

            price = None
            price_elem = item.select_one('[class*="price"], [class*="Price"]')
            if price_elem:
                price = parse_mercari_price(price_elem.get_text(strip=True))

            if not title or not price or price < 1000:
                continue

            image_url = ""
            img = item.select_one("img")
            if img:
                image_url = img.get("src", "") or img.get("data-src", "")

            item_url = f"https://jp.mercari.com{href}" if href.startswith("/") else href

            listing = CameraListing(
                title=title,
                price_jpy=price,
                url=item_url,
                source="mercari",
                brand=brand,
                category=category,
                image_url=image_url,
                listing_id=item_id,
            )
            if not any(l.listing_id == item_id for l in listings):
                listings.append(listing)

        if page < max_pages:
            time.sleep(delay)

    return listings


def scan_mercari(config: dict, delay: float = 3.0) -> list[CameraListing]:
    """全カメラのメルカリ出品を取得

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
            keywords = cat_data.get("mercari_keywords", [])

            cat_label = "一眼レフ" if cat_key == "dslr" else "ミラーレス"

            for keyword in keywords:
                print(f"  メルカリ検索: [{brand_name} {cat_label}] {keyword}")
                listings = scrape_mercari(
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
    print(f"テスト: メルカリ検索 '{test_keyword}'")
    results = scrape_mercari(test_keyword, "canon", "dslr", max_pages=1)
    print(f"\n取得件数: {len(results)}")
    for r in results[:5]:
        print(f"  {r.title[:50]} - ¥{r.price_jpy:,} - {r.url}")
