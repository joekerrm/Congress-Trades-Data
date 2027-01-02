"""Current committee assignments, from the public-domain congress-legislators data.

These are today's assignments only: the data does not say who sat on a
committee when a past trade was made, and the site says so.
"""
from collections import defaultdict

from .company_names import CompanyNames, short_name
from .sources.common import SourceError, last_modified

BASE_URL = "https://unitedstates.github.io/congress-legislators"
TOP_COMPANIES = 25


def download(session, timeout: int) -> dict:
    """Return the contents of data/committees.json."""
    def get(name):
        response = session.get(f"{BASE_URL}/{name}.json", timeout=timeout)
        response.raise_for_status()
        return response.json(), last_modified(response)

    seats, updated = get("committee-membership-current")

    def members(committee_id):
        # Source order: majority by rank, then minority by rank.
        return [{"id": m["bioguide"], "name": m["name"], "title": m.get("title")}
                for m in seats.get(committee_id, [])]

    committees = [{
        "id": c["thomas_id"],
        "name": c["name"],
        "chamber": c["type"],
        "url": c.get("url"),
        "jurisdiction": c.get("jurisdiction"),
        "members": members(c["thomas_id"]),
        "subcommittees": [
            {"name": s["name"], "members": members(c["thomas_id"] + s["thomas_id"])}
            for s in c.get("subcommittees", [])
        ],
    } for c in get("committees-current")[0]]
    if not any(c["members"] for c in committees):
        raise SourceError("the committee data lists no members")
    return {"updated": updated, "committees": sorted(committees, key=lambda c: c["id"])}


def by_member(committees: list[dict], overlaps: dict[str, dict] | None = None) -> dict[str, list[dict]]:
    """Each member's committees, with their subcommittees, for the member pages."""
    result = defaultdict(list)
    for committee in committees:
        handled = (overlaps or {}).get(committee["id"])
        for seat in committee["members"]:
            result[seat["id"]].append({
                "id": committee["id"], "name": committee["name"], "title": seat["title"],
                "subcommittees": [
                    {"name": sub["name"], "title": own["title"]}
                    for sub in committee["subcommittees"]
                    for own in sub["members"] if own["id"] == seat["id"]
                ],
                **({"industries": handled["industries"], "industryTrades": handled["people"].get(seat["id"], 0)}
                   if handled else {}),
            })
    return dict(result)


def with_trades(committee: dict, records: dict[str, dict], names: CompanyNames) -> dict:
    """Add each member's trade count, and the companies most of them traded."""
    members, traders, labels = [], defaultdict(set), {}
    for seat in committee["members"]:
        record = records.get(seat["id"])
        count = 0
        for filing in record["filings"] if record else []:
            if filing.get("supersededBy"):
                continue
            for trade in filing["transactions"] or []:
                count += 1
                if trade["ticker"]:
                    key = names.company(trade)
                    traders[key].add(seat["id"])
                    labels.setdefault(key, short_name(trade["assetName"]))
        members.append({**seat, "member": record and record["member"], "trades": count})
    top = sorted(traders, key=lambda k: (-len(traders[k]), k))[:TOP_COMPANIES]
    return {**committee, "members": members,
            "companies": [{"id": k, "name": labels[k], "members": len(traders[k])}
                          for k in top if len(traders[k]) > 1]}
