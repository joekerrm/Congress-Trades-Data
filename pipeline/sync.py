"""Orchestration: new filings -> matched to members -> JSON files."""
import logging
from datetime import date

from .members import MemberDirectory, unmatched_profile
from .models import RawFiling
from .store import Store

log = logging.getLogger(__name__)


def new_filings(filings: list[RawFiling], store: Store) -> list[RawFiling]:
    return [f for f in filings if not store.is_processed(f.source, f.doc_id)]


def retry_unmatched(store: Store, directory: MemberDirectory) -> int:
    """Move filings whose member is now known (e.g. a newly sworn-in member)."""
    moved = 0
    for path, record in store.unmatched():
        filing = record["filings"][0]  # every filing here has the same filer
        profile = directory.match(
            filing["source"], filing["filedAs"], date.fromisoformat(filing["filingDate"]), filing["filingType"]
        )
        if profile:
            store.save_filings(profile, record["filings"])
            path.unlink()
            moved += len(record["filings"])
    return moved


def apply(filings: list[RawFiling], store: Store, directory: MemberDirectory) -> dict:
    """Save new filings and return counts. The caller must then call store.finish()."""
    counts = {"added": 0, "needsManualReview": 0, "unmatched": 0, "candidateAmendments": 0}
    counts["rematched"] = retry_unmatched(store, directory)
    grouped: dict[str, tuple[dict, list[dict]]] = {}
    for raw in filings:
        filing = raw.to_json()
        profile = directory.match(
            raw.source, filing["filedAs"], raw.filing_date, raw.filing_type)
        if profile is None:
            if raw.source == "house" and raw.filing_type == "amendment":
                # Nearly always a candidate. Left out of state so it is rechecked.
                counts["candidateAmendments"] += 1
                log.debug("Skipped amendment %s: %s", raw.doc_id, filing["filedAs"])
                continue
            profile = unmatched_profile(filing["filedAs"], raw.source)
            counts["unmatched"] += 1
            log.warning("No member match for %s: %s", raw.doc_id, filing["filedAs"])
        grouped.setdefault(profile["id"], (profile, []))[1].append(filing)
        store.mark_processed(filing)
        counts["added"] += 1
        counts["needsManualReview"] += filing["needsManualReview"]
    for profile, items in grouped.values():
        store.save_filings(profile, items)
    return counts
