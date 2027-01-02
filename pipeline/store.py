"""Read and write the JSON files under data/.

Output is deterministic (sorted, no run timestamps), so a run that finds
nothing new changes no files and makes no commit.
"""
import json
import os
import re
from pathlib import Path

from . import config
from .amendments import find_superseded


def _filing_order(filing: dict):
    return filing["filingDate"], filing["id"]


def _dump(payload: dict) -> str:
    """Indented JSON, but one line per transaction: small files, readable diffs."""
    blocks = {}
    filings = []
    for number, filing in enumerate(payload.get("filings", [])):
        if filing["transactions"]:
            marker = f"__transactions_{number}__"
            rows = (json.dumps(t, ensure_ascii=False, separators=(",", ":"))
                    for t in filing["transactions"])
            blocks[marker] = "[\n" + ",\n".join(rows) + "\n]"
            filing = {**filing, "transactions": marker}
        filings.append(filing)
    if blocks:
        payload = {**payload, "filings": filings}
    text = json.dumps(payload, ensure_ascii=False, indent=1)
    parts = re.split(r'"(__transactions_\d+__)"', text)
    return "".join(blocks.get(part, part) for part in parts) + "\n"


def _latest_entry(filing: dict, member: dict) -> dict:
    trades = filing["transactions"]
    return {
        **filing,
        "transactionCount": None if trades is None else len(trades),
        "transactions": trades and trades[: config.LATEST_TRANSACTIONS],
        "member": member,
    }


class Store:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.members_dir = data_dir / "members"
        self.state_file = data_dir / "state.json"
        self.state = self._read(self.state_file) or {
            "schemaVersion": config.SCHEMA_VERSION,
            "processed": {},
        }

    @staticmethod
    def _read(path: Path):
        # A corrupt file raises on purpose: starting over silently loses history.
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    @staticmethod
    def _write(path: Path, payload: dict) -> None:
        """Write via a temp file so an interrupted run can't leave half a file."""
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(_dump(payload), encoding="utf-8", newline="\n")
        os.replace(temp, path)

    def is_processed(self, source: str, doc_id: str) -> bool:
        return doc_id in self.state["processed"].get(source, {})

    def mark_processed(self, filing: dict) -> None:
        """Store the parse status, so a later parser can find "pending" filings."""
        by_source = self.state["processed"].setdefault(filing["source"], {})
        by_source[filing["docId"]] = filing["parseStatus"]

    def save_filings(self, profile: dict, filings: list[dict]) -> None:
        """Merge filings into a member's file. Safe to repeat: keyed by filing ID."""
        path = self.members_dir / f"{profile['id']}.json"
        merged = {f["id"]: f for f in (self._read(path) or {"filings": []})["filings"]}
        merged.update((f["id"], f) for f in filings)
        self._write(path, {
            "schemaVersion": config.SCHEMA_VERSION,
            "member": profile,
            "filings": sorted(merged.values(), key=_filing_order, reverse=True),
        })

    def unmatched(self) -> list[tuple[Path, dict]]:
        return [(p, self._read(p)) for p in sorted(self.members_dir.glob("unmatched-*.json"))]

    def member_records(self) -> list[dict]:
        # Sort by name text: Path sorting ignores case on Windows but not on Linux.
        paths = sorted(self.members_dir.glob("*.json"), key=lambda p: p.name)
        return [self._read(p) for p in paths if p.name != "index.json"]

    def refresh_profiles(self, directory) -> list[str]:
        """Update names, seats and parties. Return the IDs of matched members."""
        ids = []
        for record in self.member_records():
            member_id = record["member"]["id"]
            if directory.knows(member_id):
                ids.append(member_id)
                if record["member"] != (profile := directory.profile(member_id)):
                    self.save_filings(profile, [])
        return ids

    def save_roster(self, roster: dict) -> None:
        self._write(self.data_dir / "roster.json", {"schemaVersion": config.SCHEMA_VERSION, **roster})

    def save_committees(self, committees: dict) -> None:
        self._write(self.data_dir / "committees.json",
                    {"schemaVersion": config.SCHEMA_VERSION, **committees})

    def save_contracts(self, contracts: dict) -> None:
        self._write(self.data_dir / "contracts.json",
                    {"schemaVersion": config.SCHEMA_VERSION, **contracts})

    def _mark_superseded(self, record: dict) -> None:
        replaced = find_superseded(record["filings"])
        changed = [{**f, "supersededBy": replaced.get(f["id"])} for f in record["filings"]
                   if f.get("supersededBy") != replaced.get(f["id"])]
        if changed:
            self.save_filings(record["member"], changed)
            for filing in record["filings"]:
                filing["supersededBy"] = replaced.get(filing["id"])

    def finish(self) -> None:
        """Rebuild latest.json and the member index, then save state last.

        If a run dies earlier, state still lists the work as undone and the
        next run repeats it harmlessly.
        """
        index, everything = [], []
        for record in self.member_records():
            self._mark_superseded(record)
            member, filings = record["member"], record["filings"]
            index.append({
                **member,
                "filingCount": len(filings),
                "latestFilingDate": filings[0]["filingDate"],
            })
            everything += [(filing, member) for filing in filings]
        everything.sort(key=lambda pair: _filing_order(pair[0]), reverse=True)
        latest = [_latest_entry(*pair) for pair in everything[: config.LATEST_LIMIT]]
        version = {"schemaVersion": config.SCHEMA_VERSION}
        self._write(self.members_dir / "index.json", {**version, "members": index})
        self._write(
            self.data_dir / "latest.json",
            {**version, "filings": latest},
        )
        self.state["processed"] = {
            source: dict(sorted(docs.items()))
            for source, docs in sorted(self.state["processed"].items())
        }
        self._write(self.state_file, self.state)
