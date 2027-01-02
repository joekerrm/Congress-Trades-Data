"""Date ranges and the list of uncommon stocks."""
from datetime import date

from pipeline import activity, config
from pipeline.company_names import CompanyNames
from pipeline.stock_lists import StockLists
from tests.test_notes import filing, record, trade


def test_trades_by_day_leave_out_replaced_and_impossible_ones():
    records = [record(filing(
        "f", trade("1", day="2026-01-05", kind="purchase"), trade("2", day="2026-01-06"),
        trade("3", day="2026-01-06", status="amended"), trade("4", day="2026-01-07", status="deleted"),
        trade("5", day="2028-01-01"), trade("6", day="2026-01-08", assetType="OP", amountMax=None)))]
    found = activity.by_company(records, CompanyNames(records, config.COMPANY_NAMES_FILE))
    assert found["companies"] == {"AAPL": [
        [20260105, 0, 1, 1001, 15000], [20260106, 0, -1, 1001, 15000], [20260108, 0, 0, 1001, None]]}


def test_recent_trades_are_ordered_by_trade_date():
    records = [record(filing("f", trade("old", day="2025-06-01"), trade("a", day="2026-01-02"), trade("b", day="2026-01-09")))]
    recent = activity.recent(records, date(2026, 1, 20))
    assert [t["id"] for t in recent["trades"]] == ["b", "a"]
    assert recent["trades"][0]["filingId"] in recent["filings"]
    assert recent["trades"][0]["memberId"] in recent["members"]


def test_uncommon_stocks():
    lists = StockLists(config.STOCK_LISTS_FILE)
    cases = {("AAPL", "Apple Inc.", "ST"): False, ("SPY", "SPDR S&P 500", "ST"): False,
             ("FXAIX", "Fidelity 500", "ST"): False, ("NSRGY", "Nestle S.A.", "ST"): False,
             ("TSM", "Taiwan Semiconductor", "Stock"): False, ("ZZZQ", "Small Maker Inc.", "ST"): True,
             ("ZZZQ", "Small Maker Inc.", "Corporate Bond"): False}
    assert {case: lists.uncommon({case[0]}, case[1], {case[2]}) for case in cases} == cases
