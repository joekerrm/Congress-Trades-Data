"""U.S. House Clerk: annual ZIP/XML index -> filings with official PDF links.

Facts about this source, checked against the 2025 and 2026 indexes:
  * <Year> is the year a report covers, so the previous year's index keeps
    growing (2025 annual reports arrive through August 2026 and later).
    Always read both years.
  * The new year's ZIP returns 404 until the Clerk first publishes it.
  * The index can repeat a DocID.
  * Seven-digit DocIDs are paper filings: scanned images with no text layer.
  * Most rows are candidates, extensions and notices, not member disclosures.
"""
import io
import logging
import re
import zipfile
from datetime import date, datetime
from xml.etree import ElementTree

from ..models import RawFiling
from .common import SourceError

log = logging.getLogger(__name__)

BASE_URL = "https://disclosures-clerk.house.gov/public_disc"

# The Clerk's index does not explain its codes. These meanings were read off
# sample documents of each type.
FILING_TYPES = {
    "P": "ptr",
    "O": "annual",
    "A": "amendment",  # candidates use this code too; see members.py
    "T": "termination",
    "H": "new_filer",
    "B": "blind_trust",
}
# Deliberately excluded: C candidate report, D campaign notice, E termination
# exemption, G gift waiver request, W candidate withdrawal, X extension request.
IGNORED_TYPES = frozenset("CDEGWX")


def index_url(year: int) -> str:
    return f"{BASE_URL}/financial-pdfs/{year}FD.zip"


def pdf_url(filing_code: str, year: int, doc_id: str) -> str:
    folder = "ptr-pdfs" if filing_code == "P" else "financial-pdfs"
    return f"{BASE_URL}/{folder}/{year}/{doc_id}.pdf"


def is_scanned(doc_id: str) -> bool:
    return len(doc_id) == 7


def years_to_check(today: date) -> list[int]:
    # An index holds trade reports of its own year, but annual reports about it
    # and their amendments, which are filed one or more years later.
    return [today.year - 2, today.year - 1, today.year]


def fetch_index(session, year: int, today: date, timeout: int) -> bytes | None:
    """Return the index XML, or None if a new year's index is not out yet."""
    response = session.get(index_url(year), timeout=timeout)
    # The Clerk answers 404 or 403 for a file that does not exist.
    if response.status_code in (403, 404) and year == today.year and today.month == 1:
        log.warning("House %s index is not published yet; skipping", year)
        return None
    response.raise_for_status()
    try:
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            return archive.read(f"{year}FD.xml")
    except (zipfile.BadZipFile, KeyError) as exc:
        raise SourceError(f"House {year} index is not the expected ZIP: {exc}") from exc


def parse_index(xml: bytes) -> list[RawFiling]:
    """Turn index XML into unique, in-scope filings."""
    rows = ElementTree.fromstring(xml).findall("Member")
    if not rows:
        raise SourceError("House index has no <Member> rows; the format may have changed")

    filings: dict[str, RawFiling] = {}
    for row in rows:
        def text(tag: str) -> str:
            return (row.findtext(tag) or "").strip()

        code, doc_id = text("FilingType"), text("DocID")
        if code not in FILING_TYPES:
            if code not in IGNORED_TYPES:
                log.warning("Unknown House filing type %r (DocID %s); skipped", code, doc_id)
            continue
        if not re.fullmatch(r"\d+", doc_id):
            log.warning("Invalid House DocID %r; skipped", doc_id)
            continue
        try:
            filed = datetime.strptime(text("FilingDate"), "%m/%d/%Y").date()
            year = int(text("Year"))
        except ValueError:
            # Not recorded in state, so it is retried once the Clerk fixes it.
            log.warning("House DocID %s has a bad date or year; skipped", doc_id)
            continue
        filings[doc_id] = RawFiling(
            source="house",
            doc_id=doc_id,
            filing_type=FILING_TYPES[code],
            report_year=year,
            filing_date=filed,
            is_scanned=is_scanned(doc_id),
            source_url=pdf_url(code, year, doc_id),
            prefix=text("Prefix"),
            first=text("First"),
            last=text("Last"),
            state_district=text("StateDst"),
        )
    return list(filings.values())


def fetch_filings(session, today: date, timeout: int, years=None) -> list[RawFiling]:
    filings = []
    for year in years or years_to_check(today):
        xml = fetch_index(session, year, today, timeout)
        if xml is not None:
            found = parse_index(xml)
            log.info("House %s index: %d in-scope filings", year, len(found))
            filings += found
    return filings
