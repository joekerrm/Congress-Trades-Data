"""Helpers shared by the sources."""
import re
from datetime import datetime
from email.utils import parsedate_to_datetime

MONEY = r"\$([\d,]+(?:\.\d\d)?)"


class SourceError(RuntimeError):
    """The source returned something we must not treat as 'no new filings'."""


def last_modified(response) -> str | None:
    """The date a downloaded file was last updated, if the server says."""
    value = response.headers.get("Last-Modified")
    return parsedate_to_datetime(value).date().isoformat() if value else None


class ParseError(ValueError):
    """A report does not look the way its parser expects."""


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


def parse_date(text: str) -> str:
    try:
        return datetime.strptime(text, "%m/%d/%Y").date().isoformat()
    except ValueError as exc:
        raise ParseError(f"bad date: {text!r}") from exc
