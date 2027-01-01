"""Download pending PTRs and fill in their transactions."""
import logging
import os
from concurrent.futures import ProcessPoolExecutor

import requests

from . import config
from .client import make_session
from .sources.house_ptr import parse_ptr
from .store import Store

log = logging.getLogger(__name__)

MAX_WORKERS = 4  # also caps simultaneous requests to the House site


def extract(filing: dict) -> tuple[str, list[dict] | None, str | None]:
    """Return (outcome, transactions, reason). Runs in a worker process."""
    try:
        response = make_session().get(filing["sourceUrl"], timeout=config.TIMEOUT_SECONDS)
        response.raise_for_status()
    except requests.RequestException as exc:
        return "download_failed", None, str(exc)
    try:
        return "parsed", parse_ptr(response.content, filing["docId"]), None
    except Exception as exc:  # a broken PDF must not stop the other filings
        return "manual_review", None, f"{type(exc).__name__}: {exc}"


def _wanted(filing: dict, retry_failed: bool) -> bool:
    if filing["source"] != "house" or filing["filingType"] != "ptr":
        return False
    failed_before = filing["parseStatus"] == "manual_review" and filing["format"] == "electronic"
    return filing["parseStatus"] == "pending" or (retry_failed and failed_before)


def _extract_all(filings: list[dict]):
    if len(filings) < 2:
        return [extract(f) for f in filings]
    with ProcessPoolExecutor(min(MAX_WORKERS, os.cpu_count() or 1)) as pool:
        return list(pool.map(extract, filings))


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
