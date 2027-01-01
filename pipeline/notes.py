"""Point out things in a trade report that a reader should know.

Notes state what the reports say, never a motive or a violation: filers make
mistakes, extensions exist, and our records start in January 2025. Each trade
may get a "notes" object, and each filing one that counts them:

  late            days from trade to filing, when past the 45-day limit in
                  5 U.S.C. § 13105(l), moved to the next working day
  soldBefore      date of an earlier report of selling all of it, with no
                  purchase in between
  repeat          ID of another filing that lists the same trade
  badNotification the notification date, when it is before the trade or after the filing
  noPurchase      a sale with no earlier purchase in our records; common, and
                  often just an older holding, so not counted for the filing
"""
from collections import Counter, defaultdict
from datetime import date, timedelta

LIMIT = timedelta(days=45)
QUIET = {"noPurchase"}


def _holidays(year: int) -> set[date]:
    def nth(month, weekday, n):
        first = date(year, month, 1)
        return first + timedelta((weekday - first.weekday()) % 7 + 7 * (n - 1))

    days = {nth(1, 0, 3), nth(2, 0, 3), nth(9, 0, 1), nth(10, 0, 2), nth(11, 3, 4),
            date(year, 6, 1) - timedelta(date(year, 6, 1).weekday() or 7)}
    for month, day in ((1, 1), (6, 19), (7, 4), (11, 11), (12, 25)):
        fixed = date(year, month, day)
        days.add(fixed + timedelta({5: -1, 6: 1}.get(fixed.weekday(), 0)))
    return days


def deadline(traded: date) -> date:
    due = traded + LIMIT
    while due.weekday() > 4 or due in _holidays(due.year):
        due += timedelta(days=1)
    return due


def _same(trade: dict) -> tuple:
    return (trade["owner"], trade["assetName"], trade["type"], trade["transactionDate"],
            trade["amountMin"], trade.get("account"))


def _first_filed(filing: dict, by_replacement: dict[str, list[dict]]) -> dict[tuple, str]:
    """For an amended report: when each of its trades was first reported."""
    dates = {}
    for older in by_replacement.get(filing["id"], []):
        dates |= _first_filed(older, by_replacement)
        for trade in older["transactions"] or []:
            dates.setdefault(_same(trade), older["filingDate"])
    return dates


def for_member(filings: list[dict], company) -> dict[str, dict]:
    """Return notes by trade ID. company(trade) tells which stock a trade is in."""
    notes: dict[str, dict] = defaultdict(dict)
    by_replacement = defaultdict(list)
    for filing in filings:
        if filing.get("supersededBy"):
            by_replacement[filing["supersededBy"]].append(filing)
    live = [(f, t) for f in filings if not f.get("supersededBy") for t in f["transactions"] or []
            if t["status"] not in ("amended", "deleted")]

    copies, holdings = defaultdict(list), defaultdict(list)
    first_filed = {f["id"]: _first_filed(f, by_replacement) for f in filings if f["id"] in by_replacement}
    for filing, trade in live:
        traded, filed = trade["transactionDate"], filing["filingDate"]
        if filing["id"] in first_filed:
            filed = first_filed[filing["id"]].get(_same(trade), filed)
            known = True
        else:
            known = "(Amendment" not in (filing.get("title") or "")
        # Impossible dates are typing mistakes; the site already marks them.
        if known and "2012-01-01" <= traded and date.fromisoformat(filed) > deadline(date.fromisoformat(traded)):
            notes[trade["id"]]["late"] = (date.fromisoformat(filed) - date.fromisoformat(traded)).days
        told = trade.get("notificationDate")
        if told and not traded <= told <= filing["filingDate"]:
            notes[trade["id"]]["badNotification"] = told
        copies[_same(trade)].append((filing["id"], trade["id"]))
        if trade["ticker"] and "2012-01-01" <= traded <= filing["filingDate"]:
            holdings[trade["owner"], trade.get("account"), trade["assetType"], company(trade)].append(trade)

    for group in copies.values():
        for filing_id, trade_id in group:
            other = next((f for f, _ in group if f != filing_id), None)
            if other:
                notes[trade_id]["repeat"] = other

    for trades in holdings.values():
        # A purchase on the day of a sale counts as before it and after it.
        bought = [t["transactionDate"] for t in trades if t["type"] in ("purchase", "exchange")]
        full_sales = sorted({t["transactionDate"] for t in trades if t["type"] == "sale"})
        for trade in trades:
            if trade["type"] not in ("sale", "partial_sale"):
                continue
            day = trade["transactionDate"]
            earlier = [d for d in full_sales if d < day]
            if earlier and not any(earlier[-1] <= d <= day for d in bought):
                notes[trade["id"]]["soldBefore"] = earlier[-1]
            elif not any(d <= day for d in bought):
                notes[trade["id"]]["noPurchase"] = True
    return dict(notes)


def annotate(record: dict, company) -> dict:
    """Return the member's record with notes on its trades and filings."""
    notes = for_member(record["filings"], company)
    filings = []
    for filing in record["filings"]:
        trades = filing["transactions"] and [
            {**t, "notes": notes[t["id"]]} if t["id"] in notes else t for t in filing["transactions"]]
        counts = Counter(kind for t in trades or [] for kind in t.get("notes", {}) if kind not in QUIET)
        filings.append({**filing, "transactions": trades, **({"notes": dict(sorted(counts.items()))} if counts else {})})
    return {**record, "filings": filings}
