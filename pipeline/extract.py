"""Download pending PTRs from either chamber and fill in their transactions."""
import logging
import os
from concurrent.futures import ProcessPoolExecutor

import requests

from . import config
from .client import make_session
from .sources import house_ptr, senate
from .sources.common import SourceError
from .store import Store

log = logging.getLogger(__name__)

MAX_WORKERS = 4  # also caps simultaneous requests to the House site


def _parse(parser, content, filing: dict) -> tuple[str, list[dict] | None, str | None]:
    try:
        return "parsed", parser(content, filing["docId"]), None
    except Exception as exc:  # one broken report must not stop the others
        return "manual_review", None, f"{type(exc).__name__}: {exc}"


def _extract_house(filing: dict) -> tuple[str, list[dict] | None, str | None]:
    """Return (outcome, transactions, reason). Runs in a worker process."""
    try:
        response = make_session().get(filing["sourceUrl"], timeout=config.TIMEOUT_SECONDS)
        response.raise_for_status()
    except requests.RequestException as exc:
        return "download_failed", None, str(exc)
    return _parse(house_ptr.parse_ptr, response.content, filing)


def _extract_senate(filings: list[dict]) -> list[tuple]:
    """One at a time, because all requests share the session that agreed to the terms."""
    session = make_session()
    try:
        senate.accept_agreement(session, config.TIMEOUT_SECONDS)
    except (requests.RequestException, SourceError) as exc:
        return [("download_failed", None, str(exc))] * len(filings)
    results = []
    for filing in filings:
        try:
            html = senate.fetch_report(session, filing["sourceUrl"], config.TIMEOUT_SECONDS)
        except (requests.RequestException, SourceError) as exc:
            results.append(("download_failed", None, str(exc)))
            continue
        results.append(_parse(senate.parse_ptr, html, filing))
    return results


def _wanted(filing: dict, retry_failed: bool) -> bool:
    if filing["filingType"] != "ptr":
        return False
    failed_before = filing["parseStatus"] == "manual_review" and filing["format"] == "electronic"
    return filing["parseStatus"] == "pending" or (retry_failed and failed_before)


def _extract_all(filings: list[dict]) -> list[tuple]:
    """Results in the same order as the filings."""
    house = [f for f in filings if f["source"] == "house"]
    senators = [f for f in filings if f["source"] == "senate"]
    results = dict(zip((f["id"] for f in senators), _extract_senate(senators) if senators else []))
    if len(house) < 2:
        results |= {f["id"]: _extract_house(f) for f in house}
    else:
        with ProcessPoolExecutor(min(MAX_WORKERS, os.cpu_count() or 1)) as pool:
            results |= zip((f["id"] for f in house), pool.map(_extract_house, house))
    return [results[f["id"]] for f in filings]


def extract_pending(store: Store, retry_failed: bool = False, run=_extract_all) -> dict:
    """Parse every pending PTR. Failed downloads stay pending for the next run."""
    counts = {"parsed": 0, "parseFailed": 0, "downloadFailed": 0, "transactions": 0}
    jobs = [(record["member"], filing) for record in store.member_records()
            for filing in record["filings"] if _wanted(filing, retry_failed)]
    changed: dict[str, tuple[dict, list[dict]]] = {}
    for (member, filing), result in zip(jobs, run([filing for _, filing in jobs]), strict=True):
        outcome, transactions, reason = result
        if outcome == "download_failed":
            counts["downloadFailed"] += 1
            log.warning("Could not download %s; will retry next run: %s", filing["id"], reason)
            continue
        if outcome == "manual_review":
            counts["parseFailed"] += 1
            log.warning("Could not parse %s; flagged for review: %s", filing["id"], reason)
        else:
            counts["parsed"] += 1
            counts["transactions"] += len(transactions)
        filing = {**filing, "parseStatus": outcome, "transactions": transactions,
                  "needsManualReview": outcome == "manual_review"}
        changed.setdefault(member["id"], (member, []))[1].append(filing)
        store.mark_processed(filing)
    for member, filings in changed.values():
        store.save_filings(member, filings)
    return counts
