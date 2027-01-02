"""Campaign totals, from the Federal Election Commission's bulk files.

Facts about this source:
  * weball<year>.zip has one line per candidate with money in a two-year period.
    Free, and needs no key. Columns are described at
    fec.gov/campaign-finance-data/all-candidates-file-description/
  * Someone who ran for both the House and the Senate has two candidate IDs. If
    both use one campaign committee, both lines show the same money, so lines
    are never added together.
  * Only totals are used. Donors are private people, and their names are not read.
"""
import io
import json
import logging
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

from .common import SourceError

log = logging.getLogger(__name__)

URL = "https://www.fec.gov/files/bulk-downloads/{0}/weball{1:02}.zip"
FIRST_PERIOD = 2022  # so that a full six-year Senate term is covered
COLUMNS = 30
MIN_MEMBERS = 400
REFRESH = timedelta(days=7)
OFFICES = {"H": "house", "S": "senate"}  # presidential campaigns are left out


def is_due(file: Path, today: date) -> bool:
    return not file.exists() or today - date.fromisoformat(json.loads(file.read_text(encoding="utf-8"))["updated"]) >= REFRESH


def parse(line: str) -> dict:
    field = line.split("|")
    if len(field) != COLUMNS:
        raise SourceError(f"an FEC line has {len(field)} columns instead of {COLUMNS}")

    def dollars(*numbers):
        return round(sum(float(field[n] or 0) for n in numbers))

    return {"id": field[0], "raised": dollars(5), "spent": dollars(7), "cash": dollars(10),
            "individuals": dollars(17), "committees": dollars(25), "party": dollars(26), "own": dollars(11, 12),
            "shared": dollars(6), "debts": dollars(16),
            "through": datetime.strptime(field[27], "%m/%d/%Y").date().isoformat() if field[27] else None}


def choose(rows: list[dict]) -> list[dict]:
    """One person's campaigns in a period, without the same money listed twice.

    Two lines with the same cash left are one campaign, even if their totals
    differ a little. The larger is kept, or the Senate one if they are equal.
    """
    found = {}
    for row in sorted(rows, key=lambda r: (r["raised"], r["id"][0] == "S")):
        if row["id"][0] in OFFICES and (row["raised"] or row["spent"] or row["cash"]):
            found[row["cash"] or (row["raised"], row["spent"])] = {**row, "office": OFFICES[row["id"][0]]}
    return list(found.values())


def download(session, ids: dict[str, list[str]], today: date, timeout: int, least: int = MIN_MEMBERS) -> dict:
    """Return the contents of data/campaigns.json. ids: each member's FEC candidate IDs."""
    newest = today.year + today.year % 2
    members: dict[str, list[dict]] = {}
    for period in range(newest, FIRST_PERIOD - 1, -2):
        response = session.get(URL.format(period, period % 100), timeout=timeout)
        if response.status_code == 404 and period == newest:  # a new period, without reports yet
            continue
        response.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(response.content)) as files:
            lines = files.read(files.namelist()[0]).decode("latin-1").splitlines()
        rows = {line.split("|", 1)[0]: line for line in lines if line}
        for member, own in ids.items():
            for row in choose([parse(rows[i]) for i in own if i in rows]):
                members.setdefault(member, []).append({"period": period, **row})
    if len(members) < least:
        raise SourceError(f"the FEC files list only {len(members)} members")
    log.info("Campaigns: %d members", len(members))
    return {"updated": today.isoformat(), "members": dict(sorted(members.items()))}


def save(file: Path, content: dict) -> None:
    lines = ",\n".join(f"{json.dumps(member)}: {json.dumps(rows, separators=(',', ':'))}"
                       for member, rows in content["members"].items())
    file.write_text(f'{{"updated": "{content["updated"]}", "members": {{\n{lines}\n}}}}\n', encoding="utf-8", newline="\n")
