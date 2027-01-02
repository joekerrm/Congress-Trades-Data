"""Times when several members bought, or several sold, the same stock within two weeks.

Popular stocks are traded so often that some groups appear by chance, so each
group also says how many members have traded the stock at all.
"""
from datetime import date

WINDOW_DAYS = 14
MIN_MEMBERS = 3
FIRST_DAY = 20250101  # our reports start in 2025, so earlier days are incomplete


def _ordinal(day: int) -> int:
    return date(day // 10000, day // 100 % 100, day % 100).toordinal()


def find(rows: list[list]) -> list[dict]:
    """Groups in one company's trades, given as activity.by_company writes them.

    The window with the most members is taken first and its trades are used up,
    so that no trade is in two groups. Members are numbers, as in the input.
    """
    groups = []
    for sign, side in ((1, "bought"), (-1, "sold")):
        left = sorted((_ordinal(r[0]), r[0], r[1]) for r in rows if r[2] == sign and r[0] >= FIRST_DAY)
        while True:
            best, most = [], MIN_MEMBERS - 1
            for start in {trade[0] for trade in left}:
                window = [t for t in left if start <= t[0] < start + WINDOW_DAYS]
                people = len({t[2] for t in window})
                if people > most or (people == most and best and start < best[0][0]):
                    best, most = window, people
            if not best:
                break
            counts: dict[int, int] = {}
            for _, _, member in best:
                counts[member] = counts.get(member, 0) + 1
            groups.append({"side": side, "from": _iso(best[0][1]), "to": _iso(best[-1][1]),
                           "members": [[m, n] for m, n in counts.items()]})
            left = [t for t in left if t not in best]
    return sorted(groups, key=lambda g: (g["to"], g["from"], g["side"]), reverse=True)


def _iso(day: int) -> str:
    return f"{day // 10000}-{day // 100 % 100:02}-{day % 100:02}"


def by_company(activity: dict, stocks: set[str]) -> dict[str, dict]:
    """Groups for each of the given companies, with member IDs instead of numbers."""
    result = {}
    for company, rows in activity["companies"].items():
        found = find(rows) if company in stocks else []
        if found:
            for group in found:
                group["members"] = [{"id": activity["members"][m], "trades": n} for m, n in group["members"]]
            result[company] = {"traders": len({r[1] for r in rows if r[0] >= FIRST_DAY}), "groups": found}
    return result
