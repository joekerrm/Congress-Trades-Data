"""Trades in industries that a member's committees handle.

config/industries.json says which industries a committee handles, and which
companies belong to them. Both are our own hand-made lists, based on the
committees' published jurisdictions and the industries of S&P 1500 companies.
Committees that touch nearly everything, such as Appropriations, are left out.
"""
import json
from collections import Counter, defaultdict
from pathlib import Path


class Industries:
    def __init__(self, file: Path):
        lists = json.loads(file.read_text(encoding="utf-8"))
        self.labels, self.committees = lists["industries"], lists["committees"]
        self._of = {ticker: industry for industry, tickers in lists["companies"].items() for ticker in tickers}

    def industry(self, company: str) -> str | None:
        return self._of.get(company)

    def label(self, company: str) -> str | None:
        return self.labels.get(self._of.get(company))

    def handled_by(self, company: str) -> list[str]:
        """IDs of the committees that handle a company's industry."""
        industry = self._of.get(company)
        return [c for c, handled in self.committees.items() if industry in handled]

    def of_committee(self, committee_id: str) -> list[str]:
        return [self.labels[i] for i in self.committees.get(committee_id, [])]


def trades_by_member(activity: dict) -> dict[str, Counter]:
    """How many trades each member made in each company."""
    result = defaultdict(Counter)
    for company, rows in activity["companies"].items():
        for row in rows:
            result[activity["members"][row[1]]][company] += 1
    return dict(result)


def committee_rows(activity: dict, member_ids: list[str], companies: list[str]) -> list[list]:
    """The members' trades as activity.by_company gives them, but numbered by member_ids.

    Each row ends with the company's place in companies, or -1 for any other.
    """
    seats = {activity["members"].index(m): i for i, m in enumerate(member_ids) if m in activity["members"]}
    places = {company: i for i, company in enumerate(companies)}
    return [[day, seats[member], *rest, places.get(company, -1)]
            for company, rows in activity["companies"].items()
            for day, member, *rest in rows if member in seats]


def tag_trades(record: dict, seats: list[dict], industries: Industries, company) -> dict:
    """Mark the member's trades in industries that one of their current committees handles.

    company(trade) tells which stock a trade is in.
    """
    own = {seat["id"]: seat["name"] for seat in seats}

    def tagged(trade):
        found = [{"id": c, "name": own[c]} for c in industries.handled_by(company(trade)) if c in own]
        return {**trade, "handledBy": found} if found else trade

    return {**record, "filings": [
        {**f, "transactions": f["transactions"] and [tagged(t) for t in f["transactions"]]} for f in record["filings"]]}


def overlap(industries: Industries, committee_id: str, member_ids: list[str], trades: dict[str, Counter],
            names: dict[str, str]) -> dict | None:
    """Trades by these members in the committee's industries, or None if it has none on our list."""
    if committee_id not in industries.committees:
        return None
    people, companies, traders = Counter(), Counter(), defaultdict(set)
    for member in member_ids:
        for company, count in trades.get(member, {}).items():
            if committee_id in industries.handled_by(company):
                people[member] += count
                companies[company] += count
                traders[company].add(member)
    top = sorted(companies, key=lambda c: (-len(traders[c]), -companies[c], c))
    return {"industries": industries.of_committee(committee_id), "trades": people.total(),
            "people": dict(people.most_common()), 
            "companies": [{"id": c, "name": names[c], "trades": companies[c], "members": len(traders[c])}
                          for c in top]}
