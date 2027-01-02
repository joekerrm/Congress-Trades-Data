"""Offline tests for company names and for notes on trade reports."""
import json
from collections import Counter
from datetime import date

import pytest

from pipeline import build_site, companies, config, notes
from pipeline.company_names import CompanyNames, normalize
from pipeline.stock_lists import StockLists


@pytest.mark.parametrize("name,expected", [
    ("THE PROCTER & GAMBLE COMPANY", "PROCTER AND GAMBLE"),
    ("Meta Platforms, Inc. and Various Subsidiaries", "META PLATFORMS"),
    ("META PLATFORMS INC (FKA FACEBOOK)", "META PLATFORMS"),
    ("Amazon.com Services L.L.C.", "AMAZON COM SERVICES"),
    ("U.S. APPLE ASSOCIATION", "US APPLE ASSOCIATION"),
    ("The Company", "COMPANY"),
])
def test_normalize(name, expected):
    assert normalize(name) == expected


def trade(key, name="Apple Inc. - Common Stock", ticker="AAPL", kind="sale", day="2026-01-05", **more):
    return {"id": key, "owner": "self", "assetName": name, "ticker": ticker, "assetType": "ST", "type": kind,
            "transactionDate": day, "notificationDate": day, "amountMin": 1001, "amountMax": 15000,
            "status": "new", "account": None, "description": None, "comments": None, **more}


def filing(key, *trades, filed="2026-01-20", **more):
    return {"id": key, "source": "house", "filingDate": filed, "sourceUrl": "https://x", "transactions": list(trades), **more}


def record(*filings):
    return {"member": {"id": "A000001"}, "filings": list(filings)}


def test_names_lead_to_the_right_company():
    records = [record(filing(
        "f", trade("1", "Alphabet Inc. - Class C Capital Stock", "GOOG"), trade("2", "Alphabet Inc. - Class A", "GOOGL"),
        *(trade(f"a{i}") for i in range(20)), trade("3", "Comcast Corporation", "AAPL"),
        trade("4", "Meta Platforms, Inc.", "META"), trade("5", "Apple Inc", None), trade("6", "Apple 5% Note", None)))]
    names = CompanyNames(records, config.COMPANY_NAMES_FILE)
    expected = {"Google": "GOOGL", "google llc": "GOOGL", "Facebook, Inc.": "META", "U.S. Apple Inc.": "AAPL",
                "Apple USA, Inc.": "AAPL", "U.S. Apple Association": None, "Comcast Corp": None,
                "Starbucks": None}  # not traded here
    assert {name: names.find(name) for name in expected} == expected

    index, shards = companies.build(records, names, StockLists(config.STOCK_LISTS_FILE))
    assert {c["id"]: c["trades"] for c in index} == {"GOOGL": 2, "AAPL": 22, "META": 1, "n-apple-5-note": 1}
    assert shards["g"]["companies"]["GOOGL"]["otherTickers"] == ["GOOG"]
    assert shards["g"]["moved"] == {"GOOG": "GOOGL"}
    assert shards["a"]["moved"] == {"n-apple-inc": "AAPL"}


def test_alert_list_for_the_app(tmp_path):
    def report(key, filed, *trades, kind="ptr"):
        return filing(key, *trades, filed=filed, filingType=kind)

    records = [{"member": {"id": "A000001", "name": "Ann Able"}, "filings": [
        report("new", "2026-06-30", trade("1", "Alphabet", "GOOG"), trade("2", "Alphabet", "GOOG"), trade("3", "Alphabet", "GOOGL")),
        {**report("scan", "2026-06-01"), "transactions": None},
        report("old", "2026-05-01", trade("4")), report("yearly", "2026-06-30", kind="annual")]}]
    build_site._build_alerts(tmp_path, records, CompanyNames(records, config.COMPANY_NAMES_FILE))
    listed = json.loads((tmp_path / "data" / "alerts.json").read_text("utf-8"))["filings"]
    assert listed == [
        {"id": "new", "filed": "2026-06-30", "member": "A000001", "name": "Ann Able", "trades": 3, "companies": ["GOOGL"]},
        {"id": "scan", "filed": "2026-06-01", "member": "A000001", "name": "Ann Able", "trades": None, "companies": []}]


def test_company_database_has_no_contradictions():
    database = json.loads(config.COMPANY_NAMES_FILE.read_text("utf-8"))
    tickers = Counter(t for main, entry in database.items() for t in (main, *entry["tickers"]))
    owners = Counter(n for entry in database.values() for n in {normalize(name) for name in entry["names"]})
    assert [t for t, n in tickers.items() if n > 1] == []
    assert [n for n, count in owners.items() if count > 1 or not n] == []


@pytest.mark.parametrize("traded,due", [
    ("2026-01-05", "2026-02-19"),
    ("2026-01-01", "2026-02-17"),  # Sunday, then Presidents' Day
    ("2026-05-20", "2026-07-06"),  # July 4 on a Saturday is observed on Friday the 3rd
    ("2026-04-10", "2026-05-26"),  # Memorial Day
])
def test_deadline_skips_weekends_and_holidays(traded, due):
    assert notes.deadline(date.fromisoformat(traded)) == date.fromisoformat(due)


def found(*filings):
    return notes.for_member(list(filings), lambda t: t["ticker"])


def test_late_reports():
    assert found(filing("f", trade("1", kind="purchase"), filed="2026-02-19")) == {}
    assert found(filing("f", trade("1", kind="purchase"), filed="2026-02-20")) == {"1": {"late": 46}}
    # An impossible year is a typing mistake, not a late report.
    assert found(filing("f", trade("1", kind="purchase", day="1926-01-05"))) == {}


def test_amended_report_keeps_its_first_filing_date():
    first = filing("a", trade("1", kind="purchase"), supersededBy="b")
    fixed = filing("b", trade("2", kind="purchase"), trade("3", "New Co", "NEW", "purchase"), filed="2026-06-01",
                   title="Periodic Transaction Report for 01/20/2026 (Amendment 1)")
    assert found(first, fixed) == {"3": {"late": 147}}
    assert found(fixed) == {}  # the first report is unknown, so nothing is claimed


def test_sales_and_purchases_that_do_not_fit():
    buy, sell = trade("1", kind="purchase"), trade("2", day="2026-01-06")
    again = trade("3", day="2026-01-08")
    assert found(filing("f", buy, sell, again)) == {"3": {"soldBefore": "2026-01-06"}}
    assert found(filing("f", buy, sell, trade("4", kind="purchase", day="2026-01-07"), again)) == {}
    assert found(filing("f", sell)) == {"2": {"noPurchase": True}}
    option = trade("3", day="2026-01-08", assetType="OP")
    assert found(filing("f", buy, sell, option)) == {"3": {"noPurchase": True}}
    assert "3" not in found(filing("f", buy, trade("2", kind="partial_sale", day="2026-01-06"), again))


def test_repeats_and_odd_dates_are_counted_on_the_filing():
    one = filing("a", trade("1", kind="purchase"))
    two = filing("b", trade("2", kind="purchase"), trade("3", "B", "B", "purchase", notificationDate="1935-01-01"))
    result = notes.annotate(record(one, two), lambda t: t["ticker"])["filings"]
    assert result[0]["transactions"][0]["notes"] == {"repeat": "b"}
    assert result[1]["notes"] == {"badNotification": 1, "repeat": 1}
    assert "notes" not in one
    same_report = filing("a", trade("1", kind="purchase"), trade("2", kind="purchase"))
    assert found(same_report) == {}  # two equal trades in one report are normal
