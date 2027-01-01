"""Offline tests. Names and quirks mirror real index rows."""
import io
import json
import zipfile
from datetime import date
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from pipeline import sync
from pipeline.members import MemberDirectory
from pipeline.sources import house
from pipeline.store import Store

SCHEMA = json.loads(
    (Path(__file__).parent.parent / "schema" / "disclosures.schema.json").read_text("utf-8")
)


def row(last, first, code, district, doc_id, filed="3/10/2026", prefix="Hon.", year=2026):
    return (
        f"<Member><Prefix>{prefix}</Prefix><Last>{last}</Last><First>{first}</First><Suffix />"
        f"<FilingType>{code}</FilingType><StateDst>{district}</StateDst><Year>{year}</Year>"
        f"<FilingDate>{filed}</FilingDate><DocID>{doc_id}</DocID></Member>"
    )


def index(*rows):
    return f"<FinancialDisclosure>{''.join(rows)}</FinancialDisclosure>".encode("utf-8-sig")


def person(bioguide, first, last, state, district, start="2025-01-03", end="2027-01-03"):
    return {
        "id": {"bioguide": bioguide},
        "name": {"first": first, "last": last},
        "terms": [{"type": "rep", "state": state, "district": district,
                   "start": start, "end": end, "party": "Independent"}],
    }


PEOPLE = [
    person("A000372", "Rick", "Allen", "GA", 12),
    person("M001232", "April", "McClain Delaney", "MD", 6),
    person("G000551", "Raúl", "Grijalva", "AZ", 7, end="2025-03-13"),
    person("G000606", "Adelita", "Grijalva", "AZ", 7, start="2025-09-23"),
]


class FakeSession:
    def __init__(self, status=200, content=b""):
        self.status_code, self.content = status, content

    def get(self, url, timeout):
        return self

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def validate(path, definition):
    schema = {**SCHEMA, "$ref": f"#/$defs/{definition}"}
    Draft202012Validator(schema).validate(json.loads(path.read_text("utf-8")))


def test_parse_index_filters_dedupes_and_links():
    filings = house.parse_index(index(
        row("Allen", "Richard W.", "P", "GA12", "20034133"),
        row("Allen", "Richard W.", "P", "GA12", "20034133"),
        row("Allen", "Richard W.", "O", "GA12", "9116220"),
        row("Someone", "Else", "C", "GA12", "10078673"),
        row("Allen", "Richard W.", "P", "GA12", "20039999", filed=""),
    ))
    ptr, annual = filings
    assert ptr.source_url.endswith("/ptr-pdfs/2026/20034133.pdf")
    assert ptr.filing_date == date(2026, 3, 10)
    assert (ptr.is_scanned, ptr.parse_status) == (False, "pending")
    assert annual.source_url.endswith("/financial-pdfs/2026/9116220.pdf")
    assert annual.to_json()["needsManualReview"] is True


def test_empty_index_is_an_error():
    with pytest.raises(house.SourceError):
        house.parse_index(index())


def test_missing_index_is_tolerated_only_for_a_new_year():
    assert house.fetch_index(FakeSession(403), 2027, date(2027, 1, 1), 1) is None
    missing = FakeSession(404)
    assert house.fetch_index(missing, 2027, date(2027, 1, 1), 1) is None
    with pytest.raises(RuntimeError):
        house.fetch_index(missing, 2026, date(2027, 1, 1), 1)
    with pytest.raises(RuntimeError):
        house.fetch_index(missing, 2027, date(2027, 2, 1), 1)


def test_fetch_index_unzips_and_rejects_html():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("2026FD.xml", b"<x/>")
    today = date(2026, 6, 1)
    assert house.fetch_index(FakeSession(content=buffer.getvalue()), 2026, today, 1) == b"<x/>"
    with pytest.raises(house.SourceError):
        house.fetch_index(FakeSession(content=b"<html>"), 2026, today, 1)


@pytest.mark.parametrize("last,first,district,filed,kind,prefix,expected", [
    ("Allen", "Richard W.", "GA12", date(2026, 3, 1), "ptr", "Hon.", "A000372"),
    ("Delaney", "April McClain", "MD06", date(2026, 3, 1), "ptr", "Hon.", "M001232"),
    ("Grijalva", "Adelita", "AZ07", date(2026, 8, 1), "new_filer", "Hon.", "G000606"),
    ("Grijalva", "Raul M.", "AZ07", date(2025, 2, 1), "ptr", "Hon.", "G000551"),
    ("Allen", "Zoe", "GA12", date(2026, 3, 1), "amendment", "", None),
    ("Redmond", "Hampton", "SC02", date(2025, 9, 18), "annual", "Mr.", None),
])
def test_member_matching(last, first, district, filed, kind, prefix, expected):
    filed_as = {"prefix": prefix, "first": first, "last": last, "stateDistrict": district}
    match = MemberDirectory(PEOPLE).match("house", filed_as, filed, kind)
    assert (match and match["id"]) == expected


def test_sync_is_idempotent_and_rematches(tmp_path):
    filings = house.parse_index(index(
        row("Allen", "Richard W.", "P", "GA12", "20034133"),
        row("Newcomer", "Nia", "P", "TX01", "8221360", filed="3/11/2026"),
    ))
    store = Store(tmp_path)
    counts = sync.apply(sync.new_filings(filings, store), store, MemberDirectory(PEOPLE))
    store.finish()
    assert (counts["added"], counts["unmatched"], counts["needsManualReview"]) == (2, 1, 1)
    validate(tmp_path / "latest.json", "latestFile")
    validate(tmp_path / "members" / "A000372.json", "memberFile")
    validate(tmp_path / "members" / "unmatched-tx01-newcomer-nia.json", "memberFile")

    # Same order on every OS: uppercase bioguide IDs before "unmatched-...".
    members = json.loads((tmp_path / "members" / "index.json").read_text("utf-8"))["members"]
    assert [m["id"] for m in members] == ["A000372", "unmatched-tx01-newcomer-nia"]

    # Second run: nothing new, and no file changes.
    before = {p: p.read_bytes() for p in tmp_path.rglob("*.json")}
    store = Store(tmp_path)
    assert sync.new_filings(filings, store) == []
    sync.apply([], store, MemberDirectory(PEOPLE))
    store.finish()
    assert before == {p: p.read_bytes() for p in tmp_path.rglob("*.json")}

    # The roster catches up: the filing moves to the real member file.
    roster = PEOPLE + [person("N000999", "Nia", "Newcomer", "TX", 1)]
    counts = sync.apply([], Store(tmp_path), MemberDirectory(roster))
    assert counts["rematched"] == 1
    assert not list((tmp_path / "members").glob("unmatched-*"))
    assert (tmp_path / "members" / "N000999.json").exists()
