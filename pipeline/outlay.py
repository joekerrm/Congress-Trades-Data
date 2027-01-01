"""Money put into stocks and bonds per calendar year: purchases minus sales.

Reports give ranges, so each total has a lowest and highest possible value.
The estimate takes the middle of each range (the bottom of an open-ended one).
Years before 2025 are left out: our filings start then, so they are incomplete.
"""
from collections import defaultdict

FIRST_YEAR = 2025
# Stocks, government and corporate bonds, and funds, by each chamber's own codes.
# Options, crypto, private companies, partnerships and annuities are left out.
COUNTED = {"ST", "GS", "CS", "AB", "ET", "EF", "MF", "Stock", "Municipal Security", "Corporate Bond"}
OTHER = {"OT", "Other"}  # with a ticker these are traded funds, otherwise anything
SIDES = {"purchase": "bought", "sale": "sold", "partial_sale": "sold"}


def counts(trade: dict) -> bool:
    return trade["assetType"] in COUNTED or (trade["assetType"] in OTHER and bool(trade["ticker"]))


def _identity(trade: dict) -> tuple:
    return trade["owner"], trade["assetName"], trade["transactionDate"]


def by_year(filings: list[dict]) -> list[dict]:
    """Return one entry per year with trades, newest first."""
    live = [(f, t) for f in filings if not f.get("supersededBy") for t in f["transactions"] or []]
    # A House entry that amends or deletes an earlier one replaces it.
    corrected = {_identity(t) for _, t in live if t["status"] in ("amended", "deleted")}
    years = defaultdict(lambda: {side: {"trades": 0, "min": 0, "max": 0, "estimate": 0}
                                 for side in ("bought", "sold")})
    for filing, trade in live:
        side, day = SIDES.get(trade["type"]), trade["transactionDate"]
        if not side or not counts(trade) or trade["status"] == "deleted":
            continue
        if trade["status"] != "amended" and _identity(trade) in corrected:
            continue
        if day > filing["filingDate"] or int(day[:4]) < FIRST_YEAR:
            continue
        low, high = trade["amountMin"], trade["amountMax"]
        total = years[int(day[:4])][side]
        total["trades"] += 1
        total["min"] += low
        total["max"] = None if high is None or total["max"] is None else total["max"] + high
        total["estimate"] += low if high is None else (low + high) / 2
    return [{"year": year, **{side: {**total, "estimate": round(total["estimate"])} for side, total in sides.items()}}
            for year, sides in sorted(years.items(), reverse=True)]
