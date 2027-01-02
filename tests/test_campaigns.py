"""Campaign totals from the FEC."""
import io
import json
import zipfile
from datetime import date

import pytest

from pipeline.sources import fec
from pipeline.sources.common import SourceError


def line(key, raised="1000.60", cash="600"):
    field = [""] * fec.COLUMNS
    for n, value in {0: key, 5: raised, 7: "400", 10: cash, 11: "5", 12: "10", 17: "700", 25: "200", 27: "09/30/2026"}.items():
        field[n] = value
    return "|".join(field)


class Session:
    def __init__(self, *lines):
        self.lines = lines

    def get(self, url, timeout):
        self.status_code = 404 if "weball28" in url else 200
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as file:
            file.writestr("weball.txt", "\n".join(self.lines if "weball26" in url else []))
        self.content = data.getvalue()
        return self

    def raise_for_status(self):
        assert self.status_code == 200


def test_a_line_is_read():
    row = fec.parse(line("H1"))
    assert (row["raised"], row["spent"], row["cash"], row["individuals"], row["committees"], row["own"], row["through"]) == (
        1001, 400, 600, 700, 200, 15, "2026-09-30")
    with pytest.raises(SourceError):
        fec.parse("H1|only|four|columns")


def test_the_same_money_is_not_listed_twice():
    rows = [fec.parse(line("H1")), fec.parse(line("S1")), fec.parse(line("P1", "9")), fec.parse(line("H2", "50", "7"))]
    assert [(r["id"], r["office"]) for r in fec.choose(rows)] == [("H2", "house"), ("S1", "senate")]
    larger = [fec.parse(line("H1", "90")), fec.parse(line("S1", "80"))]  # the same cash left
    assert [r["id"] for r in fec.choose(larger)] == ["H1"]


def test_saved_file_reads_back(tmp_path):
    content = fec.download(Session(line("H1"), line("H9")), {"A1": ["H1"], "B1": []}, date(2027, 1, 1), 1, least=1)
    assert list(content["members"]) == ["A1"] and content["members"]["A1"][0]["period"] == 2026
    fec.save(tmp_path / "c.json", content)
    assert json.loads((tmp_path / "c.json").read_text("utf-8")) == content
    with pytest.raises(SourceError):
        fec.download(Session(line("H1")), {"A1": ["H1"]}, date(2027, 1, 1), 1)
