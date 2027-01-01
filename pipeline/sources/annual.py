"""Read assets and debts from electronic annual reports of either chamber.

Only values are kept, not what each item is. House PDFs: schedule A lists
assets and schedule D liabilities; text is assigned to columns by the position
of the table's own header. Senate pages: parts 3 and 7, where an account
holding other assets shows "--" and has no value of its own.

Anything unexpected raises ParseError, and the report is then shown as a link.
"""
import io
import re

import pdfplumber
from bs4 import BeautifulSoup

from .common import MONEY, ParseError, parse_amount
from .house_ptr import DETAIL_MAX_SIZE, _lines, _text

SECTION = re.compile(r"^S\0+ ([A-I]):")  # "Schedule A:" in small caps
ANY_HEADING_SIZE = 11
VALUE = re.compile(
    rf"None(?! disclosed)|Undetermined|Unascertainable|(?:Spouse/DC )?Over {MONEY}|{MONEY} - {MONEY}|{MONEY}(?! -)")
TYPE_CODE = re.compile(r"\[[A-Z0-9]{2}\]$")

# The column we want starts at the first word and ends before the second.
COLUMNS = {"A": ("Value", "Income"), "D": ("Amount", None)}


def value(text: str) -> tuple[float, float | None] | None:
    """Return (min, max), with max None if open-ended, or None if not known."""
    if text == "None":
        return 0, 0
    if text == "None (or less than $1,001)":
        return 0, 1000
    if text in ("Undetermined", "Unascertainable"):
        return None
    # "Over $1,000,000 and held independently by spouse or dependent child"
    return parse_amount(re.sub(r" (?:and|\(asset) held independently.*$", "", text))


def parse_house(pdf_bytes: bytes, doc_id: str) -> dict[str, list]:
    found = {"A": [], "D": []}  # (text, has text in an earlier column)
    codes, seen, section, bounds = 0, set(), None, None
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        first_page = (pdf.pages[0].extract_text() or "") if pdf.pages else ""
        if f"Filing ID #{doc_id}" not in first_page:
            raise ParseError("PDF does not carry the expected filing ID")
        for page in pdf.pages:
            last_code = -100
            for line in _lines(page):
                text, size = _text(line), line[0]["size"]
                if size > ANY_HEADING_SIZE:
                    match = SECTION.match(text)
                    section, bounds = match and match[1], None
                    seen.add(section)
                    continue
                if section not in COLUMNS or size < DETAIL_MAX_SIZE or text == "None disclosed.":
                    continue
                if size > 9.2:  # the header, repeated on each page
                    start, end = COLUMNS[section]
                    words = {w["text"]: w["x0"] - 3 for w in reversed(line)}
                    if start in words:
                        bounds = words[start], words[end] if end else float("inf")
                    continue
                if bounds is None:
                    raise ParseError(f"text before the table header: {text!r}")
                cell = _text([w for w in line if bounds[0] <= w["x0"] < bounds[1]])
                before = _text([w for w in line if w["x0"] < bounds[0]])
                if section == "A" and TYPE_CODE.search(re.sub(r" (?:SP|JT|DC)$", "", before)):
                    # A long name can repeat the code on its next line, 11pt below.
                    codes += not 0 < line[0]["top"] - last_code < 15
                    last_code = line[0]["top"]
                if cell:
                    found[section].append(cell)
    if not {"A", "D"} <= seen:
        raise ParseError("asset or liability schedule not found")
    values = {}
    for name, cells in found.items():
        text, position, values[name] = " ".join(cells).replace("$.", "$0."), 0, []
        while position < len(text):
            match = VALUE.match(text, position)
            if not match:
                raise ParseError(f"unknown value: {text[position:position + 40]!r}")
            values[name].append(value(match[0]))
            position = match.end() + 1
    if len(values["A"]) < codes:
        raise ParseError(f"{codes} assets but {len(values['A'])} values")
    return {"assets": values["A"], "debts": values["D"]}


def parse_senate(html: str, doc_id: str) -> dict[str, list]:
    parts = {}
    for section in BeautifulSoup(html, "html.parser").find_all("section"):
        heading = section.find("h3")
        if heading and (match := re.match(r"Part (3|7)\.", heading.get_text(" ", strip=True))):
            parts[match[1]] = section
    if set(parts) != {"3", "7"}:
        raise ParseError("asset or liability part not found")

    def read(section, column: str) -> list:
        table = section.find("table")
        if table is None:
            if not re.search(r"\? No\b", " ".join(section.get_text(" ").split())):
                raise ParseError("no table, and no statement that there is nothing to report")
            return []
        heads = [" ".join(th.get_text(" ").split()) for th in table.find_all("th")]
        if column not in heads:
            raise ParseError(f"unexpected table columns: {heads}")
        rows = [[" ".join(td.get_text(" ").split()) for td in row.find_all("td")]
                for row in table.find("tbody").find_all("tr")]
        numbers = [row[0] for row in rows]
        values = []
        for row in rows:
            text = row[heads.index(column)]
            if text == "--":
                if not any(n.startswith(row[0] + ".") for n in numbers):
                    values.append(None)  # no holdings either: the value is not stated
                continue
            values.append(value(text))
        return values

    return {"assets": read(parts["3"], "Value"), "debts": read(parts["7"], "Amount")}


def total(values: list) -> dict:
    """Add up values: lowest, highest (None if open-ended) and middle estimate."""
    known = [v for v in values if v is not None]
    highs = [high for _, high in known]
    return {
        "items": len(values),
        "unknown": len(values) - len(known),
        "min": round(sum(low for low, _ in known)),
        "max": None if None in highs else round(sum(highs)),
        "estimate": round(sum(low if high is None else (low + high) / 2 for low, high in known)),
    }
