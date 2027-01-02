"""Bills and resolutions each member sponsored, from the Congress.gov API.

Facts about this source:
  * It needs a free key, in CONGRESS_API_KEY, and allows 5,000 requests an hour.
    The key goes in a header, so that it is never part of a logged address.
  * A member's list also holds amendments, which have no bill type. They are left out.
  * Topics ("policy areas") are assigned by the Library of Congress, sometimes
    weeks after a bill is introduced.
"""
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

from .common import SourceError

log = logging.getLogger(__name__)

API_URL = "https://api.congress.gov/v3/member/{}/sponsored-legislation"
FIRST_CONGRESS = 119  # began in January 2025, like our trade reports
PAGE_SIZE = 250
AT_ONCE = 6  # an answer can take 5 seconds, and there are over 500 members
MIN_BILLS = 5000  # far fewer means the source is broken: the 119th Congress had over 20,000
REFRESH = timedelta(days=7)
TYPES = {"HR", "S", "HRES", "SRES", "HJRES", "SJRES", "HCONRES", "SCONRES"}


def is_due(file: Path, today: date) -> bool:
    return not file.exists() or today - date.fromisoformat(json.loads(file.read_text(encoding="utf-8"))["updated"]) >= REFRESH


def compact(member: str, bill: dict) -> dict | None:
    if bill.get("type") not in TYPES or bill["congress"] < FIRST_CONGRESS:
        return None
    action = bill.get("latestAction") or {}
    return {"member": member, "congress": bill["congress"], "type": bill["type"], "number": int(bill["number"]),
            "title": " ".join(bill["title"].split()), "introduced": bill["introducedDate"],
            "topic": (bill.get("policyArea") or {}).get("name"),
            "action": action.get("text"), "actionDate": action.get("actionDate")}


def sponsored(session, member: str, key: str, timeout: int) -> list[dict]:
    """One member's bills since FIRST_CONGRESS. The source lists the newest first."""
    bills, offset = [], 0
    while True:
        response = session.get(API_URL.format(member), timeout=timeout, headers={"X-Api-Key": key},
                               params={"format": "json", "limit": PAGE_SIZE, "offset": offset})
        if response.status_code == 404:  # nothing for this person
            return bills
        response.raise_for_status()
        page = response.json().get("sponsoredLegislation")
        if page is None:
            raise SourceError("Congress.gov gave an unexpected answer")
        bills += filter(None, (compact(member, bill) for bill in page))
        if len(page) < PAGE_SIZE or page[-1]["congress"] < FIRST_CONGRESS:
            return bills
        offset += PAGE_SIZE


def download(session, members: list[str], key: str, today: date, timeout: int, least: int = MIN_BILLS) -> dict:
    """Return the contents of data/bills.json."""
    with ThreadPoolExecutor(AT_ONCE) as pool:
        lists = list(pool.map(lambda member: sponsored(session, member, key, timeout), members))
    found = {(bill["congress"], bill["type"], bill["number"]): bill for bills in lists for bill in bills}
    if len(found) < least:
        raise SourceError(f"Congress.gov listed only {len(found)} bills")
    log.info("Bills: %d", len(found))
    return {"updated": today.isoformat(), "bills": [found[k] for k in sorted(found)]}


def save(file: Path, content: dict) -> None:
    """One bill per line, so that each update adds little to the repository."""
    lines = ",\n".join(json.dumps(b, ensure_ascii=False, separators=(",", ":")) for b in content["bills"])
    file.write_text(f'{{"updated": "{content["updated"]}", "bills": [\n{lines}\n]}}\n', encoding="utf-8", newline="\n")


def by_member(content: dict) -> dict[str, list[dict]]:
    """Each member's bills, newest first."""
    result = {}
    for bill in sorted(content["bills"], key=lambda b: (b["introduced"], b["number"]), reverse=True):
        result.setdefault(bill["member"], []).append({k: v for k, v in bill.items() if k != "member"})
    return result
