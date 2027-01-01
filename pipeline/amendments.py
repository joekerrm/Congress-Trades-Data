"""Find Senate PTRs that a later amendment replaces.

An amended Senate PTR restates the whole report, so counting both would double
the trades. Nothing in the source links the two: we pair them by member and
report date, and by shared trades, since a senator can file several reports for
one date. An unclear pair is left alone.
"""
import re
from collections import Counter

TITLE = re.compile(r"Periodic Transaction Report for (\d\d/\d\d/\d{4})(?: \(Amendment ?(\d*)\))?")
MIN_SHARED = 0.5


def _trades(filing: dict) -> Counter:
    return Counter((t["transactionDate"], t["assetName"], t["type"], t["owner"])
                   for t in filing["transactions"])


def find_superseded(filings: list[dict]) -> dict[str, str]:
    """Map the ID of each replaced filing to the ID of its replacement."""
    reports = []
    for filing in filings:
        match = TITLE.fullmatch(filing.get("title") or "")
        if match and filing["source"] == "senate" and filing["transactions"]:
            number = 0 if "(Amendment" not in filing["title"] else int(match[2] or 1)
            reports.append((number, match[1], filing))
    replaced: dict[str, str] = {}
    for number, day, amendment in sorted(reports, key=lambda r: (r[0], r[2]["id"])):
        if number == 0:
            continue
        ours = _trades(amendment)
        scored = []
        for other_number, other_day, other in reports:
            if other_day == day and other_number < number and other["id"] not in replaced:
                theirs = _trades(other)
                shared = (ours & theirs).total() / max(ours.total(), theirs.total())
                if shared >= MIN_SHARED:
                    scored.append((shared, other["id"]))
        scored.sort(reverse=True)
        if scored and (len(scored) == 1 or scored[0][0] > scored[1][0]):
            replaced[scored[0][1]] = amendment["id"]
    return replaced
