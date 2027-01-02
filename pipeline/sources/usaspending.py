"""Federal contracts, from the USAspending.gov API. Free, and needs no key.

Facts about this source:
  * /recipient/ lists recipients with the money committed to them (obligated)
    over the last 12 months. Level "P" is a parent company with everything
    under it, so each contract is counted under one parent only.
  * Its parent records contain mistakes: in January 2027 CGI's contracts were
    under Timken. So we only use recipients checked by hand, listed in
    config/contract_recipients.json.
"""
import json
import logging
from datetime import date, timedelta
from pathlib import Path

from .common import SourceError

log = logging.getLogger(__name__)

API_URL = "https://api.usaspending.gov/api/v2/recipient/"
FLOOR = 25_000_000  # smaller totals are not read
PAGE_SIZE = 1000
MAX_PAGES = 15
REFRESH = timedelta(days=7)


def is_due(file: Path, today: date) -> bool:
    return not file.exists() or today - date.fromisoformat(json.loads(file.read_text(encoding="utf-8"))["updated"]) >= REFRESH


def download(session, checked: dict[str, str], today: date, timeout: int) -> dict:
    """Return the contents of data/contracts.json."""
    found = {}
    for page in range(1, MAX_PAGES + 1):
        response = session.post(API_URL, timeout=timeout, json={
            "order": "desc", "sort": "amount", "page": page, "limit": PAGE_SIZE, "award_type": "contracts"})
        response.raise_for_status()
        rows = response.json().get("results")
        if not rows:
            raise SourceError("USAspending.gov gave an unexpected answer")
        for row in rows:
            if row["id"] in checked and row["amount"] >= FLOOR:
                found[row["id"]] = {"id": row["id"], "company": checked[row["id"]],
                                    "name": " ".join(row["name"].split()), "amount": round(row["amount"])}
        if rows[-1]["amount"] < FLOOR:
            break
    else:
        raise SourceError("USAspending.gov listed more recipients than expected")
    if len(found) < len(checked) / 2:
        raise SourceError(f"only {len(found)} of {len(checked)} known contract recipients were found")
    log.info("Contracts: %d recipients", len(found))
    return {"updated": today.isoformat(), "floor": FLOOR,
            "recipients": sorted(found.values(), key=lambda r: (r["company"], -r["amount"]))}


def by_company(saved: dict) -> dict[str, dict]:
    result = {}
    for row in saved["recipients"]:
        entry = result.setdefault(row["company"], {"amount": 0, "updated": saved["updated"], "recipients": []})
        entry["amount"] += row["amount"]
        entry["recipients"].append({k: row[k] for k in ("id", "name", "amount")})
    return result
