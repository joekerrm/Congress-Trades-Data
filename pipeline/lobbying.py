"""Connect lobbying reports to companies that members of Congress traded.

Reports name clients, not tickers. A wrong link would be a false claim about a
real company, so company_names.py only accepts full names.
"""
from collections import Counter, defaultdict

from .company_names import CompanyNames

def latest_versions(filings: list[dict]) -> list[dict]:
    """Keep the newest report per registrant, client and quarter: amendments replace."""
    newest: dict[tuple, dict] = {}
    for filing in sorted(filings, key=lambda f: (f["posted"], f["id"])):
        key = (filing["registrant"].upper(), filing["client"].upper(), filing["year"], filing["quarter"])
        newest[key] = filing
    return list(newest.values())


def summarize(filings: list[dict]) -> dict:
    """Totals per quarter, without counting the same money twice.

    A company with its own lobbyists reports all its lobbying expenses,
    including what it pays outside firms. So if such a report exists for a
    quarter we use it alone; otherwise we add up the outside firms' income.
    """
    quarters = defaultdict(list)
    for filing in filings:
        quarters[filing["year"], filing["quarter"]].append(filing)
    rows = []
    for (year, quarter), items in sorted(quarters.items(), reverse=True):
        own = [f["expenses"] for f in items if f["expenses"] is not None]
        fees = [f["income"] for f in items if f["income"] is not None]
        rows.append({"year": year, "quarter": quarter, "ownReport": bool(own),
                     "amount": sum(own) if own else sum(fees) if fees else None,
                     "reports": len(items)})
    issues = Counter(issue for f in filings for issue in f["issues"])
    return {
        "quarters": rows,
        "issues": [name for name, _ in sorted(issues.items(), key=lambda i: (-i[1], i[0]))],
        "reports": [{k: f[k] for k in ("id", "year", "quarter", "registrant", "client", "income", "expenses")}
                    for f in sorted(filings, key=lambda f: (f["year"], f["quarter"], f["posted"], f["id"]),
                                    reverse=True)],
    }


def build(filings: list[dict], names: CompanyNames, companies: set[str]) -> dict[str, dict]:
    """Return lobbying summaries by company ID, for the given companies."""
    matched = defaultdict(list)
    for filing in latest_versions(filings):
        company = names.find(filing["client"])
        if company in companies:
            matched[company].append(filing)
    return {company: summarize(items) for company, items in sorted(matched.items())}
