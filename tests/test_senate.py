"""Offline tests for the Senate source, amendments and company pages."""
import json
from datetime import date

import pytest

from pipeline import build_site, companies, company_names, config
from pipeline.amendments import find_superseded
from pipeline.members import MemberDirectory, unmatched_profile
from pipeline.sources import senate
from pipeline.sources.common import ParseError, SourceError
from pipeline.store import Store
from pipeline import sync
from tests.test_pipeline import validate

ID = "3018731b-fdd3-4f8a-9646-62d4a653b979"


def result(title, kind="ptr", first="Rick", last="Scott", filed="12/30/2026", doc=ID):
    link = f'<a href="/search/view/{kind}/{doc}/" target="_blank">{title}</a>'
    return [first, last, f"{last}, {first} (Senator)", link, filed]


def report(*rows, stated=None):
    head = "".join(f"<th>{h}</th>" for h in senate.HEADER)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
    count = len(rows) if stated is None else stated
    return (f"<h3>Transactions ({count} transactions total)</h3><table><thead><tr>{head}</tr></thead>"
            f"<tbody>{body}</tbody></table>")


STOCK = ["2", "12/04/2026", "Spouse", "<a>BRK.B</a>", "Berkshire Hathaway", "Stock",
         "Sale (Partial)", "$15,001 - $50,000", "--"]
BOND = ["1", "12/05/2026", "Child", "--",
        'PA ST GO<div class="text-muted"><em>Rate/Coupon:</em> 5%<br><em>Matures:</em> 10/01/2030</div>',
        "Municipal Security", "Purchase", "Over $50,000,000", "Inherited"]


def senator(bioguide, first, last):
    return {"id": {"bioguide": bioguide}, "name": {"first": first, "last": last},
            "terms": [{"type": "sen", "state": "SC", "party": "Independent",
                       "start": "2025-01-03", "end": "2031-01-03"}]}


PEOPLE = [senator("S000001", "Tim", "Scott"), senator("S000002", "Rick", "Scott"),
          senator("G000359", "Lindsey", "Graham"), senator("M000355", "Mitch", "McConnell")]


def test_parse_row():
    ptr = senate.parse_row(result("Periodic Transaction Report for 12/30/2026"))
    assert (ptr.filing_type, ptr.is_scanned, ptr.parse_status) == ("ptr", False, "pending")
    assert ptr.source_url == f"https://efdsearch.senate.gov/search/view/ptr/{ID}/"
    paper = senate.parse_row(result("Periodic Transaction Report for 12/30/2026", "paper"))
    assert paper.to_json()["needsManualReview"] is True
    annual = senate.parse_row(result("Annual Report for CY 2025 (Amendment 1)", "annual"))
    assert (annual.filing_type, annual.report_year) == ("amendment", 2025)
    assert senate.parse_row(result("Candidate Report", "annual")) is None
    with pytest.raises(SourceError):
        senate.parse_row(result("Something New", "annual"))


def test_parse_ptr():
    stock, bond = senate.parse_ptr(report(STOCK, BOND), ID)
    assert (stock["id"], stock["ticker"], stock["type"]) == (f"senate-{ID}-2", "BRK.B", "partial_sale")
    assert (stock["owner"], stock["comments"]) == ("spouse", None)
    assert (bond["assetName"], bond["ticker"], bond["owner"]) == ("PA ST GO", None, "dependent_child")
    assert bond["description"] == "Rate/Coupon: 5% Matures: 10/01/2030"
    assert (bond["amountMin"], bond["amountMax"], bond["comments"]) == (50000000, None, "Inherited")


@pytest.mark.parametrize("html", [
    report(STOCK, stated=2),
    report(),
    "<html>Please accept the agreement</html>",
    report([*STOCK[:6], "Gift", *STOCK[7:]]),
    report(STOCK, STOCK),
])
def test_parse_ptr_refuses_surprises(html):
    with pytest.raises(ParseError):
        senate.parse_ptr(html, ID)


@pytest.mark.parametrize("first,last,expected", [
    ("Rick", "Scott", "S000002"),
    ("Darline", "Graham", None),  # a shared last name is not enough
    ("A. Mitchell", "McConnell, Jr.", "M000355"),
])
def test_senate_matching_needs_first_name(first, last, expected):
    filed_as = {"prefix": "", "first": first, "last": last, "stateDistrict": None}
    match = MemberDirectory(PEOPLE).match("senate", filed_as, date(2026, 7, 14), "annual")
    assert (match and match["id"]) == expected
    assert unmatched_profile(filed_as, "senate")["state"] is None


def filing(key, title, *assets):
    trades = [{"transactionDate": "2026-01-02", "assetName": a, "type": "sale", "owner": "self"}
              for a in assets]
    return {"id": key, "source": "senate", "title": "Periodic Transaction Report for " + title,
            "transactions": trades}


def test_amendments_replace_the_right_report():
    assert find_superseded([
        filing("original", "01/15/2026", "A", "B", "C"),
        filing("same-day-other", "01/15/2026", "X", "Y"),
        filing("first", "01/15/2026 (Amendment 1)", "A", "B", "D"),
        filing("second", "01/15/2026 (Amendment 2)", "A", "B", "E"),
        filing("unrelated", "02/15/2026 (Amendment 1)", "A", "B", "C"),
    ]) == {"original": "first", "first": "second"}


def test_company_names_and_keys():
    assert company_names.short_name("Alphabet Inc. - Class C Capital Stock") == "Alphabet Inc."
    assert company_names.short_name("Berkshire Hathaway Inc. New Common Stock") == "Berkshire Hathaway Inc."
    assert company_names.short_name("Common Stock") == "Common Stock"
    assert company_names.raw_key({"ticker": "COF$I", "assetName": "x"}) == "COF.I"
    key = company_names.raw_key({"ticker": None, "assetName": "3M Note, 5%"})
    assert (key, companies.shard_name(key)) == ("n-3m-note-5", "0")


def test_site_counts_an_amended_report_once(tmp_path):
    data = tmp_path / "data"
    store = Store(data)
    titles = ("Periodic Transaction Report for 12/30/2026",
              "Periodic Transaction Report for 12/30/2026 (Amendment 1)")
    ids = (ID, ID.replace("3018731b", "4018731b"))
    filings = [senate.parse_row(result(t, doc=d)) for t, d in zip(titles, ids)]
    sync.apply(filings, store, MemberDirectory(PEOPLE))
    record = store.member_records()[0]
    for f in record["filings"]:
        f["transactions"] = senate.parse_ptr(report(STOCK, BOND), f["docId"])
        f["parseStatus"] = "parsed"
    store.save_filings(record["member"], record["filings"])
    store.finish()
    validate(data / "members" / "S000002.json", "memberFile")
    validate(data / "latest.json", "latestFile")

    assert build_site.build(data, tmp_path / "out")["companies"] == 2
    shard = json.loads((tmp_path / "out/data/companies/b.json").read_text("utf-8"))
    trade, = shard["companies"]["BRK.B"]["transactions"]
    assert trade["filingId"] == f"senate-{ids[1]}"
    assert (tmp_path / "out" / "index.html").exists()
    assert config.DATA_DIR.exists()
