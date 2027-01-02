"""Group trades by company, for searching across all members.

build_site.py writes an index (what the search box reads) and one file per first
letter, so a company page downloads only a small part of the data.
"""
from collections import Counter, defaultdict

from .company_names import CompanyNames, raw_key, short_name, ticker_key
from .stock_lists import StockLists

TRADE_FIELDS = ("id", "owner", "assetName", "ticker", "assetType", "type", "transactionDate",
                "amountMin", "amountMax", "status", "description", "comments", "notes", "handledBy")
def shard_name(key: str) -> str:
    first = key.removeprefix("n-")[0].lower()
    return first if first.isalpha() else "0"


def build(records: list[dict], names: CompanyNames, stocks: StockLists) -> tuple[list[dict], dict[str, dict]]:
    """Return (index entries, contents of each letter file)."""
    groups, moved = defaultdict(list), {}
    for record in records:
        for filing in record["filings"]:
            if filing.get("supersededBy"):
                continue
            for trade in filing["transactions"] or []:
                key = names.company(trade)
                groups[key].append((trade, filing, record["member"]))
                if raw_key(trade) != key:
                    moved[raw_key(trade)] = key
    index, shards = [], defaultdict(lambda: {"members": {}, "filings": {}, "companies": {}, "moved": {}})
    for key, items in sorted(groups.items()):
        items.sort(key=lambda i: (i[1]["filingDate"], i[0]["id"]), reverse=True)
        used = Counter(short_name(trade["assetName"]) if trade["ticker"] else trade["assetName"]
                       for trade, _, _ in items)
        name = min(used, key=lambda n: (-used[n], n))
        tickers = Counter(ticker_key(trade["ticker"]) for trade, _, _ in items if trade["ticker"])
        ticker = key if tickers else None
        others = sorted(set(tickers) - {key})
        index.append({
            "id": key, "name": name, "ticker": ticker, "otherTickers": others,
            "otherNames": names.other_names(key), "trades": len(items),
            "members": len({member["id"] for _, _, member in items}),
            "uncommon": stocks.uncommon(set(tickers) | {ticker} - {None}, " ".join(used),
                                        {trade["assetType"] for trade, _, _ in items}),
        })
        shard = shards[shard_name(key)]
        trades = []
        for trade, filing, member in items:
            shard["members"][member["id"]] = member
            shard["filings"][filing["id"]] = {
                k: filing[k] for k in ("source", "filingDate", "sourceUrl")}
            trades.append({**{k: trade[k] for k in TRADE_FIELDS if k in trade},
                           "memberId": member["id"], "filingId": filing["id"]})
        shard["companies"][key] = {
            "name": name, "ticker": ticker, "otherTickers": others,
            "otherNames": names.other_names(key), "transactions": trades}
    # Old links, such as company.html?id=GOOG, still have to work.
    for old, new in sorted(moved.items()):
        shards[shard_name(old)]["moved"][old] = new
    return index, dict(shards)
