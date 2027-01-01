"""Group trades by company, for searching across all members.

build_site.py writes an index (what the search box reads) and one file per first
letter, so a company page downloads only a small part of the data.
"""
import re
from collections import Counter, defaultdict

TRADE_FIELDS = ("id", "owner", "assetName", "ticker", "assetType", "type", "transactionDate",
                "amountMin", "amountMax", "status", "description", "comments")
SHARE_CLASS = re.compile(
    r"[\s,\-–]*(?:\bnew\b[\s,\-–]*)?(?:\b(?:class|series) [a-z]\b[\s,\-–]*)?"
    r"(?:\b(?:common|ordinary|capital) (?:stock|shares?)\b|\bcommon\b).*$", re.IGNORECASE)


def company_key(trade: dict) -> str:
    """Ticker if there is one, written one way (BRK.B), else the asset's name."""
    if trade["ticker"]:
        return re.sub(r"[^A-Z0-9]+", ".", trade["ticker"])
    return "n-" + (re.sub(r"[^a-z0-9]+", "-", trade["assetName"].lower()).strip("-")[:80] or "unnamed")


def shard_name(key: str) -> str:
    first = key.removeprefix("n-")[0].lower()
    return first if first.isalpha() else "0"


def short_name(name: str) -> str:
    """"Alphabet Inc. - Class C Capital Stock" -> "Alphabet Inc."."""
    return SHARE_CLASS.sub("", name).strip() or name


def build(records: list[dict]) -> tuple[list[dict], dict[str, dict]]:
    """Return (index entries, contents of each letter file)."""
    groups = defaultdict(list)
    for record in records:
        for filing in record["filings"]:
            if filing.get("supersededBy"):
                continue
            for trade in filing["transactions"] or []:
                groups[company_key(trade)].append((trade, filing, record["member"]))
    index, shards = [], defaultdict(lambda: {"members": {}, "filings": {}, "companies": {}})
    for key, items in sorted(groups.items()):
        items.sort(key=lambda i: (i[1]["filingDate"], i[0]["id"]), reverse=True)
        names = Counter(short_name(trade["assetName"]) if trade["ticker"] else trade["assetName"]
                        for trade, _, _ in items)
        name = min(names, key=lambda n: (-names[n], n))
        ticker = key if items[0][0]["ticker"] else None
        index.append({
            "id": key, "name": name, "ticker": ticker, "trades": len(items),
            "members": len({member["id"] for _, _, member in items}),
        })
        shard = shards[shard_name(key)]
        trades = []
        for trade, filing, member in items:
            shard["members"][member["id"]] = member
            shard["filings"][filing["id"]] = {
                k: filing[k] for k in ("source", "filingDate", "sourceUrl")}
            trades.append({**{k: trade[k] for k in TRADE_FIELDS},
                           "memberId": member["id"], "filingId": filing["id"]})
        shard["companies"][key] = {"name": name, "ticker": ticker, "transactions": trades}
    return index, dict(shards)
