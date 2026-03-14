#!/usr/bin/env python3
"""eBayスクレイパー テストスクリプト"""
import sys
sys.path.insert(0, '/home/siera/siera_ws/src/siera_camera')

from scrapers.ebay_scraper import create_driver, get_market_price

print("Chrome起動中...")
driver = create_driver()
try:
    print("eBay検索テスト開始...")
    mp = get_market_price("Canon EOS 5D body Japan", "canon", "dslr", driver, max_pages=1)
    if mp:
        print(f"✅ 成功!")
        print(f"  平均: ${mp.avg_price_usd}")
        print(f"  中央値: ${mp.median_price_usd}")
        print(f"  件数: {mp.sample_count}")
        print(f"  範囲: ${mp.min_price_usd} ~ ${mp.max_price_usd}")
    else:
        print("❌ データ取得できず")
        # デバッグ: ページソースを保存
        print("デバッグ: ページソースを保存中...")
        with open("/home/siera/siera_ws/src/siera_camera/data/debug_page.html", "w") as f:
            f.write(driver.page_source)
        print("保存完了: data/debug_page.html")
finally:
    driver.quit()
    print("Chrome終了")
