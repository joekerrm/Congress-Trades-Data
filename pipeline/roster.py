"""Who is serving now, cross-checked against the number of seats.

data/roster.json holds the public list of current members. Each state has two
senators and each district one representative, so extra people in a seat mean
the list is out of step. If some of them have a term that has ended, they are
the ones who left. Otherwise nobody is guessed at: all are "unconfirmed".
"""
from collections import defaultdict
from datetime import date

from .sources.common import SourceError

MIN_MEMBERS = 400  # a shorter list is broken, and would label everyone as former

CURRENT, FORMER, UNCONFIRMED = "current", "former", "unconfirmed"


def snapshot(directory, member_ids) -> dict:
    """Return the contents of data/roster.json."""
    if len(directory.current_ids) < MIN_MEMBERS:
        raise SourceError(f"the member list has only {len(directory.current_ids)} people")
    return {
        "updated": directory.updated,
        "members": [{**directory.profile(i), "termEnd": directory.term_end(i)}
                    for i in sorted(directory.current_ids)],
        # People with filings here who are no longer on the list.
        "former": {i: directory.term_end(i) for i in sorted(member_ids)
                   if directory.knows(i) and i not in directory.current_ids},
    }


def seat(member: dict) -> tuple:
    return member["chamber"], member["state"], member["district"]


def overfilled(members: list[dict]) -> list[list[dict]]:
    """Groups of people who share a seat that has no room for them all."""
    seats = defaultdict(list)
    for member in members:
        seats[seat(member)].append(member)
    return [people for (chamber, *_), people in sorted(seats.items(), key=lambda s: str(s[0]))
            if len(people) > (2 if chamber == "senate" else 1)]


def statuses(roster: dict, today: date) -> dict[str, dict]:
    """Return {"status", "leftOn"} for everyone in the roster."""
    def ended(member):
        return member["termEnd"] < today.isoformat()

    result = {m["id"]: {"status": UNCONFIRMED if ended(m) else CURRENT, "leftOn": None}
              for m in roster["members"]}
    for people in overfilled(roster["members"]):
        remaining = [m for m in people if not ended(m)]
        if remaining and not overfilled(remaining):
            for member in people:
                if ended(member):
                    result[member["id"]] = {"status": FORMER, "leftOn": member["termEnd"]}
        else:
            for member in people:
                result[member["id"]] = {"status": UNCONFIRMED, "leftOn": None}
    for member_id, left in roster["former"].items():
        result[member_id] = {"status": FORMER, "leftOn": left}
    return result
