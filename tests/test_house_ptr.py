"""Offline tests using fake pages that copy the real template's geometry."""
import json
from types import SimpleNamespace

import pytest

from pipeline import extract as extraction
from pipeline import sync
from pipeline.members import MemberDirectory
from pipeline.sources import house, house_ptr
from pipeline.sources.common import ParseError, parse_amount
from pipeline.sources.house_ptr import parse_asset
from pipeline.store import Store
from tests.test_pipeline import PEOPLE, index, row, validate

X = dict(zip(house_ptr.HEADER, (25, 65, 104, 262, 327, 383, 447, 526)))
STATUS = "F\0\0\0\0\0 S\0\0\0\0\0: New"
ACCOUNT = "S\0\0\0\0\0\0\0\0\0 O\0: Joint IRA"


def words(y, size=9.0, **cells):
    out = []
    for column, text in cells.items():
        x = X[column]
        for word in text.split(" "):
            out.append({"text": word, "x0": x, "top": y, "size": size})
            x += 5
    return out


def header(y=78.0):
    return [{"text": h, "x0": x, "top": y, "size": 9.4} for h, x in X.items()]


def trade(y, asset, amount="$1,001 - $15,000", kind="P", owner="SP"):
    cells = {"Asset": asset, "Transaction": kind, "Date": "01/02/2026",
             "Notification": "01/05/2026", "Amount": amount}
    return words(y, **({"Owner": owner} if owner else {}), **cells)


def page(*lines, ticks=()):
    return SimpleNamespace(
        extract_words=lambda **_: [w for line in lines for w in line],
        curves=[{"pts": [0, 0, 0], "x0": 546, "top": y} for y in ticks],
    )


END = words(700, 8.2, ID=house_ptr.TABLE_END + " abbreviations")


def parse(*pages):
    rows = house_ptr._raw_rows(SimpleNamespace(pages=pages))
    return [house_ptr._transaction(r, str(n)) for n, r in enumerate(rows, 1)]


def test_wrapped_cells_details_and_check_marks():
    first, second = parse(page(
        header(),
        trade(120, "Alphabet Inc. - Class C", "$50,001 -", "S (partial)"),
        words(130, Asset="Stock (GOOG) [ST]", Amount="$100,000"),
        words(145, 8.5, ID=STATUS), words(155, 8.5, ID=ACCOUNT),
        words(165, 8.5, ID="(continued)"),
        trade(190, "US Treasury Note [GS]", owner=""),
        words(205, 8.5, ID=STATUS),
        END, ticks=[122],
    ))
    assert (first["assetName"], first["ticker"]) == ("Alphabet Inc. - Class C Stock", "GOOG")
    assert (first["amountMin"], first["amountMax"]) == (50001, 100000)
    assert (first["type"], first["owner"]) == ("partial_sale", "spouse")
    assert first["account"] == "Joint IRA (continued)"
    assert (first["capitalGainsOver200"], second["capitalGainsOver200"]) == (True, False)
    assert (second["owner"], second["ticker"], second["assetType"]) == ("self", None, "GS")


def test_row_split_across_pages_keeps_its_check_mark():
    first, second = parse(
        page(header(), trade(690, "Booking Holdings", "$15,001 -")),
        page(header(), words(116.7, Asset="(BKNG) [ST]", Amount="$50,000"),
             words(134, 8.5, ID=STATUS), trade(173, "Visa (V) [ST]"),
             words(190, 8.5, ID=STATUS), END, ticks=[109]),
    )
    assert (first["ticker"], first["amountMax"]) == ("BKNG", 50000)
    assert (first["capitalGainsOver200"], second["capitalGainsOver200"]) == (True, False)


@pytest.mark.parametrize("pages", [
    [page(header(), trade(120, "Visa (V) [ST]"), words(135, 8.5, ID=STATUS))],  # no table end
    [page(header(), trade(120, "Visa (V) [ST]"), END)],  # no filing status
    [page(header(), trade(120, "Visa (V) [ST]", kind="Q"), words(135, 8.5, ID=STATUS), END)],
    [page(header(), trade(120, "Visa (V) [ST]"), words(135, 8.5, ID=STATUS), END, ticks=[400])],
])
def test_unexpected_layout_is_refused(pages):
    with pytest.raises(ParseError):
        parse(*pages)


def test_parse_amount():
    assert parse_amount("$1,001 - $15,000") == (1001, 15000)
    assert parse_amount("$823.45") == (823.45, 823.45)
    assert parse_amount("Spouse/DC Over $1,000,000") == (1000000, None)
    for bad in ("", "$15,001 -", "$5 - $1", "None"):
        with pytest.raises(ParseError):
            parse_amount(bad)


def test_parse_asset():
    assert parse_asset("Berkshire Hathaway (BRK.B) [ST]") == ("Berkshire Hathaway", "BRK.B", "ST")
    assert parse_asset("Fund (formerly Other) [OT]") == ("Fund (formerly Other)", None, "OT")


def test_extract_pending_outcomes(tmp_path):
    store = Store(tmp_path)
    filings = house.parse_index(index(
        *(row("Allen", "Richard W.", "P", "GA12", f"2000000{n}") for n in (1, 2, 3))
    ))
    sync.apply(filings, store, MemberDirectory(PEOPLE))
    trades = parse(page(header(), trade(120, "Visa (V) [ST]"), words(135, 8.5, ID=STATUS), END))

    def fake_run(jobs):
        outcomes = {"20000001": ("parsed", trades * 30, None),
                    "20000002": ("manual_review", None, "odd layout"),
                    "20000003": ("download_failed", None, "timeout")}
        return [outcomes[job["docId"]] for job in jobs]

    counts = extraction.extract_pending(store, run=fake_run)
    store.finish()
    assert counts == {"parsed": 1, "parseFailed": 1, "downloadFailed": 1, "transactions": 30}
    assert store.state["processed"]["house"] == {
        "20000001": "parsed", "20000002": "manual_review", "20000003": "pending"}
    validate(tmp_path / "members" / "A000372.json", "memberFile")
    validate(tmp_path / "latest.json", "latestFile")
    latest = json.loads((tmp_path / "latest.json").read_text("utf-8"))["filings"]
    full = next(f for f in latest if f["docId"] == "20000001")
    assert (full["transactionCount"], len(full["transactions"])) == (30, 25)

    # Next run retries the download only; --retry-failed adds the unparsed one.
    asked = []
    extraction.extract_pending(store, run=lambda jobs: asked.extend(jobs) or fake_run(jobs))
    assert [j["docId"] for j in asked] == ["20000003"]
    asked.clear()
    extraction.extract_pending(store, True, lambda jobs: asked.extend(jobs) or fake_run(jobs))
    assert {j["docId"] for j in asked} == {"20000002", "20000003"}
