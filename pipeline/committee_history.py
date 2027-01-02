"""Who sat on which committee when, so that a trade is compared with the seats of that day.

data/committee_history.json holds [member, committee, from, to] rows; "to" is null for a
current seat. Dates are when the congress-legislators project recorded a change, which can
be days or weeks after it happened. The rows before 2027 come from that project's history.
"""
import json
import os
from pathlib import Path


class CommitteeHistory:
    def __init__(self, file: Path):
        self.file = file
        self.rows = json.loads(file.read_text(encoding="utf-8"))["seats"] if file.exists() else []

    def on(self, member: str, day: str) -> list[str]:
        return sorted(c for m, c, start, end in self.rows if m == member and start <= day and (end is None or day < end))

    def update(self, seats: set[tuple[str, str]], day: str) -> bool:
        """Record the seats held from this day on. Returns whether anything changed."""
        held = {(m, c) for m, c, _, end in self.rows if end is None}
        for row in self.rows:
            if row[3] is None and (row[0], row[1]) not in seats:
                row[3] = day
        self.rows += [[m, c, day, None] for m, c in seats - held]
        return held != seats

    def save(self) -> None:
        lines = ",\n".join(json.dumps(row, separators=(",", ":")) for row in sorted(self.rows, key=lambda r: (r[0], r[1], r[2])))
        temp = self.file.with_suffix(".tmp")
        temp.write_text(f'{{"schemaVersion":1,"seats":[\n{lines}\n]}}\n', encoding="utf-8", newline="\n")
        os.replace(temp, self.file)
