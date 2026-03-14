"""
eBay 相場管理モジュール
手動入力方式 - ユーザーがeBayで確認した価格を登録・管理する
"""

import json
import os
import statistics
from datetime import datetime
from typing import Optional

from core.models import MarketPrice


def load_ebay_prices(data_dir: str = "data") -> list[MarketPrice]:
    """保存済みeBay相場データを読み込み"""
    filepath = os.path.join(data_dir, "ebay_prices.json")
    if not os.path.exists(filepath):
        return []

    with open(filepath, "r", encoding="utf-8") as f:
        data = json.load(f)

    prices = []
    for p in data.get("prices", []):
        prices.append(MarketPrice(
            brand=p["brand"],
            category=p["category"],
            keyword=p["keyword"],
            avg_price_usd=p["avg_price_usd"],
            median_price_usd=p["median_price_usd"],
            min_price_usd=p["min_price_usd"],
            max_price_usd=p["max_price_usd"],
            sample_count=p["sample_count"],
            prices=p.get("prices", []),
            updated_at=p.get("updated_at", ""),
        ))
    return prices


def save_ebay_prices(prices: list[MarketPrice], data_dir: str = "data"):
    """eBay相場データをJSONに保存"""
    os.makedirs(data_dir, exist_ok=True)
    output_path = os.path.join(data_dir, "ebay_prices.json")
    prices_data = {
        "updated_at": datetime.now().isoformat(),
        "prices": [p.to_dict() for p in prices],
    }
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(prices_data, f, ensure_ascii=False, indent=2)
    return output_path


def add_ebay_price_entry(brand: str, category: str, keyword: str,
                         selected_prices: list[float],
                         data_dir: str = "data") -> MarketPrice:
    """eBay相場エントリを追加・更新

    Args:
        brand: ブランド (canon, nikon, sony, fujifilm)
        category: カテゴリ (dslr, mirrorless)
        keyword: モデル名/キーワード
        selected_prices: ユーザーが選択した価格リスト(USD)
        data_dir: データ保存先

    Returns:
        作成された MarketPrice
    """
    if not selected_prices:
        raise ValueError("価格が1つ以上必要です")

    mp = MarketPrice(
        brand=brand,
        category=category,
        keyword=keyword,
        avg_price_usd=round(statistics.mean(selected_prices), 2),
        median_price_usd=round(statistics.median(selected_prices), 2),
        min_price_usd=round(min(selected_prices), 2),
        max_price_usd=round(max(selected_prices), 2),
        sample_count=len(selected_prices),
        prices=sorted(selected_prices),
    )

    # 既存データを読み込み
    existing = load_ebay_prices(data_dir)

    # 同じブランド・カテゴリ・キーワードのエントリを更新
    updated = False
    for i, ep in enumerate(existing):
        if ep.brand == brand and ep.category == category and ep.keyword == keyword:
            existing[i] = mp
            updated = True
            break

    if not updated:
        existing.append(mp)

    save_ebay_prices(existing, data_dir)
    return mp


def interactive_add_price(data_dir: str = "data"):
    """ターミナルから対話的にeBay相場を登録"""
    print("=" * 50, flush=True)
    print("📷 eBay相場 手動登録", flush=True)
    print("=" * 50, flush=True)

    brands = {"1": "canon", "2": "nikon", "3": "sony", "4": "fujifilm"}
    cats = {"1": "dslr", "2": "mirrorless"}

    print("\nブランド: 1=Canon 2=Nikon 3=Sony 4=Fujifilm", flush=True)
    brand_choice = input("選択 > ").strip()
    brand = brands.get(brand_choice)
    if not brand:
        print("無効な選択", flush=True)
        return

    print("\nカテゴリ: 1=一眼レフ 2=ミラーレス", flush=True)
    cat_choice = input("選択 > ").strip()
    category = cats.get(cat_choice)
    if not category:
        print("無効な選択", flush=True)
        return

    keyword = input("\nモデル名 (例: Canon EOS 5D Mark IV) > ").strip()
    if not keyword:
        print("キーワードが必要です", flush=True)
        return

    print(f"\neBayで確認した落札価格をUSDで入力 (1行に1つ、空行で終了):", flush=True)
    prices = []
    while True:
        line = input("  $").strip()
        if not line:
            break
        try:
            val = float(line.replace(",", "").replace("$", ""))
            prices.append(val)
            print(f"    → ${val:.2f} 追加", flush=True)
        except ValueError:
            print("    → 数値を入力してください", flush=True)

    if not prices:
        print("価格が入力されませんでした", flush=True)
        return

    mp = add_ebay_price_entry(brand, category, keyword, prices, data_dir)
    print(f"\n✅ 登録完了!", flush=True)
    print(f"  キーワード: {keyword}", flush=True)
    print(f"  平均: ${mp.avg_price_usd}", flush=True)
    print(f"  中央値: ${mp.median_price_usd}", flush=True)
    print(f"  件数: {mp.sample_count}", flush=True)


# --- スタンドアロン実行用 ---
if __name__ == "__main__":
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    interactive_add_price(
        data_dir=os.path.join(os.path.dirname(__file__), "..", "data")
    )
