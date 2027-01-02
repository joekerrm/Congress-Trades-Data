"""Match a filer's name and district to a member's bioguide ID.

The sources give names, not IDs, and names vary ("McClain Delaney, April" is
listed as "Delaney, April McClain"). Matching is scored and conservative: a
filing with no clear match goes in an "unmatched-..." file and is retried on
every run, because a wrong match would pin trades on the wrong person.
"""
import json
import logging
import re
import unicodedata
from datetime import date, timedelta
from pathlib import Path

from .sources.common import last_modified

log = logging.getLogger(__name__)

# A filing may come shortly before a term starts or well after it ends.
BEFORE_TERM = timedelta(days=60)
AFTER_TERM = timedelta(days=730)
MIN_SCORE = 5
SUFFIXES = {"jr", "sr", "ii", "iii", "iv"}


def tokens(text: str) -> set[str]:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return set(re.findall(r"[a-z]+", ascii_text.lower().replace("'", "")))


def _first_names_agree(a: set[str], b: set[str]) -> bool:
    """True on a shared first three letters, e.g. Rick / Richard."""
    return any(x[:3] == y[:3] for x in a for y in b if len(x) > 2 and len(y) > 2)


def override_key(filed_as: dict) -> str:
    place = filed_as["stateDistrict"] or "senate"
    return "|".join((place, filed_as["last"], filed_as["first"])).lower()


def unmatched_profile(filed_as: dict, chamber: str) -> dict:
    district = filed_as["stateDistrict"] or ""
    raw = f"{district or chamber} {filed_as['last']} {filed_as['first']}"
    ascii_raw = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_raw.lower()).strip("-")
    return {
        "id": f"unmatched-{slug}",
        "bioguideId": None,
        "name": f"{filed_as['first']} {filed_as['last']}".strip(),
        "party": None,
        "chamber": chamber,
        "state": district[:2] or None,
        "district": int(district[2:]) if district[2:].isdigit() else None,
    }


class MemberDirectory:
    def __init__(self, legislators: list[dict], overrides: dict[str, str] | None = None,
                 current_ids: set[str] = frozenset(), updated: str | None = None):
        self.current_ids, self.updated = current_ids, updated
        self._by_id = {person["id"]["bioguide"]: person for person in legislators}
        self._overrides = {k.lower(): v for k, v in (overrides or {}).items()}
        self._house_terms: dict[str, list] = {}
        self._senate_terms: list = []
        for person in legislators:
            for term in person["terms"]:
                if term["type"] == "rep":
                    self._house_terms.setdefault(term["state"], []).append((person, term))
                else:
                    self._senate_terms.append((person, term))

    @classmethod
    def download(cls, session, urls, overrides_file: Path, timeout: int):
        """The first URL lists current members; the others, former ones."""
        legislators, current_ids, updated = [], None, None
        for url in urls:
            response = session.get(url, timeout=timeout)
            response.raise_for_status()
            people = response.json()
            if current_ids is None:
                current_ids = {person["id"]["bioguide"] for person in people}
                updated = last_modified(response)
            legislators += people
        return cls(legislators, json.loads(overrides_file.read_text(encoding="utf-8")), current_ids, updated)

    def knows(self, bioguide: str) -> bool:
        return bioguide in self._by_id

    def term_end(self, bioguide: str) -> str:
        return self._by_id[bioguide]["terms"][-1]["end"]

    def fec_ids(self, bioguide: str) -> list[str]:
        """Candidate IDs at the Federal Election Commission."""
        return self._by_id[bioguide]["id"].get("fec", [])

    def profile(self, bioguide: str) -> dict:
        person = self._by_id[bioguide]
        name, term = person["name"], person["terms"][-1]
        return {
            "id": bioguide,
            "bioguideId": bioguide,
            "name": name.get("official_full") or f"{name['first']} {name['last']}",
            "party": term.get("party"),
            "chamber": "senate" if term["type"] == "sen" else "house",
            "state": term["state"],
            "district": term.get("district"),
        }

    def match(self, source: str, filed_as: dict, filed: date, filing_type: str) -> dict | None:
        """Return the member's profile, or None if there is no single clear match.

        Senate filings give no state, so there a last name alone is never
        enough: the first name must agree too (see MIN_SCORE).
        """
        override = self._overrides.get(override_key(filed_as))
        if override:
            return self.profile(override)

        place = filed_as["stateDistrict"] or ""
        district = place[2:]
        terms = self._senate_terms if source == "senate" else self._house_terms.get(place[:2], [])
        last, first = tokens(filed_as["last"]) - SUFFIXES, tokens(filed_as["first"])
        scores: dict[str, int] = {}
        for person, term in terms:
            if date.fromisoformat(term["start"]) > filed + BEFORE_TERM:
                continue
            if date.fromisoformat(term["end"]) < filed - AFTER_TERM:
                continue
            name = person["name"]
            person_last = tokens(name["last"]) - SUFFIXES
            if person_last == last:
                score = 4
            elif person_last <= last | first:  # compound or married names
                score = 3
            else:
                continue
            given = tokens(" ".join(name.get(k, "") for k in ("first", "middle", "nickname")))
            first_agrees = _first_names_agree(first, given)
            # Candidates file amendments too; don't pin one on a namesake.
            if source == "house" and filing_type == "amendment" and not (first_agrees or filed_as["prefix"] == "Hon."):
                continue
            score += 2 * first_agrees
            score += 2 * (district.isdigit() and int(district) == term.get("district"))
            bioguide = person["id"]["bioguide"]
            scores[bioguide] = max(score, scores.get(bioguide, 0))

        best = max(scores.values(), default=0)
        winners = [bioguide for bioguide, score in scores.items() if score == best]
        if best < MIN_SCORE or len(winners) != 1:
            return None
        return self.profile(winners[0])
