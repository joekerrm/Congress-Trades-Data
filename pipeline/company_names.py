"""Decide which company a name or ticker means.

config/company_names.json is the hand-checked database: for each main ticker,
its other tickers (share classes, old tickers) and other names (brands, old
names, subsidiaries). Names must match in full once legal endings such as
"Inc." are removed, so "Apple" never matches "U.S. Apple Association".
"""
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

LEGAL_ENDINGS = {
    "INC", "INCORPORATED", "CORP", "CORPORATION", "CO", "COMPANY", "COMPANIES", "LLC", "LP", "LLP",
    "LTD", "LIMITED", "PLC", "NA", "SA", "NV", "AG", "SE", "AND", "THE",
}
AND_OTHERS = re.compile(
    r"[\s,]+(?:AND|&)\s+(?:(?:ITS|ALL|VARIOUS|OTHER|US|U\.S\.)\s+)*(?:SUBSIDIAR|AFFILIATE).*$")
US_BRANCH = re.compile(r"^US (?=.)|(?<=.) (?:US|USA|NORTH AMERICA)$")
SHARE_CLASS = re.compile(
    r"[\s,\-–]*(?:\bnew\b[\s,\-–]*)?(?:\b(?:class|series) [a-z]\b[\s,\-–]*)?"
    r"(?:\b(?:common|ordinary|capital) (?:stock|shares?)\b|\bcommon\b).*$", re.IGNORECASE)


def short_name(name: str) -> str:
    """"Alphabet Inc. - Class C Capital Stock" -> "Alphabet Inc."."""
    return SHARE_CLASS.sub("", name).strip() or name


def normalize(name: str) -> str:
    name = re.sub(r"\(.*?\)", " ", name.upper())
    name = AND_OTHERS.sub("", name).replace("&", " AND ").replace("'", "").replace("’", "")
    # "L.L.C." -> "LLC", but "AMAZON.COM" -> "AMAZON COM"
    name = re.sub(r"\b((?:[A-Z]\.){2,})", lambda m: m[1].replace(".", ""), name + " ")
    words = re.findall(r"[A-Z0-9]+", name)
    if words and words[0] == "THE":
        words = words[1:]
    while len(words) > 1 and words[-1] in LEGAL_ENDINGS:
        words.pop()
    return " ".join(words)


def ticker_key(ticker: str) -> str:
    return re.sub(r"[^A-Z0-9]+", ".", ticker)  # one way to write BRK.B


def raw_key(trade: dict) -> str:
    """The ticker if there is one, else an ID made from the asset's name."""
    if trade["ticker"]:
        return ticker_key(trade["ticker"])
    return "n-" + (re.sub(r"[^a-z0-9]+", "-", trade["assetName"].lower()).strip("-")[:80] or "unnamed")


class CompanyNames:
    def __init__(self, records: list[dict], file: Path):
        """Learn company names from the trades, then add the database."""
        self.database = json.loads(file.read_text(encoding="utf-8"))
        self._main = {other: main for main, entry in self.database.items() for other in entry["tickers"]}
        groups: dict[str, Counter] = defaultdict(Counter)
        for record in records:
            for filing in record["filings"]:
                for trade in filing["transactions"] or []:
                    if trade["ticker"]:
                        groups[self._ticker(trade)][short_name(trade["assetName"])] += 1
        found = defaultdict(set)
        for company, names in groups.items():
            total = names.total()
            usual = normalize(max(names, key=lambda n: (names[n], n)))
            for name, count in names.items():
                # Rare names are ignored: filers sometimes give the wrong ticker.
                if normalize(name) == usual or (count > 1 and count / total >= 0.2):
                    found[normalize(name)].add(company)
        # A name used for two companies identifies neither.
        self._by_name = {name: next(iter(ids)) for name, ids in found.items() if len(ids) == 1}
        for company, entry in self.database.items():
            if company in groups:
                self._by_name.update((normalize(name), company) for name in entry["names"])
        self._by_name.pop("", None)

    def _ticker(self, trade: dict) -> str:
        key = ticker_key(trade["ticker"])
        return self._main.get(key, key)

    def find(self, name: str) -> str | None:
        """The company a name means, or None. Also tries without "US", as in "Visa USA"."""
        full = normalize(name)
        return self._by_name.get(full) or self._by_name.get(normalize(US_BRANCH.sub("", full)))

    def company(self, trade: dict) -> str:
        """The ID of the company page a trade belongs on."""
        if trade["ticker"]:
            return self._ticker(trade)
        return self.find(short_name(trade["assetName"])) or raw_key(trade)

    def other_names(self, company: str) -> list[str]:
        return self.database.get(company, {}).get("names", [])
