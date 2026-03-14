"""
通知システム
お買い得品を各チャンネルに通知
"""

import json
import subprocess
import os
from datetime import datetime

import requests
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.text import Text

from core.models import Deal

console = Console()


def notify_console(deals: list[Deal]):
    """コンソールにリッチなテーブルで表示"""
    if not deals:
        console.print("[dim]お買い得品は見つかりませんでした[/dim]")
        return

    table = Table(
        title="🎯 お買い得品検出！",
        title_style="bold magenta",
        border_style="cyan",
        show_lines=True,
    )

    table.add_column("出品元", style="bold", width=8)
    table.add_column("タイトル", style="white", max_width=40)
    table.add_column("仕入価格", style="red", justify="right")
    table.add_column("eBay相場", style="green", justify="right")
    table.add_column("想定利益", style="bold yellow", justify="right")
    table.add_column("割合", justify="right")
    table.add_column("URL", style="dim cyan", max_width=35)

    for deal in deals:
        source_icon = "🟠 メルカリ" if deal.listing.source == "mercari" else "🔴 ヤフオク"

        ratio_pct = f"{deal.price_ratio * 100:.0f}%"
        if deal.price_ratio <= 0.4:
            ratio_style = "bold green"
        elif deal.price_ratio <= 0.5:
            ratio_style = "green"
        else:
            ratio_style = "yellow"

        profit_str = f"¥{deal.estimated_profit_jpy:,.0f}"
        if deal.estimated_profit_jpy >= 30000:
            profit_style = "bold green"
        elif deal.estimated_profit_jpy >= 15000:
            profit_style = "green"
        else:
            profit_style = "yellow"

        table.add_row(
            source_icon,
            deal.listing.title[:40],
            f"¥{deal.listing.price_jpy:,}",
            f"¥{deal.ebay_median_jpy:,.0f}",
            Text(profit_str, style=profit_style),
            Text(ratio_pct, style=ratio_style),
            deal.listing.url[:35],
        )

    console.print()
    console.print(table)
    console.print()


def notify_desktop(deals: list[Deal]):
    """Linux デスクトップ通知 (notify-send)"""
    if not deals:
        return

    for deal in deals:
        source = "メルカリ" if deal.listing.source == "mercari" else "ヤフオク"
        title = f"📷 カメラせどり: お買い得品発見！"
        body = (
            f"【{source}】{deal.listing.title[:50]}\n"
            f"仕入: ¥{deal.listing.price_jpy:,} | "
            f"eBay相場: ¥{deal.ebay_median_jpy:,.0f}\n"
            f"想定利益: ¥{deal.estimated_profit_jpy:,.0f}"
        )

        try:
            subprocess.run(
                ["notify-send", "--urgency=normal", "--expire-time=10000", title, body],
                check=False,
                timeout=5,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass


def notify_discord(deals: list[Deal], webhook_url: str):
    """Discord Webhook 通知"""
    if not deals or not webhook_url:
        return

    embeds = []
    for deal in deals[:10]:  # 最大10件
        source = "メルカリ" if deal.listing.source == "mercari" else "ヤフオク"
        color = 0xFF6B35 if deal.listing.source == "mercari" else 0xE60033

        embed = {
            "title": f"📷 {deal.listing.title[:80]}",
            "url": deal.listing.url,
            "color": color,
            "fields": [
                {"name": "出品元", "value": source, "inline": True},
                {"name": "仕入価格", "value": f"¥{deal.listing.price_jpy:,}", "inline": True},
                {"name": "eBay相場", "value": f"¥{deal.ebay_median_jpy:,.0f}", "inline": True},
                {"name": "想定利益", "value": f"¥{deal.estimated_profit_jpy:,.0f}", "inline": True},
                {"name": "割合", "value": f"{deal.price_ratio * 100:.0f}%", "inline": True},
            ],
            "timestamp": datetime.now().isoformat(),
        }

        if deal.listing.image_url:
            embed["thumbnail"] = {"url": deal.listing.image_url}

        embeds.append(embed)

    payload = {
        "content": f"🎯 **カメラせどりアラート** - {len(deals)}件のお買い得品が見つかりました！",
        "embeds": embeds,
    }

    try:
        resp = requests.post(
            webhook_url,
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=10,
        )
        if resp.status_code == 204:
            console.print("[green]Discord通知送信完了[/green]")
        else:
            console.print(f"[red]Discord通知失敗: {resp.status_code}[/red]")
    except requests.RequestException as e:
        console.print(f"[red]Discord通知エラー: {e}[/red]")


def notify_all(deals: list[Deal], config: dict):
    """全通知チャンネルに送信"""
    notif_config = config.get("notification", {})

    if notif_config.get("console", True):
        notify_console(deals)

    if notif_config.get("desktop", True):
        notify_desktop(deals)

    discord_url = notif_config.get("discord_webhook_url", "")
    if discord_url:
        notify_discord(deals, discord_url)


def print_market_summary(market_prices: list, config: dict):
    """eBay相場サマリーをコンソールに表示"""
    usd_to_jpy = config.get("deal", {}).get("usd_to_jpy", 150)

    table = Table(
        title="📊 eBay相場一覧 (日本発送・落札済み)",
        title_style="bold cyan",
        border_style="blue",
        show_lines=True,
    )

    table.add_column("ブランド", style="bold")
    table.add_column("カテゴリ", style="bold")
    table.add_column("キーワード", max_width=35)
    table.add_column("中央値(USD)", justify="right", style="green")
    table.add_column("中央値(JPY)", justify="right", style="yellow")
    table.add_column("件数", justify="right")

    for mp in market_prices:
        brand_name = mp.brand.upper()
        cat_label = "一眼レフ" if mp.category == "dslr" else "ミラーレス"
        jpy = mp.median_price_jpy(usd_to_jpy)

        table.add_row(
            brand_name,
            cat_label,
            mp.keyword[:35],
            f"${mp.median_price_usd:,.2f}",
            f"¥{jpy:,.0f}",
            str(mp.sample_count),
        )

    console.print()
    console.print(table)
    console.print()


def print_scan_header():
    """スキャン開始ヘッダー"""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    console.print(Panel(
        f"[bold cyan]カメラせどりスキャン実行中...[/bold cyan]\n"
        f"[dim]{now}[/dim]",
        border_style="cyan",
        padding=(1, 2),
    ))
