"""Bills and resolutions, from Congress's official bulk files on GovInfo.gov.

Facts about this source:
  * One zip file per Congress and bill type, with one XML file per bill. Free,
    needs no key, and takes seconds, unlike asking Congress.gov about each member.
  * The Library of Congress gives nearly every bill one main topic ("policy
    area"), and about a quarter, including all that became law, detailed subjects.
"""
import io
import json
import logging
import xml.etree.ElementTree as ElementTree
import zipfile
from datetime import date, timedelta
from pathlib import Path

from ..bill_topics import add_topics
from .common import SourceError

log = logging.getLogger(__name__)

URL = "https://www.govinfo.gov/bulkdata/BILLSTATUS/{0}/{1}/BILLSTATUS-{0}-{1}.zip"
TYPES = ("hr", "s", "hres", "sres", "hjres", "sjres", "hconres", "sconres")
FIRST_CONGRESS = 119  # began in January 2025, like our trade reports
MIN_BILLS = 15000  # far fewer means the source is broken: the 119th Congress had over 21,000
REFRESH = timedelta(days=7)
FORMAT = 2  # raise this when the saved fields change, so that the file is made again


def is_due(file: Path, today: date) -> bool:
    if not file.exists():
        return True
    saved = json.loads(file.read_text(encoding="utf-8"))
    return saved.get("format") != FORMAT or today - date.fromisoformat(saved["updated"]) >= REFRESH


def parse(xml: bytes) -> dict | None:
    """One bill, or None if it has no sponsor."""
    bill = ElementTree.fromstring(xml).find("bill")

    def text(path):
        return " ".join((bill.findtext(path) or "").split()) or None

    sponsor = text("sponsors/item/bioguideId")
    if not sponsor:
        return None
    return {"member": sponsor, "congress": int(text("congress")), "type": text("type"), "number": int(text("number")),
            "title": text("title") or "Untitled", "introduced": text("introducedDate"), "topic": text("policyArea/name"),
            "action": text("latestAction/text"), "actionDate": text("latestAction/actionDate"),
            "law": bill.find("laws/item") is not None,
            "subjects": [s.findtext("name") for s in bill.findall("subjects/legislativeSubjects/item")]}


def download(session, today: date, timeout: int, least: int = MIN_BILLS) -> dict:
    """Return the contents of data/bills.json."""
    found = []
    newest = (today.year - 1789) // 2 + 1  # a new Congress begins on January 3 of each odd year
    for congress in range(FIRST_CONGRESS, newest + 1):
        for kind in TYPES:
            response = session.get(URL.format(congress, kind), timeout=timeout)
            if response.status_code == 404 and congress == newest:  # nothing introduced yet
                continue
            response.raise_for_status()
            with zipfile.ZipFile(io.BytesIO(response.content)) as files:
                found += filter(None, (parse(files.read(name)) for name in files.namelist() if name.endswith(".xml")))
    if len(found) < least:
        raise SourceError(f"GovInfo.gov listed only {len(found)} bills")
    log.info("Bills: %d", len(found))
    add_topics(found)
    return {"format": FORMAT, "updated": today.isoformat(),
            "bills": sorted(found, key=lambda b: (b["congress"], b["type"], b["number"]))}


def save(file: Path, content: dict) -> None:
    """One bill per line, so that each update adds little to the repository."""
    lines = ",\n".join(json.dumps(b, ensure_ascii=False, separators=(",", ":")) for b in content["bills"])
    file.write_text(f'{{"format": {content["format"]}, "updated": "{content["updated"]}", "bills": [\n{lines}\n]}}\n',
                    encoding="utf-8", newline="\n")


def by_member(content: dict) -> dict[str, list[dict]]:
    """Each member's bills, newest first."""
    result = {}
    for bill in sorted(content["bills"], key=lambda b: (b["introduced"], b["number"]), reverse=True):
        result.setdefault(bill["member"], []).append({k: v for k, v in bill.items() if k != "member"})
    return result
