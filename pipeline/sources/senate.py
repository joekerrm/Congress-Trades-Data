"""U.S. Senate eFD: search results -> filings, and PTR pages -> trades.

Facts about this source, checked against all filings since January 2025:
  * Every session must first accept the statutory use agreement. A link opened
    without that redirects to the agreement page.
  * Search results give names but no state.
  * Links under /view/paper/ are page images with no text.
  * An amended PTR restates the whole report; see pipeline/amendments.py.
  * A PTR page states its own number of trades, which we check.
"""
import re
import time
from datetime import date, datetime

from bs4 import BeautifulSoup

from ..models import RawFiling
from .common import ParseError, SourceError, parse_amount, parse_date

BASE_URL = "https://efdsearch.senate.gov"
AGREEMENT_URL = f"{BASE_URL}/search/home/"
PAGE_SIZE = 100
PAUSE_SECONDS = 0.2

REPORT_TYPES = "[7,11,14]"  # annual, periodic transactions, blind trusts
FILER_TYPES = "[1,5]"  # senators and former senators, not candidates

TITLES = (
    ("Periodic Transaction Report", "ptr"),
    ("Annual Report", "annual"),
    ("Termination", "termination"),  # older ones lack the word "Report"
    ("New Filer Report", "new_filer"),
    ("Blind Trust", "blind_trust"),
    ("Candidate Report", None),  # skipped, as for the House
)
HEADER = ["#", "Transaction Date", "Owner", "Ticker", "Asset Name", "Asset Type",
          "Type", "Amount", "Comment"]
OWNERS = {"Self": "self", "Spouse": "spouse", "Joint": "joint", "Child": "dependent_child"}
TYPES = {"Purchase": "purchase", "Sale (Full)": "sale", "Sale (Partial)": "partial_sale",
         "Exchange": "exchange"}


def accept_agreement(session, timeout: int) -> None:
    page = session.get(AGREEMENT_URL, timeout=timeout)
    page.raise_for_status()
    token = BeautifulSoup(page.text, "html.parser").find("input", {"name": "csrfmiddlewaretoken"})
    if token is None:
        raise SourceError("Senate agreement page has no CSRF token; the site may have changed")
    response = session.post(
        AGREEMENT_URL,
        data={"csrfmiddlewaretoken": token["value"], "prohibition_agreement": "1"},
        headers={"Referer": AGREEMENT_URL},
        timeout=timeout,
    )
    response.raise_for_status()
    if response.url.startswith(AGREEMENT_URL):
        raise SourceError("Senate site did not accept the use agreement")


def search(session, since: date, timeout: int) -> list[list[str]]:
    """Return every result row. Raises unless we got as many as the site reports."""
    rows: list[list[str]] = []
    while True:
        token = session.cookies.get("csrftoken")
        response = session.post(
            f"{BASE_URL}/search/report/data/",
            data={
                "start": len(rows), "length": PAGE_SIZE,
                "report_types": REPORT_TYPES, "filer_types": FILER_TYPES,
                "submitted_start_date": f"{since:%m/%d/%Y} 00:00:00", "submitted_end_date": "",
                "candidate_state": "", "senator_state": "", "office_id": "",
                "first_name": "", "last_name": "", "csrfmiddlewaretoken": token,
            },
            headers={"Referer": f"{BASE_URL}/search/", "X-CSRFToken": token},
            timeout=timeout,
        )
        response.raise_for_status()
        try:
            result = response.json()
            page, total = result["data"], result["recordsFiltered"]
        except (ValueError, KeyError) as exc:
            raise SourceError(f"Senate search gave an unexpected answer: {exc!r}") from exc
        rows += page
        if len(rows) >= total:
            break
        if not page:
            raise SourceError(f"Senate search stopped at {len(rows)} of {total} results")
        time.sleep(PAUSE_SECONDS)
    if not rows:
        raise SourceError("Senate search found nothing; the site may have changed")
    return rows


def parse_row(row: list[str]) -> RawFiling | None:
    """Turn a search result into a filing, or None for a type we leave out."""
    first, last, _office, link_html, filed = row
    link = BeautifulSoup(link_html, "html.parser").a
    match = link and re.fullmatch(r"/search/view/([a-z-]+)/([0-9a-fA-F-]{36})/", link.get("href", ""))
    if not match:
        raise SourceError(f"Unexpected link in Senate results: {link_html!r}")
    title = " ".join(link.get_text().split())
    for start, filing_type in TITLES:
        if title.startswith(start):
            break
    else:
        raise SourceError(f"Unknown Senate report type: {title!r}")
    if filing_type is None:
        return None
    if filing_type == "annual" and "(Amendment" in title:
        filing_type = "amendment"
    filed_on = datetime.strptime(filed, "%m/%d/%Y").date()
    year = re.search(r"\b(20\d\d)\b", title)
    return RawFiling(
        source="senate",
        doc_id=match[2].lower(),
        filing_type=filing_type,
        report_year=int(year[1]) if year else filed_on.year,
        filing_date=filed_on,
        is_scanned=match[1] == "paper",
        source_url=f"{BASE_URL}{match[0]}",
        prefix="",
        first=" ".join(first.split()),
        last=" ".join(last.split()),
        state_district=None,
        title=title,
    )


def fetch_filings(session, today: date, timeout: int, years=None) -> list[RawFiling]:
    """Return filings made since January 1 of the earliest year (default: last year)."""
    since = date(min(years) if years else today.year - 1, 1, 1)
    accept_agreement(session, timeout)
    filings = [parse_row(row) for row in search(session, since, timeout)]
    return list({f.doc_id: f for f in filings if f}.values())


def fetch_report(session, url: str, timeout: int) -> str:
    time.sleep(PAUSE_SECONDS)
    response = session.get(url, timeout=timeout)
    response.raise_for_status()
    if response.url.startswith(AGREEMENT_URL):
        raise SourceError("Senate session expired")
    return response.text


def _clean(node) -> str:
    return " ".join(node.get_text(" ").split())


def _optional(text: str) -> str | None:
    return None if text in ("", "--") else text


def _transaction(cells: list, doc_id: str) -> dict:
    number, traded, owner, ticker, _asset, asset_type, kind, amount, comment = map(_clean, cells)
    if owner not in OWNERS:
        raise ParseError(f"unknown owner: {owner!r}")
    if kind not in TYPES:
        raise ParseError(f"unknown transaction type: {kind!r}")
    # Extra facts (coupon, strike price, company) sit in muted blocks under the name.
    details = [_clean(block.extract()) for block in cells[4].find_all("div", class_="text-muted")]
    name = _clean(cells[4])
    if not name:
        raise ParseError("empty asset name")
    if not re.fullmatch(r"[A-Z0-9]+(?:[.\-/$][A-Z0-9]+)*", ticker):
        # Blank, or two tickers for an exchange (the name describes both sides).
        # Some filers put the ticker in the name instead: "Heineken NV ADR (HEINY)".
        in_name = re.search(r"\(([A-Z]{1,5})\)$", name)
        ticker = in_name[1] if in_name and asset_type == "Stock" and kind != "Exchange" else None
    low, high = parse_amount(amount)
    return {
        "id": f"senate-{doc_id}-{number}",
        "sourceId": None,
        "owner": OWNERS[owner],
        "assetName": name,
        "ticker": ticker,
        "assetType": _optional(asset_type),
        "type": TYPES[kind],
        "transactionDate": parse_date(traded),
        "notificationDate": None,
        "amountMin": low,
        "amountMax": high,
        "capitalGainsOver200": None,
        "status": None,
        "account": None,
        "location": None,
        "description": "; ".join(details) or None,
        "comments": _optional(comment),
    }


def parse_ptr(html: str, doc_id: str) -> list[dict]:
    """Return every trade on a PTR page, or raise ParseError."""
    soup = BeautifulSoup(html, "html.parser")
    stated = re.search(r"\((\d+) transactions? total\)", _clean(soup))
    tables = soup.find_all("table")
    if not stated or len(tables) != 1:
        raise ParseError("not a transaction report page")
    if [_clean(th) for th in tables[0].find_all("th")] != HEADER:
        raise ParseError("the trade table has different columns")
    rows = [row.find_all("td") for row in tables[0].tbody.find_all("tr")]
    if len(rows) != int(stated[1]) or any(len(cells) != len(HEADER) for cells in rows):
        raise ParseError(f"page says {stated[1]} trades but the table has {len(rows)}")
    trades = [_transaction(cells, doc_id) for cells in rows]
    if not trades or len({t["id"] for t in trades}) != len(trades):
        raise ParseError("no trades, or repeated row numbers")
    return trades
