"""Reported assets and debts per member and year, from annual reports.

data/wealth.jsonl holds one line per report read, sorted. For each year the
newest readable version counts: an amended report restates the schedules.
Reports are as of December 31 of their year. wealth_sync.py adds new reports;
this file needs only the standard library, because the website build uses it.
"""
import json
import os
from pathlib import Path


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
