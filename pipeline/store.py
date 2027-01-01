"""Read and write the JSON files under data/.

Output is deterministic (sorted, no run timestamps), so a run that finds
nothing new changes no files and makes no commit.
"""
import json
import os
from pathlib import Path

from . import config


def _filing_order(filing: dict):
    return filing["filingDate"], filing["id"]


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
        text = json.dumps(payload, ensure_ascii=False, indent=1) + "\n"
        temp.write_text(text, encoding="utf-8", newline="\n")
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

    def finish(self) -> None:
        """Rebuild latest.json and the member index, then save state last.

        If a run dies earlier, state still lists the work as undone and the
        next run repeats it harmlessly.
        """
        index, everything = [], []
        # Sort by name text: Path sorting ignores case on Windows but not on Linux.
        for path in sorted(self.members_dir.glob("*.json"), key=lambda p: p.name):
            if path.name == "index.json":
                continue
            record = self._read(path)
            member, filings = record["member"], record["filings"]
            index.append({
                **member,
                "filingCount": len(filings),
                "latestFilingDate": filings[0]["filingDate"],
            })
            everything += [{**filing, "member": member} for filing in filings]
        everything.sort(key=_filing_order, reverse=True)
        version = {"schemaVersion": config.SCHEMA_VERSION}
        self._write(self.members_dir / "index.json", {**version, "members": index})
        self._write(
            self.data_dir / "latest.json",
            {**version, "filings": everything[: config.LATEST_LIMIT]},
        )
        self.state["processed"] = {
            source: dict(sorted(docs.items()))
            for source, docs in sorted(self.state["processed"].items())
        }
        self._write(self.state_file, self.state)
