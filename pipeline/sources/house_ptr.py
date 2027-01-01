"""Extract transactions from an electronic House PTR (PDF with a text layer).

These PDFs share one template, so text is assigned to columns by position,
using the x-coordinates of the table's own header. Checked against all 915
electronic PTRs in the 2025 and 2026 indexes:
  * Trade rows are 9pt; the detail lines under them are 8.5pt.
  * Detail labels are in small caps whose small letters extract as NUL, so
    "Filing Status:" reads "F\\0\\0\\0\\0\\0 S\\0\\0\\0\\0\\0:".
  * The header repeats on each page, and a row can continue across pages.
  * A ticked "Cap. Gains > $200?" box contains a three-point check mark. If a
    row is split across pages, its box is drawn on both pages.

Anything unexpected raises ParseError. The filing is then sent to manual
review: a missing trade is better than a wrong one.
"""
import io
import re
from datetime import datetime

import pdfplumber

HEADER = ["ID", "Owner", "Asset", "Transaction", "Date", "Notification", "Amount", "Cap."]
TABLE_END = "* For the complete list of asset type"
DETAIL_MAX_SIZE = 8.75  # between 8.5pt details and 9pt rows

OWNERS = {"": "self", "SP": "spouse", "JT": "joint", "DC": "dependent_child"}
TYPES = {"P": "purchase", "S": "sale", "S (partial)": "partial_sale", "E": "exchange"}
STATUSES = {"New": "new", "Amended": "amended", "Deleted": "deleted"}
LABELS = {
    "FS": "status",
    "SO": "account",
    "D": "description",
    "L": "location",
    "C": "comments",
}
LABEL = re.compile(r"^([A-Z])\0+(?: ([A-Z])\0+)?:\s*")
MONEY = r"\$([\d,]+(?:\.\d\d)?)"


class ParseError(ValueError):
    """The PDF does not look the way this parser expects."""


def parse_amount(text: str) -> tuple[float, float | None]:
    """Return (min, max). Equal for an exact amount; max is None if open-ended."""
    def number(raw: str):
        value = float(raw.replace(",", ""))
        return int(value) if value.is_integer() else value

    if match := re.fullmatch(rf"{MONEY} - {MONEY}", text):
        low, high = number(match[1]), number(match[2])
        if low >= high:
            raise ParseError(f"amount range is reversed: {text!r}")
        return low, high
    if match := re.fullmatch(rf"(?:Spouse/DC )?Over {MONEY}", text):
        return number(match[1]), None
    if match := re.fullmatch(MONEY, text):
        return number(match[1]), number(match[1])
    raise ParseError(f"unknown amount: {text!r}")


def parse_asset(text: str) -> tuple[str, str | None, str | None]:
    """Split "Alphabet Inc. (GOOG) [ST]" into name, ticker and type code."""
    asset_type = ticker = None
    if match := re.search(r"\s*\[([A-Z0-9]{2})\]$", text):
        asset_type, text = match[1], text[: match.start()]
    if match := re.search(r"\s*\(([A-Z][A-Z0-9]{0,5}(?:[.\-/$][A-Z0-9]{1,3})?)\)$", text):
        ticker, text = match[1], text[: match.start()]
    if not text:
        raise ParseError("empty asset name")
    return text, ticker, asset_type


def parse_date(text: str) -> str:
    try:
        return datetime.strptime(text, "%m/%d/%Y").date().isoformat()
    except ValueError as exc:
        raise ParseError(f"bad date: {text!r}") from exc


def _lines(page) -> list[list[dict]]:
    """Words grouped into lines, top to bottom, each left to right."""
    lines: list[list[dict]] = []
    words = page.extract_words(extra_attrs=["size"], keep_blank_chars=False)
    for word in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if lines and abs(word["top"] - lines[-1][0]["top"]) < 3:
            lines[-1].append(word)
        else:
            lines.append([word])
    return [sorted(line, key=lambda w: w["x0"]) for line in lines]


def _text(words: list[dict]) -> str:
    return " ".join(word["text"] for word in words)


def _raw_rows(pdf) -> list[dict]:
    """Collect each trade's text by column, before interpreting it."""
    rows: list[dict] = []
    ended = False
    for page in pdf.pages:
        starts = None  # column x-positions, once this page's header is seen
        anchors = []  # (y, row) for trades that start on this page
        carried = None  # (y, row) for a trade continued from the previous page
        for line in _lines(page):
            text = _text(line)
            if text.startswith(TABLE_END):
                ended = True
                break
            if [w["text"] for w in line if w["text"] in HEADER] == HEADER:
                starts = [next(w["x0"] for w in line if w["text"] == h) - 3 for h in HEADER]
                continue
            if starts is None or text in ("Type Date Gains >", "$200?"):
                continue

            if line[0]["size"] < DETAIL_MAX_SIZE:
                if not rows:
                    raise ParseError(f"detail line before any trade: {text!r}")
                details = rows[-1]["details"]
                if match := LABEL.match(text):
                    key = LABELS.get(match[1] + (match[2] or ""))
                    if key is None or key in details:
                        raise ParseError(f"unexpected detail label: {text!r}")
                    details[key] = text[match.end():]
                elif details:
                    last = next(reversed(details))
                    details[last] = f"{details[last]} {text}".strip()
                else:
                    raise ParseError(f"detail line without a label: {text!r}")
                continue

            cells = {h: [] for h in HEADER}
            for word in line:
                column = max((i for i, x in enumerate(starts) if word["x0"] >= x), default=0)
                cells[HEADER[column]].append(word)
            if cells["Date"]:  # only a trade's first line has a date
                rows.append({"cells": {h: _text(w) for h, w in cells.items()},
                             "details": {}, "gains": False})
                anchors.append((line[0]["top"], rows[-1]))
            elif not rows or rows[-1]["details"]:
                raise ParseError(f"row text without a trade: {text!r}")
            else:
                if not anchors and carried is None:
                    carried = (line[0]["top"], rows[-1])
                current = rows[-1]["cells"]
                for column, words in cells.items():
                    current[column] = f"{current[column]} {_text(words)}".strip()

        if starts is not None:
            for curve in page.curves:
                if len(curve["pts"]) != 3 or curve["x0"] < starts[-1]:
                    continue
                near = [row for y, row in anchors if abs(curve["top"] - y) < 8]
                if not near and carried and abs(curve["top"] - carried[0]) < 12:
                    near = [carried[1]]
                if len(near) != 1:
                    raise ParseError("check mark does not line up with one trade")
                near[0]["gains"] = True
        if ended:
            break
    if not ended:
        raise ParseError("end of the transaction table not found")
    return rows


def _transaction(row: dict, transaction_id: str) -> dict:
    cells, details = row["cells"], row["details"]
    if cells["Owner"] not in OWNERS:
        raise ParseError(f"unknown owner: {cells['Owner']!r}")
    if cells["Transaction"] not in TYPES:
        raise ParseError(f"unknown transaction type: {cells['Transaction']!r}")
    if details.get("status") not in STATUSES:
        raise ParseError(f"unknown filing status: {details.get('status')!r}")
    if cells["Cap."]:
        raise ParseError(f"unexpected text in the gains column: {cells['Cap.']!r}")
    name, ticker, asset_type = parse_asset(cells["Asset"])
    low, high = parse_amount(cells["Amount"])
    return {
        "id": transaction_id,
        "sourceId": cells["ID"] or None,
        "owner": OWNERS[cells["Owner"]],
        "assetName": name,
        "ticker": ticker,
        "assetType": asset_type,
        "type": TYPES[cells["Transaction"]],
        "transactionDate": parse_date(cells["Date"]),
        "notificationDate": parse_date(cells["Notification"]),
        "amountMin": low,
        "amountMax": high,
        "capitalGainsOver200": row["gains"],
        "status": STATUSES[details["status"]],
        **{key: details.get(key) or None
           for key in ("account", "location", "description", "comments")},
    }


def parse_ptr(pdf_bytes: bytes, doc_id: str) -> list[dict]:
    """Return every transaction in the PDF, or raise ParseError."""
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        first_page = (pdf.pages[0].extract_text() or "") if pdf.pages else ""
        if f"Filing ID #{doc_id}" not in first_page:
            raise ParseError("PDF does not carry the expected filing ID")
        rows = _raw_rows(pdf)
    if not rows:
        raise ParseError("no transactions found")
    return [_transaction(row, f"house-{doc_id}-{n}") for n, row in enumerate(rows, 1)]
