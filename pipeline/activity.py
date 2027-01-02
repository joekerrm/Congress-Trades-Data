"""Trades by the day they were made, for the date ranges on the site.

Reports arrive weeks late, so the newest days are always incomplete.
"""
from collections import defaultdict
from datetime import date, timedelta

from . import outlay
from .company_names import CompanyNames

RECENT = timedelta(days=90)
FIRST_DAY = "2012-01-01"  # the law requiring these reports dates from 2012
SIGNS = {"purchase": 1, "sale": -1, "partial_sale": -1}
FILING_FIELDS = ("id", "source", "filingDate", "sourceUrl")


def _dated(filings: list[dict]):
    for filing, trade in outlay.current_trades(filings):
        if FIRST_DAY <= trade["transactionDate"] <= filing["filingDate"]:
            yield filing, trade


def by_company(records: list[dict], names: CompanyNames) -> dict:
    """Every trade in short form: [day, member, sign, lowest, highest amount].

    The sign is 1 for money put in, -1 for money taken out, and 0 for what
    dollar totals leave out, such as options.
    """
    members, companies = [], defaultdict(list)
    for record in records:
        number = len(members)
        members.append(record["member"]["id"])
        for _, trade in _dated(record["filings"]):
            sign = SIGNS.get(trade["type"], 0) if outlay.counts(trade) else 0
            companies[names.company(trade)].append(
                [int(trade["transactionDate"].replace("-", "")), number, sign, trade["amountMin"], trade["amountMax"]])
    return {"members": members, "companies": {key: sorted(rows, key=lambda r: r[:3]) for key, rows in sorted(companies.items())}}


def recent(records: list[dict], today: date) -> dict:
    """Full details of trades made in the last 90 days, newest first."""
    since = (today - RECENT).isoformat()
    members, filings, trades = {}, {}, []
    for record in records:
        for filing, trade in _dated(record["filings"]):
            if trade["transactionDate"] >= since:
                member = record["member"]
                members[member["id"]] = member
                filings[filing["id"]] = {k: filing[k] for k in FILING_FIELDS}
                trades.append({**trade, "memberId": member["id"], "filingId": filing["id"]})
    trades.sort(key=lambda t: (t["transactionDate"], filings[t["filingId"]]["filingDate"], t["id"]), reverse=True)
    return {"since": since, "members": members, "filings": filings, "trades": trades}
