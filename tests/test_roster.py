"""Offline tests for who is in office."""
import json
from datetime import date

import pytest

from pipeline import build_site, roster
from pipeline.members import MemberDirectory
from pipeline.sources.common import SourceError
from pipeline.store import Store
from tests.test_lobbying import trade
from tests.test_pipeline import person

TODAY = date(2027, 1, 10)
OLD, NEW = "2027-01-03", "2033-01-03"


def member(key, chamber="senate", state="OH", district=None, end=NEW):
    return {"id": key, "bioguideId": key, "name": key, "party": None, "chamber": chamber,
            "state": state, "district": district, "termEnd": end}


def status(*members, former=None):
    found = roster.statuses({"members": list(members), "former": former or {}}, TODAY)
    return {key: value["status"] for key, value in found.items()}


def test_third_senator_with_an_ended_term_has_left():
    assert status(member("A"), member("B"), member("C", end=OLD)) == {
        "A": "current", "B": "current", "C": "former"}


def test_a_conflict_that_cannot_be_settled_is_not_guessed():
    assert set(status(member("A"), member("B"), member("C")).values()) == {"unconfirmed"}


def test_ended_term_without_a_successor_is_unconfirmed():
    assert status(member("A", "house", "TX", 1, end=OLD), member("B", "house", "TX", 2)) == {
        "A": "unconfirmed", "B": "current"}


def test_district_seats_and_former_members():
    found = status(member("A", "house", "TX", 1), member("B", "house", "TX", 1, end=OLD),
                   member("S", state="TX"), former={"Z": "2026-12-20"})
    assert found == {"A": "current", "B": "former", "S": "current", "Z": "former"}


def test_short_list_is_refused():
    with pytest.raises(SourceError):
        roster.snapshot(MemberDirectory([], current_ids={"A"}), [])


def test_site_labels_people_and_includes_those_without_filings(tmp_path, monkeypatch):
    monkeypatch.setattr(roster, "MIN_MEMBERS", 1)
    people = [person("A000001", "Ann", "Able", "GA", 1, end="2029-01-03"),
              person("B000002", "Bob", "Baker", "GA", 2, end="2029-01-03"),
              person("C000003", "Cy", "Cole", "GA", 3, end="2026-12-20")]
    directory = MemberDirectory(people, current_ids={"A000001", "B000002"}, updated="2027-01-05")
    store = Store(tmp_path / "data")
    for key in ("A000001", "C000003"):
        store.save_filings({**directory.profile(key), "district": 9}, [{
            "id": f"house-{key}", "source": "house", "filingDate": "2026-01-10",
            "sourceUrl": "https://disclosures-clerk.house.gov/x.pdf", "transactions": [trade(1)]}])
    ids = store.refresh_profiles(directory)
    store.finish()
    store.save_roster(roster.snapshot(directory, ids))
    assert ids == ["A000001", "C000003"]
    assert store.member_records()[0]["member"]["district"] == 1  # refreshed
    assert len(store.member_records()[0]["filings"]) == 1

    build_site.build(tmp_path / "data", tmp_path / "out", TODAY)
    folder = tmp_path / "out" / "data" / "members"
    index = json.loads((folder / "index.json").read_text("utf-8"))
    assert index["updated"] == "2027-01-05"
    assert {m["id"]: (m["status"], m["leftOn"], m["filingCount"]) for m in index["members"]} == {
        "A000001": ("current", None, 1), "B000002": ("current", None, 0), "C000003": ("former", "2026-12-20", 1)}
    assert json.loads((folder / "B000002.json").read_text("utf-8"))["filings"] == []
