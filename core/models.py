"""
カメラせどりアシスタント - データモデル定義
"""

from dataclasses import dataclass, field, asdict
from typing import Optional
from datetime import datetime
import json


@dataclass
class CameraListing:
    """メルカリ・ヤフオクの商品情報"""
    title: str
    price_jpy: int
    url: str
    source: str          # "mercari" or "yahoo"
    brand: str           # "canon", "nikon", "sony", "fujifilm"
    category: str        # "dslr" or "mirrorless"
    image_url: str = ""
    condition: str = ""
    listing_id: str = ""
    found_at: str = field(default_factory=lambda: datetime.now().isoformat())

    def to_dict(self):
        return asdict(self)


@dataclass
class MarketPrice:
    """eBay相場データ"""
    brand: str
    category: str
    keyword: str
    avg_price_usd: float
    median_price_usd: float
    min_price_usd: float
    max_price_usd: float
    sample_count: int
    prices: list = field(default_factory=list)
    updated_at: str = field(default_factory=lambda: datetime.now().isoformat())

    def to_dict(self):
        return asdict(self)

    def median_price_jpy(self, usd_to_jpy: float = 150.0) -> float:
        """中央値を日本円に変換"""
        return self.median_price_usd * usd_to_jpy

    def avg_price_jpy(self, usd_to_jpy: float = 150.0) -> float:
        """平均値を日本円に変換"""
        return self.avg_price_usd * usd_to_jpy


@dataclass
class Deal:
    """お買い得情報"""
    listing: CameraListing
    market_price: MarketPrice
    price_ratio: float           # 仕入れ価格 / eBay相場
    estimated_profit_jpy: float  # 想定利益（円）
    ebay_median_jpy: float       # eBay中央値（円換算）
    notified: bool = False
    found_at: str = field(default_factory=lambda: datetime.now().isoformat())

    def to_dict(self):
        return {
            "listing": self.listing.to_dict(),
            "market_keyword": self.market_price.keyword,
            "ebay_median_usd": self.market_price.median_price_usd,
            "ebay_median_jpy": self.ebay_median_jpy,
            "price_ratio": round(self.price_ratio, 3),
            "estimated_profit_jpy": round(self.estimated_profit_jpy),
            "found_at": self.found_at,
        }

    def to_json(self):
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)
