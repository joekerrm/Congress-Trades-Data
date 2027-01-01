"""Connect lobbying reports to companies that members of Congress traded.

Reports name clients, not tickers. A wrong link would be a false claim about a
real company, so names must match in full once legal endings such as "Inc." are
removed ("Apple" never matches "U.S. Apple Association"). Names that differ
are connected only through config/lobbying_aliases.json, checked by hand.
"""
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

LEGAL_ENDINGS = {
    "INC", "INCORPORATED", "CORP", "CORPORATION", "CO", "COMPANY", "COMPANIES", "LLC", "LP", "LLP",
    "LTD", "LIMITED", "PLC", "NA", "SA", "NV", "AG", "SE", "AND", "THE",
}
AND_OTHERS = re.compile(
    r"[\s,]+(?:AND|&)\s+(?:(?:ITS|ALL|VARIOUS|OTHER|US|U\.S\.)\s+)*(?:SUBSIDIAR|AFFILIATE).*$")


def normalize(name: str) -> str:
    name = re.sub(r"\(.*?\)", " ", name.upper())
    name = AND_OTHERS.sub("", name).replace("&", " AND ").replace("'", "").replace("’", "")
    # "L.L.C." -> "LLC", but "AMAZON.COM" -> "AMAZON COM"
    name = re.sub(r"\b((?:[A-Z]\.){2,})", lambda m: m[1].replace(".", ""), name + " ")
    words = re.findall(r"[A-Z0-9]+", name)
    if words and words[0] == "THE":
        words = words[1:]
    while len(words) > 1 and words[-1] in LEGAL_ENDINGS:
        words.pop()
    return " ".join(words)


def company_names(groups: dict[str, Counter], aliases: dict[str, list[str]]) -> dict[str, set[str]]:
    """Map each normalized name to company IDs (several for share classes).

    groups holds how often each name was used for a ticker. Rare names are
    ignored, because filers sometimes give the wrong ticker.
    """
    result: dict[str, set[str]] = defaultdict(set)
    main = {}
    for company, names in groups.items():
        total = names.total()
        main[company] = normalize(max(names, key=lambda n: (names[n], n)))
        for name, count in names.items():
            if normalize(name) == main[company] or (count > 1 and count / total >= 0.2):
                result[normalize(name)].add(company)
    # One name for companies that are otherwise called different things is unsafe.
    safe = {name: ids for name, ids in result.items() if len({main[i] for i in ids}) == 1}
    for company, names in aliases.items():
        if company in groups:
            for name in names:
                safe.setdefault(normalize(name), set()).add(company)
    safe.pop("", None)
    return safe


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


def build(filings: list[dict], groups: dict[str, Counter], aliases_file: Path) -> dict[str, dict]:
    """Return lobbying summaries by company ID."""
    aliases = json.loads(aliases_file.read_text(encoding="utf-8"))
    names = company_names(groups, aliases)
    matched = defaultdict(list)
    for filing in latest_versions(filings):
        for company in names.get(normalize(filing["client"]), ()):
            matched[company].append(filing)
    return {company: summarize(items) for company, items in sorted(matched.items())}
