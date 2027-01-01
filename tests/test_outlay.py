"""Offline tests for yearly totals."""
from pipeline import outlay
from tests.test_notes import filing, trade


def buy(key, **more):
    return trade(key, **{"kind": "purchase", **more})


def test_purchases_and_sales_by_calendar_year():
    newest, oldest = outlay.by_year([filing(
        "f", buy("1"), buy("2", amountMin=15001, amountMax=50000), trade("3", kind="partial_sale"),
        buy("4", day="2025-12-31"), buy("5", day="2024-12-31"))])
    assert newest == {
        "year": 2026,
        "bought": {"trades": 2, "min": 16002, "max": 65000, "estimate": 40501},
        "sold": {"trades": 1, "min": 1001, "max": 15000, "estimate": 8000}}
    assert (oldest["year"], oldest["bought"]["trades"], oldest["sold"]["trades"]) == (2025, 1, 0)


def test_what_is_left_out():
    assert outlay.by_year([
        filing("old", buy("1"), supersededBy="new"),
        filing("f", buy("2", assetType="OP"), buy("3", assetType="OT", ticker=None), trade("4", kind="exchange"),
               buy("5", day="2028-01-01")),
    ]) == []
    assert outlay.by_year([filing("f", buy("1", assetType="OT"))])[0]["bought"]["trades"] == 1


def test_corrections_replace_the_first_entry():
    fixed = buy("2", status="amended", amountMin=15001, amountMax=50000)
    year, = outlay.by_year([filing("a", buy("1")), filing("b", fixed)])
    assert (year["bought"]["trades"], year["bought"]["min"]) == (1, 15001)
    assert outlay.by_year([filing("a", buy("1")), filing("b", buy("2", status="deleted"))]) == []


def test_open_ended_range_has_no_highest_value():
    year, = outlay.by_year([filing("f", buy("1", amountMin=50000001, amountMax=None), buy("2"))])
    assert year["bought"] == {"trades": 2, "min": 50001002, "max": None, "estimate": 50008002}
