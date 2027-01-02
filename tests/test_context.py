"""Groups of trades, committee industries and federal contracts."""
import json
from datetime import date

import pytest

from pipeline import config, groups, industries
from pipeline.sources import usaspending
from pipeline.sources.common import SourceError
from pipeline.stock_lists import StockLists


def row(day, member, sign=1):
    return [day, member, sign, 1001, 15000]


def test_a_group_needs_three_members_on_one_side_within_two_weeks():
    assert groups.find([row(20260101, 0), row(20260105, 1), row(20260115, 2)]) == []  # 15 days
    assert groups.find([row(20260101, 0), row(20260105, 1), row(20260106, 1)]) == []  # two people
    assert groups.find([row(20260101, 0), row(20260105, 1), row(20260106, 2, -1)]) == []
    assert groups.find([row(20260101, 0, 0), row(20260105, 1, 0), row(20260106, 2, 0)]) == []  # options
    assert groups.find([row(20260101, 0), row(20260105, 1), row(20260105, 1), row(20260114, 2)]) == [
        {"side": "bought", "from": "2026-01-01", "to": "2026-01-14", "members": [[0, 1], [1, 2], [2, 1]]}]


def test_the_largest_group_comes_first_and_trades_are_used_once():
    rows = [row(20260101, 0), row(20260102, 1), row(20260112, 2), row(20260115, 3), row(20260115, 4)]
    found = groups.find(rows)  # Jan 1 to 14 has three members, Jan 2 to 15 has four
    assert [(g["from"], [m for m, _ in g["members"]]) for g in found] == [("2026-01-02", [1, 2, 3, 4])]


def test_overlap_counts_only_the_committees_industries():
    lists = industries.Industries(config.INDUSTRIES_FILE)
    trades = industries.trades_by_member({"members": ["A", "B", "C"], "companies": {
        "LMT": [row(20260101, 0), row(20260102, 1)], "AAPL": [row(20260101, 0)], "RTX": [row(20260101, 2)]}})
    found = industries.overlap(lists, "HSAS", ["A", "B"], trades, {"LMT": "Lockheed"})
    assert (found["trades"], found["people"]) == (2, {"A": 1, "B": 1})
    assert found["companies"] == [{"id": "LMT", "name": "Lockheed", "trades": 2, "members": 2}]
    assert industries.overlap(lists, "HSAP", ["A"], trades, {}) is None


def test_committee_rows_cover_all_trades_and_mark_its_industries():
    activity = {"members": ["X", "A", "B"], "companies": {
        "AAPL": [row(20260103, 1)], "LMT": [row(20260101, 0), row(20260102, 2, -1)]}}
    assert industries.committee_rows(activity, ["B", "A", "NEW"], ["LMT"]) == [
        [20260103, 1, 1, 1001, 15000, -1], [20260102, 0, -1, 1001, 15000, 0]]


def test_only_trades_in_the_members_own_committees_industries_are_tagged():
    lists = industries.Industries(config.INDUSTRIES_FILE)
    record = {"filings": [{"transactions": [{"ticker": "LMT"}, {"ticker": "AAPL"}]}, {"transactions": None}]}

    def tags(seats):
        found = industries.tag_trades(record, seats, lists, lambda t: t["ticker"])
        return [t.get("handledBy") for t in found["filings"][0]["transactions"]]
    armed = {"id": "HSAS", "name": "House Committee on Armed Services"}
    assert tags([armed, {"id": "HSAG", "name": "Agriculture"}]) == [[armed], None]
    assert tags([]) == [None, None]


def test_lists_are_consistent():
    data = json.loads(config.INDUSTRIES_FILE.read_text("utf-8"))
    assert {i for handled in data["committees"].values() for i in handled} <= set(data["industries"])
    assert set(data["companies"]) == set(data["industries"])
    tickers = [t for some in data["companies"].values() for t in some]
    assert len(tickers) == len(set(tickers))
    contracts = json.loads(config.CONTRACT_RECIPIENTS_FILE.read_text("utf-8"))
    assert not set(contracts["leftOut"]) & set(contracts["recipients"].values())


class Session:
    def __init__(self, *pages):
        self.pages = list(pages)

    def post(self, url, json, timeout):
        self.page = self.pages[json["page"] - 1]
        return self

    def raise_for_status(self):
        pass

    def json(self):
        return {"results": self.page}


def recipient(key, amount):
    return {"id": key, "name": "ACME  INC", "amount": amount}


def test_contracts_use_only_checked_recipients():
    session = Session([recipient("a", 9e8), recipient("x", 8e8)], [recipient("b", 5e7), recipient("c", 1e6)])
    saved = usaspending.download(session, {"a": "ACM", "b": "ACM", "c": "ZZZ"}, date(2027, 1, 1), 1)
    assert usaspending.by_company(saved) == {"ACM": {"amount": 950_000_000, "updated": "2027-01-01", "recipients": [
        {"id": "a", "name": "ACME INC", "amount": 900_000_000}, {"id": "b", "name": "ACME INC", "amount": 50_000_000}]}}


def test_contracts_fail_if_most_recipients_vanish():
    with pytest.raises(SourceError):
        usaspending.download(Session([recipient("x", 1e6)]), {"a": "A", "b": "B", "c": "C"}, date(2027, 1, 1), 1)


def test_contracts_are_read_weekly(tmp_path):
    file = tmp_path / "contracts.json"
    assert usaspending.is_due(file, date(2027, 1, 1))
    file.write_text('{"updated": "2027-01-01"}')
    assert not usaspending.is_due(file, date(2027, 1, 7)) and usaspending.is_due(file, date(2027, 1, 8))


def test_funds_are_told_apart():
    lists = StockLists(config.STOCK_LISTS_FILE)
    assert lists.is_fund("SPY", "SPDR S&P 500") and lists.is_fund("FXAIX", "Fidelity 500") and not lists.is_fund("AAPL", "Apple Inc.")
