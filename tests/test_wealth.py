"""Offline tests for assets and debts in annual reports."""
from datetime import date

import pytest

from pipeline import wealth, wealth_sync
from pipeline.models import RawFiling
from pipeline.sources import annual
from pipeline.sources.common import ParseError


@pytest.mark.parametrize("text,expected", [
    ("None", (0, 0)), ("None (or less than $1,001)", (0, 1000)), ("$1,001 - $15,000", (1001, 15000)),
    ("Over $50,000,000", (50000000, None)), ("Spouse/DC Over $1,000,000", (1000000, None)),
    ("Over $1,000,000 and held independently by spouse or dependent child", (1000000, None)),
    ("Over $1,000,000 (asset held independently by spouse or dependent child)", (1000000, None)),
    ("Undetermined", None), ("$1,234.50", (1234.5, 1234.5)),
])
def test_values(text, expected):
    assert annual.value(text) == expected


def test_totals():
    assert annual.total([(1001, 15000), (0, 0), None]) == {
        "items": 3, "unknown": 1, "min": 1001, "max": 15000, "estimate": 8000}
    assert annual.total([(1000000, None), (1001, 15000)]) == {
        "items": 2, "unknown": 0, "min": 1001001, "max": None, "estimate": 1008000}


def senate_page(rows, debts='<p>Did you have a liability? <strong>No</strong></p>'):
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
    heads = "".join(f"<th>{h}</th>" for h in ("", "Asset", "Asset Type", "Owner", "Value", "Income Type", "Income"))
    return (f"<section><h3>Part 3. Assets</h3><table><thead><tr>{heads}</tr></thead><tbody>{body}</tbody></table></section>"
            f"<section><h3>Part 7. Liabilities</h3>{debts}</section>")


def test_senate_account_with_holdings_is_counted_once():
    account, holding = ("1", "IRA", "", "Self", "--", "", ""), ("1.1", "Fund", "", "Self", "$1,001 - $15,000", "", "")
    assert annual.parse_senate(senate_page([account, holding]), "x") == {"assets": [(1001, 15000)], "debts": []}
    assert annual.parse_senate(senate_page([account]), "x")["assets"] == [None]
    with pytest.raises(ParseError):
        annual.parse_senate(senate_page([holding], debts="<p>Something new</p>"), "x")


def report(key, filed, amendment=False, worth=5, source="house", year=2024):
    totals = worth and {"items": 1, "unknown": 0, "min": worth, "max": worth, "estimate": worth}
    return {"id": f"{source}-{key}", "member": "A", "year": year, "filed": filed, "amendment": amendment,
            "url": "u", "assets": totals or None, "debts": totals or None}


def chosen(*reports):
    return [(y["year"], y["assets"] and y["assets"]["min"], y["newerUnread"]) for y in wealth.by_member(reports).get("A", [])]


def test_newest_readable_report_counts():
    first = report("1", "2025-05-15")
    assert chosen(first, report("2", "2025-08-01", True, 7)) == [(2024, 7, False)]
    assert chosen(first, report("2", "2025-08-01", True, None)) == [(2024, 5, True)]
    assert chosen(report("1", "2025-05-15", worth=None)) == [(2024, None, False)]


def test_reports_from_a_candidacy_are_left_out():
    as_candidate = report("1", "2024-05-15", True, 9)
    assert chosen(as_candidate) == []
    assert chosen(as_candidate, report("2", "2025-05-15", worth=None)) == [(2024, None, False)]
    assert chosen(report("1", "2025-05-15", True, 9, source="senate")) == [(2024, 9, False)]


class Directory:
    def match(self, source, filed_as, filed, kind):
        return {"id": "A"} if filed_as["last"] == "Able" else None


def filing(key, last="Able", kind="annual", year=2024, scanned=False, source="house"):
    return RawFiling(source, key, kind, year, date(2025, 5, 15), scanned, f"https://{key}", "", "Ann", last, "GA01")


def test_sync_reads_each_report_once_and_retries_failed_downloads(tmp_path):
    asked = []

    def read(filings):
        asked.append([f.doc_id for f in filings])
        totals = {"assets": annual.total([(1, 2)]), "debts": annual.total([])}
        return [(f.doc_id != "down", totals) for f in filings]

    everything = [filing("ok"), filing("down"), filing("paper", scanned=True, source="senate", year=2025),
                  filing("other", last="Stranger"), filing("old", year=2020), filing("ptr", kind="ptr")]
    counts = wealth_sync.sync(everything, Directory(), wealth.WealthStore(tmp_path), read)
    assert counts == {"annualReports": 2, "annualReportsUnread": 1}
    again = wealth.WealthStore(tmp_path)
    assert {r["id"]: r["year"] for r in again.reports.values()} == {"house-ok": 2024, "senate-paper": 2024}
    before = again.path.read_bytes()
    wealth_sync.sync(everything, Directory(), again, lambda filings: [(False, None)] * len(filings))
    assert asked == [["ok", "down"]] and again.path.read_bytes() == before
