"""Tell ordinary stocks from funds, and index members from less common stocks.

config/stock_lists.json is a dated copy of public lists: index members from
Wikipedia, funds and foreign shares from the Nasdaq symbol directory. Being
"uncommon" only means a stock is on none of these lists, not that it is small.
"""
import json
import re
from pathlib import Path

INDEXES = ("sp500", "nasdaq100", "sp400", "leftSp500Since2019")
MUTUAL_FUND = re.compile(r"[A-Z]{4}X")
FOREIGN_OTC = re.compile(r"[A-Z]{4}[YF]")  # foreign shares traded over the counter
FOREIGN_NAME = re.compile(r"\bADRs?\b|\bADSs?\b|/ADR|depositary|sponsored|\bplc\b|\bp\.l\.c|\bA/S\b|\bN\.V\.|\bS\.A\.|\b(?-i:AG|ASA|SE)\b", re.IGNORECASE)
FUND_NAME = re.compile(r"\b(?:ETF|index fund|mutual fund|funds?)\b", re.IGNORECASE)
STOCK_TYPES = {"ST", "Stock"}


class StockLists:
    def __init__(self, file: Path):
        lists = json.loads(file.read_text(encoding="utf-8"))
        self.updated = lists["updated"]
        self._index = {ticker for name in INDEXES for ticker in lists[name]}
        self._funds, self._foreign = set(lists["funds"]), {*lists["foreign"], *lists["foreignByHand"]}

    def is_fund(self, ticker: str, name: str) -> bool:
        return ticker in self._funds or bool(MUTUAL_FUND.fullmatch(ticker) or FUND_NAME.search(name))

    def uncommon(self, tickers: set[str], name: str, asset_types: set[str]) -> bool:
        """True for a stock on none of the lists. Bonds, funds and private companies are not stocks."""
        if not tickers or not asset_types & STOCK_TYPES or tickers & (self._index | self._funds | self._foreign):
            return False
        return not (FUND_NAME.search(name) or FOREIGN_NAME.search(name)
                    or any(MUTUAL_FUND.fullmatch(t) or FOREIGN_OTC.fullmatch(t) for t in tickers))
