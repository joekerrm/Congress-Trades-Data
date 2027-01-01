"""Offline tests for lobbying reports and committees."""
import json
from collections import Counter
from datetime import date

import pytest

from pipeline import build_site, committees, lobbying
from pipeline.sources import lda
from pipeline.store import Store


def api_filing(key, kind="Q1", posted="2026-04-06T10:00:00-04:00", client="APPLE INC.", income="50000.00"):
    return {"filing_uuid": key, "filing_type": kind, "filing_year": 2026, "dt_posted": posted,
            "registrant": {"name": "Some  Firm LLC"}, "client": {"name": client},
            "income": income, "expenses": None,
            "lobbying_activities": [{"general_issue_code_display": "Taxation"},
                                    {"general_issue_code_display": "Taxation"}]}


class Pages:
    """A fake session that serves pages in order and records the requests."""

    def __init__(self, *pages):
        self.pages, self.asked = list(pages), []

    def get(self, url, params=None, headers=None, timeout=None):
        self.asked.append(params)
        results, more = self.pages.pop(0)
        self.body = {"results": results, "next": lda.API_URL + "?page=2" if more else None}
        return self

    def raise_for_status(self):
        pass

    def json(self):
        return self.body


def test_report_types():
    kept = {k: lda.compact(api_filing("x", k)) for k in
            ("Q1", "2T", "3A", "3AY", "4@", "RR", "RA", "Q1Y", "1TY", "MM")}
    assert {k: v and v["quarter"] for k, v in kept.items()} == {
        "Q1": 1, "2T": 2, "3A": 3, "3AY": 3, "4@": 4,
        "RR": None, "RA": None, "Q1Y": None, "1TY": None, "MM": None}
    assert kept["Q1"]["issues"] == ["Taxation"]
    assert (kept["Q1"]["registrant"], kept["Q1"]["income"]) == ("Some Firm LLC", 50000)


def test_sync_resumes_without_duplicates(tmp_path):
    store = lda.LobbyingStore(tmp_path)
    late = "2026-05-01T09:00:00-04:00"
    session = Pages(([api_filing("a")], True), ([api_filing("b", posted=late)], False))
    result = lda.sync(session, store, 5, 1, sleep=lambda _: None)
    assert result == {"lobbyingAdded": 2, "lobbyingUpToDate": True}
    assert sorted(p.name for p in store.folder.iterdir()) == ["2026-04.jsonl", "2026-05.jsonl", "cursor.json"]

    again = lda.LobbyingStore(tmp_path)
    session = Pages(([api_filing("b", posted=late), api_filing("c", posted=late)], False))
    assert lda.sync(session, again, 5, 1, sleep=lambda _: None)["lobbyingAdded"] == 1
    assert session.asked[0]["filing_dt_posted_after"] == late
    assert [f["id"] for f in again.read_all()] == ["a", "b", "c"]


def test_sync_stops_on_time_and_keeps_progress(tmp_path):
    store = lda.LobbyingStore(tmp_path)
    ticks = iter([0, 1, 2, 3, 400])
    result = lda.sync(Pages(([api_filing("a")], True)), store, 1, 1,
                      clock=lambda: next(ticks), sleep=lambda _: None)
    assert result == {"lobbyingAdded": 1, "lobbyingUpToDate": False}
    assert lda.LobbyingStore(tmp_path).cursor == "2026-04-06T10:00:00-04:00"


@pytest.mark.parametrize("name,expected", [
    ("THE PROCTER & GAMBLE COMPANY", "PROCTER AND GAMBLE"),
    ("Meta Platforms, Inc. and Various Subsidiaries", "META PLATFORMS"),
    ("META PLATFORMS INC (FKA FACEBOOK)", "META PLATFORMS"),
    ("Amazon.com Services L.L.C.", "AMAZON COM SERVICES"),
    ("U.S. APPLE ASSOCIATION", "US APPLE ASSOCIATION"),
    ("The Company", "COMPANY"),
])
def test_normalize(name, expected):
    assert lobbying.normalize(name) == expected


def test_company_names_are_conservative():
    names = lobbying.company_names({
        "GOOG": Counter({"Alphabet Inc.": 9}), "GOOGL": Counter({"Alphabet, Inc.": 9}),
        "AAPL": Counter({"Apple Inc.": 50, "Comcast Corporation": 1}),
        "X1": Counter({"Liberty": 3, "Alpha": 4}), "X2": Counter({"Liberty": 3, "Beta": 4}),
    }, {"GOOG": ["Google LLC"], "ZZZ": ["Not traded"]})
    assert names["ALPHABET"] == {"GOOG", "GOOGL"}
    assert names["GOOGLE"] == {"GOOG"}
    assert "COMCAST" not in names and "LIBERTY" not in names and "NOT TRADED" not in names


def report(key, posted="2026-04-01", registrant="Firm", income=None, expenses=None, quarter=1):
    return {"id": key, "type": "Q1", "year": 2026, "quarter": quarter, "posted": posted,
            "registrant": registrant, "client": "APPLE INC.", "income": income,
            "expenses": expenses, "issues": ["Taxation"]}


def test_amendments_replace_and_totals_do_not_double_count():
    filings = lobbying.latest_versions([
        report("firm", income=30000), report("firm-fixed", "2026-05-01", income=40000),
        report("own", registrant="Apple", expenses=900000),
        report("q2", quarter=2, income=20000), report("q2b", quarter=2, registrant="Other"),
    ])
    assert {f["id"] for f in filings} == {"firm-fixed", "own", "q2", "q2b"}
    second, first = lobbying.summarize(filings)["quarters"]
    assert (first["amount"], first["ownReport"]) == (900000, True)
    assert (second["amount"], second["ownReport"]) == (20000, False)
    assert lobbying.summarize([report("small")])["quarters"][0]["amount"] is None


COMMITTEE = {"id": "HSAG", "name": "House Committee on Agriculture", "chamber": "house", "url": None,
             "jurisdiction": None,
             "members": [{"id": "A000001", "name": "Ann A", "title": "Chair"},
                         {"id": "B000002", "name": "Bob B", "title": None}],
             "subcommittees": [{"name": "Forestry", "members": [{"id": "A000001", "name": "Ann A", "title": None}]}]}


def trade(number, company="Apple Inc. - Common Stock", ticker="AAPL"):
    return {"id": f"house-1-{number}", "owner": "self", "assetName": company, "ticker": ticker,
            "assetType": "ST", "type": "sale", "transactionDate": "2026-01-02", "amountMin": 1001,
            "amountMax": 15000, "status": "new", "description": None, "comments": None}


def test_site_shows_committees_and_hides_unfinished_lobbying(tmp_path):
    data, out = tmp_path / "data", tmp_path / "out"
    store = Store(data)
    for key in ("A000001", "B000002"):
        store.save_filings({"id": key, "name": key}, [{
            "id": f"house-{key}", "source": "house", "filingDate": "2026-01-10",
            "sourceUrl": "https://disclosures-clerk.house.gov/x.pdf", "transactions": [trade(1)]}])
    store.save_committees({"committees": [COMMITTEE]})
    store.finish()
    lobby = lda.LobbyingStore(data)
    lobby.append([report("own", "2026-04-01T09:00:00-04:00", expenses=5000)], "2026-04-02T09:00:00-04:00")

    def read(name):
        return json.loads((out / "data" / name).read_text("utf-8"))

    assert build_site.build(data, out, date(2026, 12, 1))["companiesWithLobbying"] == 0
    assert read("companies/a.json")["companies"]["AAPL"]["lobbying"] is False
    assert build_site.build(data, out, date(2026, 4, 10))["companiesWithLobbying"] == 1
    assert read("lobbying/a.json")["accessed"] == lda.LobbyingStore(data).retrieved
    assert read("lobbying/a.json")["companies"]["AAPL"]["quarters"][0]["amount"] == 5000
    assert read("members/A000001.json")["committees"][0]["subcommittees"] == [{"name": "Forestry", "title": None}]
    committee = read("committees/HSAG.json")
    assert [m["trades"] for m in committee["members"]] == [1, 1]
    assert committee["companies"] == [{"id": "AAPL", "name": "Apple Inc.", "members": 2}]
    assert committees.by_member([COMMITTEE])["B000002"][0]["subcommittees"] == []
