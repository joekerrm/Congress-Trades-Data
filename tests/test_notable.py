"""Notable trades: how they are scored, and what the app is told."""
import json

from pipeline import config, notable
from pipeline.committee_history import CommitteeHistory


def episode(**changes):
    return {"amount": 500_000, "usual": 500_000, "share": None, "handledBy": [], "award": None, "filed": "2026-03-01", "group": 0,
            "uncommon": False, "late": 0, "spread": 1, "routine": False, **changes}


def test_weights_add_up_and_no_single_fact_decides():
    assert sum(notable.WEIGHTS.values()) == 100 and max(notable.WEIGHTS.values()) < notable.CUT


def test_the_same_trade_matters_more_to_a_member_with_less():
    assert notable.score(episode(share=0.5)) > notable.score(episode()) > notable.score(episode(share=0.0005))


def test_routine_trades_and_portfolio_changes_score_lower():
    full = notable.score(episode(share=0.2))
    assert notable.score(episode(share=0.2, routine=True)) == full / 2 == notable.score(episode(share=0.2, spread=13))


def test_a_contract_signed_after_the_filing_is_not_counted():
    award = {"amount": 5e9, "date": "2026-02-01"}
    assert notable.score(episode(award=award), 1) > notable.score(episode(award={**award, "date": "2026-03-02"}), 1) == notable.score(episode())


def test_the_filers_own_words():
    trade = {"description": "Contribution of 28,200 shares to Donor-Advised Fund.", "comments": None, "account": "Fidelity"}
    assert notable.given(trade) and notable.said(trade) == [trade["description"]]
    inherited = {"description": None, "comments": None, "account": "Sale of Spouse Inherited Assets"}
    assert not notable.given(inherited) and notable.ROUTINE.search(notable.said(inherited)[0])


def test_assets_come_from_the_last_report_public_by_then():
    years = [{"year": y, "filed": f"{y + 1}-05-15", "assets": {"estimate": y}} for y in (2023, 2024, 2025)] + [{"year": 2026, "filed": "2027-05-15", "assets": None}]
    year = lambda day, filed: notable.assets_before(years, day, filed)["year"]
    assert year("2026-06-01", "2026-06-20") == 2025 and year("2026-03-01", "2026-03-20") == 2024 and year("2020-01-01", "2020-02-01") == 2023


def test_committee_seats_follow_the_dates(tmp_path):
    history = CommitteeHistory(tmp_path / "h.json")
    assert history.update({("A", "HSAS"), ("B", "HSAS")}, "2025-02-01") and not history.update({("A", "HSAS"), ("B", "HSAS")}, "2025-03-01")
    history.update({("A", "HSBA")}, "2026-01-10")
    history.save()
    again = CommitteeHistory(tmp_path / "h.json")
    assert again.on("A", "2026-01-09") == ["HSAS"] and again.on("A", "2026-01-10") == ["HSBA"] and again.on("B", "2026-02-01") == [] == again.on("A", "2025-01-01")


def shown(**changes):
    return {"id": "A-X-sell-2026-01-05", "member": {"name": "Ann Example"}, "name": "Example, Inc.", "sign": -1, "low": 100_001, "high": 250_000,
            "owners": ["spouse"], "share": 0.12, "assets": {"unknown": 1, "later": False}, "handledBy": ["House Committee on Examples"],
            "filed": "2026-02-01", "next": [], **changes}


def test_alerts_for_a_trade_and_for_what_followed():
    later = {"kind": "trade", "date": "2026-03-02", "sign": 1, "option": False, "low": 15_001, "high": 50_000, "filed": "2026-04-01", "filing": "house-1"}
    follow, first = notable.alerts([shown(next=[later, {**later, "filed": "2026-02-01"}, {"kind": "contract"}])])
    assert first["title"] == "Notable trade: Ann Example sold Example, Inc" and first["id"] == first["trade"] == follow["trade"]
    assert first["text"] == ("$100,000 to $250,000 (spouse), up to about 12% of reported assets. "
                             "Sat on the House Committee on Examples, which handles this industry.")
    assert follow["title"] == "Follow-up: Ann Example bought back Example, Inc" and follow["text"].startswith("$15,000 to $50,000, traded from 2026-03-02")
    assert follow["id"] != first["id"]


def test_every_approved_trade_has_a_description_and_sources():
    review = json.loads(config.NOTABLE_FILE.read_text("utf-8"))
    assert review["trades"]
    for note in review["trades"].values():
        assert note["about"]
        for tie in note.get("ties", []) + note.get("related", []):
            assert tie["text"] and tie["source"] and tie["url"].startswith("https://")
