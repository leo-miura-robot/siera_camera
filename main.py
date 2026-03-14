#!/usr/bin/env python3
"""
カメラせどりアシスタント - メインエントリポイント

Usage:
  python main.py                    # 定期スキャン起動
  python main.py --scan-once        # 1回だけスキャン
  python main.py --add-ebay         # eBay相場を手動登録
  python main.py --show-prices      # 保存済み相場を表示
  python main.py --interval 30      # 30分間隔でスキャン
"""

import argparse
import os
import sys

# バッファリング無効化（ハング対策）
os.environ["PYTHONUNBUFFERED"] = "1"

import time
from datetime import datetime

import yaml
import schedule
from rich.console import Console

# プロジェクトルートをパスに追加
PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PROJECT_DIR)

from scrapers.ebay_scraper import load_ebay_prices, interactive_add_price
from scrapers.mercari_scraper import scan_mercari
from scrapers.yahoo_scraper import scan_yahoo
from core.deal_detector import (
    detect_deals, filter_new_deals, mark_as_notified, save_deals_log
)
from core.notifier import (
    notify_all, print_market_summary, print_scan_header, console
)

DATA_DIR = os.path.join(PROJECT_DIR, "data")


def load_config() -> dict:
    """設定ファイル読み込み"""
    config_path = os.path.join(PROJECT_DIR, "config.yaml")
    with open(config_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def run_scan(config: dict):
    """メルカリ・ヤフオクをスキャンしてお買い得品を検出"""
    print_scan_header()

    delay = config.get("scan", {}).get("request_delay_seconds", 3)

    # eBay相場を読み込み
    market_prices = load_ebay_prices(data_dir=DATA_DIR)
    if not market_prices:
        console.print("[yellow]⚠ eBay相場データがありません。先に --add-ebay を実行してください。[/yellow]")
        return

    console.print(f"[dim]eBay相場データ: {len(market_prices)}件 読み込み済み[/dim]")

    # メルカリスキャン
    console.print("\n[bold]🟠 メルカリをスキャン中...[/bold]")
    mercari_listings = scan_mercari(config, delay=delay)
    console.print(f"  合計: {len(mercari_listings)}件")

    # ヤフオクスキャン
    console.print("\n[bold]🔴 ヤフオクをスキャン中...[/bold]")
    yahoo_listings = scan_yahoo(config, delay=delay)
    console.print(f"  合計: {len(yahoo_listings)}件")

    # 全出品を結合
    all_listings = mercari_listings + yahoo_listings
    console.print(f"\n[bold]合計出品数: {len(all_listings)}件[/bold]")

    # お買い得品を検出
    deals = detect_deals(all_listings, market_prices, config)
    console.print(f"[bold]お買い得候補: {len(deals)}件[/bold]")

    # 未通知のもののみ
    new_deals = filter_new_deals(deals, data_dir=DATA_DIR)

    if new_deals:
        console.print(f"[bold green]🎯 新規お買い得品: {len(new_deals)}件[/bold green]")

        # 通知送信
        notify_all(new_deals, config)

        # 通知済みとしてマーク
        mark_as_notified(new_deals, data_dir=DATA_DIR)

        # ログに保存
        if config.get("notification", {}).get("log_to_file", True):
            save_deals_log(new_deals, data_dir=DATA_DIR)

    else:
        console.print("[dim]新規のお買い得品はありませんでした[/dim]")

    console.print(f"\n[dim]スキャン完了: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}[/dim]")


def main():
    parser = argparse.ArgumentParser(
        description="📷 カメラせどりアシスタント - eBay/メルカリ/ヤフオク相場比較ツール"
    )
    parser.add_argument(
        "--add-ebay", action="store_true",
        help="eBay相場を手動登録（対話モード）"
    )
    parser.add_argument(
        "--scan-once", action="store_true",
        help="1回だけスキャンして終了"
    )
    parser.add_argument(
        "--interval", type=int, default=None,
        help="スキャン間隔（分）。指定しない場合はconfig.yamlの値を使用"
    )
    parser.add_argument(
        "--show-prices", action="store_true",
        help="保存済みeBay相場データを表示"
    )

    args = parser.parse_args()
    config = load_config()

    # eBay相場の手動登録
    if args.add_ebay:
        interactive_add_price(data_dir=DATA_DIR)
        return

    # eBay相場表示
    if args.show_prices:
        prices = load_ebay_prices(data_dir=DATA_DIR)
        if prices:
            print_market_summary(prices, config)
        else:
            console.print("[yellow]eBay相場データがありません。--add-ebay で登録してください。[/yellow]")
        return

    # 1回限りスキャン
    if args.scan_once:
        run_scan(config)
        return

    # 定期スキャン
    interval = args.interval or config.get("scan", {}).get("interval_minutes", 60)

    console.print(f"\n[bold cyan]📷 カメラせどりアシスタント 起動[/bold cyan]")
    console.print(f"[dim]スキャン間隔: {interval}分[/dim]")
    console.print(f"[dim]Ctrl+C で終了[/dim]\n")

    # 初回スキャン
    run_scan(config)

    # スケジューラに登録
    schedule.every(interval).minutes.do(run_scan, config)

    try:
        while True:
            schedule.run_pending()
            time.sleep(1)
    except KeyboardInterrupt:
        console.print("\n[bold red]終了します[/bold red]")


if __name__ == "__main__":
    main()
