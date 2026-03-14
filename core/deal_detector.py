"""
お買い得検出ロジック
eBay相場とメルカリ/ヤフオクの出品価格を比較
"""

import json
import os
from datetime import datetime
from typing import Optional

from core.models import CameraListing, MarketPrice, Deal


def find_matching_market_price(listing: CameraListing,
                               market_prices: list[MarketPrice]) -> Optional[MarketPrice]:
    """商品に最もマッチするeBay相場を見つける

    ブランドとカテゴリが一致する相場データの中から、
    タイトルに含まれるキーワードが最も多いものを選択
    """
    candidates = [
        mp for mp in market_prices
        if mp.brand == listing.brand and mp.category == listing.category
    ]

    if not candidates:
        return None

    # タイトルとキーワードのマッチスコアで最適なものを選択
    best_match = None
    best_score = 0

    for mp in candidates:
        # キーワードの各単語がタイトルに含まれるかチェック
        kw_parts = mp.keyword.lower().replace("japan", "").replace("body", "").split()
        title_lower = listing.title.lower()

        score = sum(1 for part in kw_parts if part in title_lower)

        if score > best_score:
            best_score = score
            best_match = mp

    # スコアが0の場合でも、同ブランド・カテゴリの全相場の中央値を使う
    if best_match is None and candidates:
        # 全候補の中央値が最も高いものを基準にする（保守的判断）
        best_match = max(candidates, key=lambda mp: mp.median_price_usd)

    return best_match


def detect_deals(listings: list[CameraListing],
                 market_prices: list[MarketPrice],
                 config: dict) -> list[Deal]:
    """お買い得商品を検出

    Args:
        listings: メルカリ/ヤフオクの商品リスト
        market_prices: eBay相場データ
        config: 設定情報

    Returns:
        Deal のリスト（お買い得判定された商品）
    """
    deal_config = config.get("deal", {})
    threshold = deal_config.get("threshold_ratio", 0.60)
    ebay_fee = deal_config.get("ebay_fee_rate", 0.13)
    shipping = deal_config.get("estimated_shipping_jpy", 3000)
    usd_to_jpy = deal_config.get("usd_to_jpy", 150)

    deals = []

    for listing in listings:
        mp = find_matching_market_price(listing, market_prices)
        if mp is None:
            continue

        # eBay中央値を円換算
        ebay_median_jpy = mp.median_price_jpy(usd_to_jpy)

        if ebay_median_jpy <= 0:
            continue

        # 仕入れ価格 / eBay相場の比率
        price_ratio = listing.price_jpy / ebay_median_jpy

        # お買い得判定
        if price_ratio <= threshold:
            # 想定利益 = eBay売価(手数料控除後) - 仕入れ価格 - 送料
            ebay_revenue = ebay_median_jpy * (1 - ebay_fee)
            estimated_profit = ebay_revenue - listing.price_jpy - shipping

            deal = Deal(
                listing=listing,
                market_price=mp,
                price_ratio=price_ratio,
                estimated_profit_jpy=estimated_profit,
                ebay_median_jpy=ebay_median_jpy,
            )
            deals.append(deal)

    # 利益率が高い順にソート
    deals.sort(key=lambda d: d.estimated_profit_jpy, reverse=True)

    return deals


def load_notified_ids(data_dir: str = "data") -> set:
    """通知済みIDを読み込み"""
    filepath = os.path.join(data_dir, "notified_ids.json")
    if not os.path.exists(filepath):
        return set()

    with open(filepath, "r", encoding="utf-8") as f:
        data = json.load(f)
    return set(data.get("ids", []))


def save_notified_ids(ids: set, data_dir: str = "data"):
    """通知済みIDを保存"""
    os.makedirs(data_dir, exist_ok=True)
    filepath = os.path.join(data_dir, "notified_ids.json")
    data = {
        "updated_at": datetime.now().isoformat(),
        "ids": list(ids),
    }
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def filter_new_deals(deals: list[Deal], data_dir: str = "data") -> list[Deal]:
    """未通知のお買い得品のみをフィルタ"""
    notified_ids = load_notified_ids(data_dir)
    new_deals = [d for d in deals if d.listing.listing_id not in notified_ids]
    return new_deals


def mark_as_notified(deals: list[Deal], data_dir: str = "data"):
    """お買い得品を通知済みとしてマーク"""
    notified_ids = load_notified_ids(data_dir)
    for deal in deals:
        notified_ids.add(deal.listing.listing_id)
    save_notified_ids(notified_ids, data_dir)


def save_deals_log(deals: list[Deal], data_dir: str = "data"):
    """お買い得品ログをJSONに追記保存"""
    os.makedirs(data_dir, exist_ok=True)
    filepath = os.path.join(data_dir, "deals.json")

    # 既存データを読み込み
    existing = []
    if os.path.exists(filepath):
        with open(filepath, "r", encoding="utf-8") as f:
            try:
                data = json.load(f)
                existing = data.get("deals", [])
            except json.JSONDecodeError:
                existing = []

    # 新しいデータを追加
    for deal in deals:
        existing.append(deal.to_dict())

    # 直近500件のみ保持
    existing = existing[-500:]

    output = {
        "updated_at": datetime.now().isoformat(),
        "total_count": len(existing),
        "deals": existing,
    }
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
