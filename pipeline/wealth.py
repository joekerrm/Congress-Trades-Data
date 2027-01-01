"""Reported assets and debts per member and year, from annual reports.

data/wealth.jsonl holds one line per report read, sorted. For each year the
newest readable version counts: an amended report restates the schedules.
Reports are as of December 31 of their year.
"""
import json
import logging
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import requests

from . import config
from .client import make_session
from .models import RawFiling
from .sources import annual, senate
from .sources.common import SourceError

log = logging.getLogger(__name__)

FIRST_YEAR = 2021
MAX_WORKERS = 3


def year_covered(filing: RawFiling) -> int:
    """Paper Senate reports have no year in the title. They cover the year before."""
    if filing.source == "senate" and filing.is_scanned:
        return filing.filing_date.year - 1
    return filing.report_year


def _order(report: dict) -> tuple:
    return report["member"], report["year"], report["filed"], report["id"]


class WealthStore:
    def __init__(self, data_dir: Path):
        self.path = data_dir / "wealth.jsonl"
        lines = self.path.read_text(encoding="utf-8").splitlines() if self.path.exists() else []
        self.reports = {r["id"]: r for r in map(json.loads, lines)}

    def save(self, reports: list[dict]) -> None:
        self.reports.update((r["id"], r) for r in reports)
        text = "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n"
                       for r in sorted(self.reports.values(), key=_order))
        temp = self.path.with_suffix(".tmp")
        temp.write_text(text, encoding="utf-8", newline="\n")
        os.replace(temp, self.path)


def _read(parser, content, filing: RawFiling) -> dict | None:
    try:
        return {name: annual.total(values) for name, values in parser(content, filing.doc_id).items()}
    except Exception as exc:  # one odd report must not stop the others
        log.warning("Could not read annual report %s: %s: %s", filing.doc_id, type(exc).__name__, exc)
        return None


def read_house(filing: RawFiling) -> tuple[bool, dict | None]:
    """Return (downloaded, totals). Runs in a worker process."""
    try:
        response = make_session().get(filing.source_url, timeout=config.TIMEOUT_SECONDS)
        response.raise_for_status()
    except requests.RequestException:
        return False, None
    return True, _read(annual.parse_house, response.content, filing)


def read_senate(filings: list[RawFiling]) -> list[tuple[bool, dict | None]]:
    results, session = [], make_session()
    try:
        senate.accept_agreement(session, config.TIMEOUT_SECONDS)
    except (requests.RequestException, SourceError):
        return [(False, None)] * len(filings)
    for filing in filings:
        try:
            html = senate.fetch_report(session, filing.source_url, config.TIMEOUT_SECONDS)
        except (requests.RequestException, SourceError):
            results.append((False, None))
        else:
            results.append((True, _read(annual.parse_senate, html, filing)))
    return results


def read_all(filings: list[RawFiling]) -> list[tuple[bool, dict | None]]:
    house = [f for f in filings if f.source == "house"]
    senators = [f for f in filings if f.source == "senate"]
    results = dict(zip((f.doc_id for f in senators), read_senate(senators) if senators else []))
    if len(house) < 2:
        results |= {f.doc_id: read_house(f) for f in house}
    else:
        with ProcessPoolExecutor(min(MAX_WORKERS, os.cpu_count() or 1)) as pool:
            results |= zip((f.doc_id for f in house), pool.map(read_house, house))
    return [results[f.doc_id] for f in filings]


def sync(filings: list[RawFiling], directory, store: WealthStore, read=read_all) -> dict:
    """Read annual reports not seen before. Failed downloads are retried next run."""
    wanted = []
    for filing in filings:
        if (filing.filing_type not in ("annual", "amendment") or year_covered(filing) < FIRST_YEAR
                or f"{filing.source}-{filing.doc_id}" in store.reports):
            continue
        profile = directory.match(filing.source, filing.to_json()["filedAs"], filing.filing_date, filing.filing_type)
        if profile:
            wanted.append((profile["id"], filing))
    readable = [f for _, f in wanted if not f.is_scanned]
    results = dict(zip((f.doc_id for f in readable), read(readable) if readable else []))
    reports = []
    for member_id, filing in wanted:
        downloaded, totals = results.get(filing.doc_id, (True, None))  # scanned: nothing to read
        if downloaded:
            reports.append({
                "id": f"{filing.source}-{filing.doc_id}", "member": member_id, "year": year_covered(filing),
                "filed": filing.filing_date.isoformat(), "amendment": filing.filing_type == "amendment",
                "url": filing.source_url, **(totals or {"assets": None, "debts": None})})
    if reports:
        store.save(reports)
    return {"annualReports": len(reports), "annualReportsUnread": sum(r["assets"] is None for r in reports)}


def by_member(reports) -> dict[str, list[dict]]:
    """One entry per member and year, oldest first."""
    groups: dict[tuple, list[dict]] = {}
    for report in sorted(reports, key=_order):
        groups.setdefault((report["member"], report["year"]), []).append(report)
    result: dict[str, list[dict]] = {}
    for (member_id, year), versions in groups.items():
        first = next((r for r in versions if not r["amendment"]), None)
        if first is None and versions[0]["id"].startswith("house-"):
            continue  # amends a report filed as a candidate, which has another end date
        readable = [r for r in versions if r["assets"] and (first is None or r["filed"] >= first["filed"])]
        best = readable[-1] if readable else versions[-1]
        result.setdefault(member_id, []).append({
            "year": year, "filed": best["filed"], "url": best["url"], "assets": best["assets"], "debts": best["debts"],
            # A newer version exists that we could not read.
            "newerUnread": bool(readable) and versions[-1]["assets"] is None,
        })
    return result
