"""Lobbying reports (Lobbying Disclosure Act) from the LDA.gov API.

Facts about this source:
  * Limits are 15 requests a minute, or 120 with a free key in LDA_API_KEY.
    Pages hold at most 25 filings. We stay under the limit.
  * Results can be read in the order they were posted, so a cursor (the last
    posting time seen) is enough to resume. The cursor time is inclusive.
  * The terms require citing the access date and a disclaimer; see site/about.html.

Filings are appended to data/lobbying/<month posted>.jsonl, one per line and
never rewritten, which keeps the repository small. Registrations and reports of
"no activity" are left out.
"""
import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from .common import SourceError

log = logging.getLogger(__name__)

API_URL = "https://lda.gov/api/v1/filings/"
START = "2026-01-01T00:00:00-05:00"
SAVE_EVERY = 20  # pages
# Q1 report, 1T termination, 1A amendment, 1@ amended termination. A final Y means
# "no activity": skipped, unless it is an amendment that corrects an earlier amount.
REPORT_TYPE = re.compile(r"Q([1-4])|([1-4])T|([1-4])[A@]Y?")


def compact(filing: dict) -> dict | None:
    """Keep what the site uses, or None for a filing without lobbying activity."""
    match = REPORT_TYPE.fullmatch(filing["filing_type"])
    if not match:
        return None

    def dollars(value):
        return None if value is None else round(float(value))

    return {
        "id": filing["filing_uuid"],
        "type": filing["filing_type"],
        "year": filing["filing_year"],
        "quarter": int(match[1] or match[2] or match[3]),
        "posted": filing["dt_posted"],
        "registrant": " ".join(filing["registrant"]["name"].split()),
        "client": " ".join(filing["client"]["name"].split()),
        "income": dollars(filing["income"]),
        "expenses": dollars(filing["expenses"]),
        "issues": sorted({a["general_issue_code_display"] for a in filing["lobbying_activities"]}),
    }


class LobbyingStore:
    def __init__(self, data_dir: Path):
        self.folder = data_dir / "lobbying"
        self.cursor_file = self.folder / "cursor.json"
        self.cursor, self.retrieved = START, None
        if self.cursor_file.exists():
            saved = json.loads(self.cursor_file.read_text(encoding="utf-8"))
            self.cursor, self.retrieved = saved["posted"], saved["retrieved"]
        self._known: dict[str, set[str]] = {}

    def _path(self, month: str) -> Path:
        return self.folder / f"{month}.jsonl"

    def _ids(self, month: str) -> set[str]:
        if month not in self._known:
            path = self._path(month)
            lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
            self._known[month] = {json.loads(line)["id"] for line in lines}
        return self._known[month]

    def append(self, filings: list[dict], cursor: str) -> int:
        """Add new filings, then move the cursor. Safe to repeat after a crash."""
        self.folder.mkdir(parents=True, exist_ok=True)
        added = 0
        for filing in filings:
            month = filing["posted"][:7]
            if filing["id"] in self._ids(month):
                continue
            with self._path(month).open("a", encoding="utf-8", newline="\n") as file:
                file.write(json.dumps(filing, ensure_ascii=False, separators=(",", ":")) + "\n")
            self._ids(month).add(filing["id"])
            added += 1
        self.cursor = cursor
        # LDA.gov's terms require showing the date the data was retrieved.
        self.retrieved = datetime.now(timezone.utc).date().isoformat()
        self.cursor_file.write_text(json.dumps({"posted": cursor, "retrieved": self.retrieved}) + "\n",
                                    encoding="utf-8", newline="\n")
        return added

    def read_all(self) -> list[dict]:
        return [json.loads(line) for path in sorted(self.folder.glob("*.jsonl"))
                for line in path.read_text(encoding="utf-8").splitlines()]


def sync(session, store: LobbyingStore, minutes: float, timeout: int,
         clock=time.monotonic, sleep=time.sleep) -> dict:
    """Read filings posted since the cursor, for at most the given minutes."""
    key = os.environ.get("LDA_API_KEY")
    headers = {"Authorization": f"Token {key}"} if key else {}
    interval = 60 / (110 if key else 14)
    deadline = clock() + minutes * 60
    url, params = API_URL, {"filing_dt_posted_after": store.cursor, "ordering": "dt_posted", "page_size": 25}
    added, pages, waiting, cursor, finished = 0, 0, [], store.cursor, False
    try:
        while clock() < deadline:
            started = clock()
            response = session.get(url, params=params, headers=headers, timeout=timeout)
            response.raise_for_status()
            page = response.json()
            if "results" not in page:
                raise SourceError("LDA.gov gave an unexpected answer")
            waiting += filter(None, map(compact, page["results"]))
            if page["results"]:
                cursor = page["results"][-1]["dt_posted"]
            pages += 1
            url, params = page["next"], None
            if not url:
                finished = True
                break
            if not url.startswith(API_URL):
                raise SourceError(f"LDA.gov sent an unexpected next page: {url}")
            if pages % SAVE_EVERY == 0:
                added += store.append(waiting, cursor)
                waiting = []
                log.info("Lobbying: read up to %s", cursor)
            sleep(max(0, interval - (clock() - started)))
    finally:
        if pages:
            added += store.append(waiting, cursor)
    if not finished:
        log.warning("Lobbying: time is up at %s; the next run continues from there", cursor)
    return {"lobbyingAdded": added, "lobbyingUpToDate": finished}
