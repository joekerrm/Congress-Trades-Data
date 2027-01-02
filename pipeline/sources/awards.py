"""Single federal contracts of $50 million or more, from the USAspending.gov API. Free, and needs no key.

Facts about this source:
  * "new_awards_only" finds contracts first signed in a period. Defense contracts appear about 90 days late,
    so each run reads the last four months again.
  * The amount is what has been committed so far, which can be more than on the first day.
  * Recipients have names, not tickers. OWNED lists subsidiaries whose names do not show their owner.
"""
import json
import logging
from datetime import date, timedelta
from pathlib import Path

from ..company_names import CompanyNames, normalize
from .common import SourceError

log = logging.getLogger(__name__)

API_URL = "https://api.usaspending.gov/api/v2/search/spending_by_award/"
FLOOR = 50_000_000
START = date(2025, 1, 1)
AGAIN = timedelta(days=120)
REFRESH = timedelta(days=7)
MAX_PAGES = 20
OWNED = {"QTC MEDICAL SERVICES INC": "LDOS", "OPTUMSERVE HEALTH SERVICES, INC.": "UNH", "DELL FEDERAL SYSTEMS L.P": "DELL",
         "ACCENTURE FEDERAL SERVICES LLC": "ACN", "AMENTUM SERVICES, INC.": "AMTM", "VETERANS EVALUATION SERVICES, INC": "MMS",
         "AMI METALS, INC": "RS"}


def load(file: Path) -> dict:
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else {"updated": None, "awards": []}


def is_due(file: Path, today: date) -> bool:
    updated = load(file)["updated"]
    return not updated or today - date.fromisoformat(updated) >= REFRESH


def download(session, saved: dict, names: CompanyNames, recipients: list[dict], today: date, timeout: int) -> dict:
    """Return the contents of data/awards.json, adding new contracts to the saved ones."""
    since = today - AGAIN if saved["updated"] else START
    known = {normalize(r["name"]): r["company"] for r in recipients}
    found = {a["id"]: a for a in saved["awards"]}
    for page in range(1, MAX_PAGES + 1):
        response = session.post(API_URL, timeout=timeout, json={
            "filters": {"time_period": [{"start_date": since.isoformat(), "end_date": today.isoformat(), "date_type": "new_awards_only"}],
                        "award_type_codes": ["A", "B", "C", "D"], "award_amounts": [{"lower_bound": FLOOR}]},
            "fields": ["Award ID", "Recipient Name", "Award Amount", "Base Obligation Date", "Awarding Agency"],
            "sort": "Award Amount", "order": "desc", "limit": 100, "page": page})
        response.raise_for_status()
        body = response.json()
        if "results" not in body:
            raise SourceError("USAspending.gov gave an unexpected answer")
        for row in body["results"]:
            name = row["Recipient Name"]
            company = OWNED.get(name) or known.get(normalize(name)) or names.find(name)
            if company and row["Base Obligation Date"]:
                found[row["generated_internal_id"]] = {
                    "id": row["generated_internal_id"], "company": company, "amount": round(row["Award Amount"]),
                    "date": row["Base Obligation Date"], "agency": row["Awarding Agency"],
                    "url": "https://www.usaspending.gov/award/" + row["generated_internal_id"]}
        if not body["page_metadata"]["hasNext"]:
            break
    else:
        raise SourceError("USAspending.gov listed more contracts than expected")
    log.info("Large contracts: %d matched", len(found))
    return {"updated": today.isoformat(), "floor": FLOOR, "awards": sorted(found.values(), key=lambda a: (a["date"], a["id"]))}


def save(file: Path, content: dict) -> None:
    rows = ",\n".join(json.dumps(a, ensure_ascii=False, separators=(",", ":")) for a in content["awards"])
    head = json.dumps({k: v for k, v in content.items() if k != "awards"})[:-1]
    temp = file.with_suffix(".tmp")
    temp.write_text(f'{head}, "awards": [\n{rows}\n]}}\n', encoding="utf-8", newline="\n")
    temp.replace(file)
