"""Large or unusual stock trades, chosen only from public records, and what the member did next.

No stock prices are used here. Nothing is shown until its ID is in config/notable.json, which
also holds notes written by hand: what the company does, known ties, and bills it lobbied on.

An episode is one member's purchases, or sales, of one stock with at most 14 days between them.
Its score, 0 to 100, uses what was known on the filing day:
  dollars    $50,000 = 0, $5 million = 1
  share      of the member's reported assets: 0.5% = 0, 25% = 1
  usual      the same as the member's usual trade = 0, 100 times = 1
  committee  a committee the member sat on that day handles the company's industry
  contract   a federal contract of $50 million or more in the 90 days after a purchase, signed before the filing;
             divided by how many that large the company won
  group      three or more members on the same side within two weeks
  uncommon   not in the big indexes
  late       filed after the 45-day limit
The total falls when the member traded many companies that week, which is often a portfolio change, and by half
when the filing itself says the trade was inherited, automatic or made by an outside manager. Shares given away
are not sales, so they are left out.
"""
import json
import re
from collections import defaultdict
from datetime import date, timedelta
from math import log10
from pathlib import Path
from statistics import median

from . import activity, outlay
from .company_names import short_name

WEIGHTS = {"dollars": 25, "share": 20, "committee": 18, "usual": 15, "contract": 8, "group": 5, "uncommon": 5, "late": 4}
CUT = 30
FIRST, GAP, WATCH = "2025-01-01", 14, 180  # WATCH: days of follow-up
SMALL, FLOOR, SMALL_SHARE = 50_000, 15_000, 0.05  # a smaller trade needs this share of the member's assets
FIRST_SEATS = "2025-02-02"  # committees were still being filled before this
GIVEN = re.compile(r"\bcontribution of [\d,]+ shares|\bdonat|\bgift", re.I)
ROUTINE = re.compile(r"inherit|rebalanc|managed (portfolio|account|fund)|delegated|automatic|reinvest|account closing", re.I)
# Bill topics of the Library of Congress that match an industry in config/industries.json.
TOPICS = {"defense": "Armed Forces and National Security", "finance": "Finance and Financial Sector", "insurance": "Finance and Financial Sector",
          "health": "Health", "oil": "Energy", "utilities": "Energy", "food": "Agriculture and Food",
          "transport": "Transportation and Public Works", "cars": "Transportation and Public Works",
          "media": "Science, Technology, Communications", "education": "Education"}


def clip(x: float) -> float:
    return max(0.0, min(1.0, x))


def days(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def said(trade: dict) -> list[str]:
    """What the filer wrote about the trade. An account's name only counts when it explains something."""
    account = trade.get("account")
    texts = trade.get("description"), trade.get("comments"), account if account and ROUTINE.search(account) else None
    return [" ".join(text.split()) for text in texts if text]


def given(trade: dict) -> bool:
    return any(GIVEN.search(text) for text in said(trade))


def middle(trade: dict) -> float:
    return trade["amountMin"] if trade["amountMax"] is None else (trade["amountMin"] + trade["amountMax"]) / 2


def assets_before(years: list[dict], day: str, filed: str) -> dict | None:
    """The last December 31 before the trade, from a report already public when the trade was filed.

    Else the earliest report we have: new members have no older one.
    """
    years = [y for y in years if y["assets"] and y["assets"]["estimate"] > 0]
    before = [y for y in years if f"{y['year']}-12-31" < day and y["filed"] <= filed]
    return (before or years[:1] or [None])[-1]


def parts(e: dict, as_large: int = 0) -> dict[str, float]:
    share, award = e["share"], e["award"]
    return {
        "dollars": clip(log10(e["amount"] / SMALL) / 2),
        "share": clip(log10(share / 0.005) / log10(50)) if share else 0.0,
        "usual": clip(log10(e["amount"] / e["usual"]) / 2),
        "committee": float(bool(e["handledBy"])),
        "contract": clip(0.3 + 0.35 * log10(award["amount"] / 5e7)) / as_large if award and award["date"] <= e["filed"] else 0.0,
        "group": clip((e["group"] - 2) / 4) * (1 if e["uncommon"] else 0.5),
        "uncommon": float(e["uncommon"]),
        "late": clip(0.3 + (e["late"] - 45) / 250) if e["late"] else 0.0}


def score(e: dict, as_large: int = 0) -> float:
    """Without a readable assets report, the other parts are scaled up in its place."""
    weights = {k: w for k, w in WEIGHTS.items() if k != "share" or e["share"] is not None}
    found = parts(e, as_large)
    total = 100 * sum(w * found[k] for k, w in weights.items()) / sum(weights.values())
    return total / (1 + max(0, e["spread"] - 3) / 10) / (2 if e["routine"] else 1)


def considered(amount: float, share: float | None) -> bool:
    return amount >= SMALL or (amount > FLOOR and share is not None and share >= SMALL_SHARE)


def _next(e: dict, trades: list[tuple], awards: list[dict]) -> list[dict]:
    """The member's later trades in the company, options too, by filing and side; and the largest contract."""
    end, grouped = (date.fromisoformat(e["to"]) + timedelta(days=WATCH)).isoformat(), defaultdict(list)
    for filing, t in trades:
        if e["to"] < t["transactionDate"] <= end and t["type"] in activity.SIGNS:
            grouped[filing["id"], activity.SIGNS[t["type"]], not outlay.counts(t)].append((filing, t))
    steps = []
    for (_, sign, option), rows in grouped.items():
        filing, own = rows[0][0], [t for _, t in rows]
        steps.append({"kind": "trade", "date": min(t["transactionDate"] for t in own), "to": max(t["transactionDate"] for t in own),
                      "sign": sign, "option": option,
                      "exercised": sign > 0 and any(re.match("exercised", text, re.I) for t in own for text in said(t)), "low": sum(t["amountMin"] for t in own),
                      "high": None if any(t["amountMax"] is None for t in own) else sum(t["amountMax"] for t in own),
                      "filed": filing["filingDate"], "filing": filing["id"], "url": filing["sourceUrl"]})
    later = [a for a in awards if e["to"] < a["date"] <= end]
    if later:
        a = max(later, key=lambda a: a["amount"])
        steps.append({"kind": "contract", "date": a["date"], "amount": a["amount"], "agency": a["agency"], "url": a["url"], "total": len(awards)})
    return sorted(steps, key=lambda s: s["date"])


def find(records: list[dict], names, stocks, lists, history, worth: dict, grouped: dict, awards: list[dict], bills: dict,
         committee_names: dict) -> list[dict]:
    """Every episode since 2025 with its score, newest filing first. records must have their notes."""
    won, found = defaultdict(list), []
    for a in awards:
        won[a["company"]].append(a)
    for record in records:
        member, rows, amounts, week, everything = record["member"], defaultdict(list), [], [], defaultdict(list)
        for filing, t in outlay.current_trades(record["filings"]):
            if not (t["ticker"] and FIRST <= t["transactionDate"] <= filing["filingDate"]) or given(t):
                continue
            company, sign = names.company(t), activity.SIGNS.get(t["type"])
            everything[company].append((filing, t))
            if sign and t["assetType"] in ("ST", "Stock") and not stocks.is_fund(t["ticker"], t["assetName"]):
                amounts.append(middle(t))
                week.append((t["transactionDate"], company))
                rows[company, sign].append((filing, t))
        for (company, sign), own in rows.items():
            own.sort(key=lambda r: r[1]["transactionDate"])
            part = []
            for row in own + [None]:
                if part and (row is None or days(part[-1][1]["transactionDate"], row[1]["transactionDate"]) > GAP):
                    found.append(_episode(member, company, sign, part, rows, median(amounts), week, everything[company],
                                          stocks, lists, history, worth, grouped, won[company], bills, committee_names))
                    part = []
                if row:
                    part.append(row)
    return sorted(found, key=lambda e: (e["filed"], e["score"]), reverse=True)


def _episode(member, company, sign, part, rows, usual, week, everything, stocks, lists, history, worth, grouped, awards,
             bills, committee_names) -> dict:
    trades = [t for _, t in part]
    first, last, filed = trades[0]["transactionDate"], trades[-1]["transactionDate"], max(f["filingDate"] for f, _ in part)
    label, amount = short_name(trades[0]["assetName"]), sum(map(middle, trades))
    report = assets_before(worth.get(member["id"], []), first, filed)
    seats, handling = history.on(member["id"], max(first, FIRST_SEATS)), lists.handled_by(company)
    near = [g for g in grouped.get(company, {"groups": []})["groups"] if (g["side"] == "bought") == (sign > 0)
            and any(m["id"] == member["id"] for m in g["members"]) and g["from"] <= last and g["to"] >= first]
    after = [a for a in awards if sign > 0 and 0 < days(last, a["date"]) <= 90]
    award = max(after, key=lambda a: a["amount"], default=None)
    topic = TOPICS.get(lists.industry(company))
    earlier = [t for _, t in everything if t["transactionDate"] < first and t["type"] in activity.SIGNS]
    e = {
        "id": f"{member['id']}-{company}-{'buy' if sign > 0 else 'sell'}-{first}", "member": member, "company": company,
        "ticker": trades[0]["ticker"], "name": label, "sign": sign, "from": first, "to": last, "trades": len(trades),
        "amount": amount, "low": sum(t["amountMin"] for t in trades),
        "high": None if any(t["amountMax"] is None for t in trades) else sum(t["amountMax"] for t in trades),
        "usual": usual, "filed": filed, "url": part[-1][0]["sourceUrl"], "owners": sorted({t["owner"] or "unknown" for t in trades}),
        "share": amount / report["assets"]["estimate"] if report else None,
        "assets": report and {"year": report["year"], "estimate": report["assets"]["estimate"], "unknown": report["assets"]["unknown"],
                              "url": report["url"], "later": report["filed"] > filed},
        "committees": [committee_names.get(c, c) for c in seats], "handledBy": [committee_names.get(c, c) for c in seats if c in handling],
        "industry": lists.label(company),
        "bills": topic and {"topic": topic, "count": sum(b["topic"] == topic and abs(days(first, b["introduced"])) <= WATCH
                                                         for b in bills.get(member["id"], []))},
        "group": max((len(g["members"]) for g in near), default=0), "uncommon": stocks.uncommon({company}, label, {"ST"}),
        "late": max((t.get("notes", {}).get("late", 0) for t in trades), default=0), "award": award,
        "before": {"bought": sum(activity.SIGNS[t["type"]] > 0 for t in earlier), "sold": sum(activity.SIGNS[t["type"]] < 0 for t in earlier)},
        "said": list(dict.fromkeys(text for t in trades for text in said(t)))[:6],
        "routine": all(any(ROUTINE.search(text) for text in said(t)) for t in trades),
        "spread": len({c for d, c in week if abs(days(first, d)) <= 3}),
        # Bought and sold within days: often a transfer or conversion
        "offset": any(abs(days(t["transactionDate"], o["transactionDate"])) <= 3 for t in trades for _, o in rows.get((company, -sign), []))}
    e["next"] = _next(e, everything, awards)
    e["score"] = score(e, sum(a["amount"] >= award["amount"] for a in awards) if award else 0)
    e["chosen"] = e["score"] >= CUT and not e["offset"] and considered(amount, e["share"])
    return e


PUBLIC = ("id", "member", "company", "ticker", "name", "sign", "from", "to", "trades", "low", "high", "amount", "usual", "filed", "url", "owners",
          "share", "assets", "committees", "handledBy", "industry", "bills", "group", "uncommon", "late", "before", "said", "next")


def published(found: list[dict], approved: dict, today: date) -> list[dict]:
    """The approved trades, with their notes. watching: later trades may still be added."""
    return [{**{k: e[k] for k in PUBLIC}, "notes": approved[e["id"]],
             "watching": days(e["to"], today.isoformat()) <= WATCH} for e in found if e["id"] in approved]


def pending(found: list[dict], reviewed: set[str]) -> list[dict]:
    return [e for e in found if e["chosen"] and e["id"] not in reviewed]


def _money(n: float) -> str:
    return f"${n / 1e6:.3g} million" if n >= 1e6 else f"${float(f'{n:.3g}'):,.0f}"


def span(low: int, high: int | None) -> str:
    low -= low % 10  # ranges start at $1,001, $15,001 and so on
    return f"more than {_money(low)}" if high is None else f"{_money(low)} to {_money(high)}"


def percent(share: float) -> str:
    return f"{share:.0%}" if share >= 0.1 else f"{share:.1%}" if share >= 0.001 else "less than 0.1%"


def alerts(shown: list[dict]) -> list[dict]:
    """What the Android app says: one alert for each trade, and one for each later report about it.

    The app depends on this format: id, date, title, text and trade (the entry's ID on the page).
    """
    result = []
    for e in shown:
        who, name = e["member"]["name"], e["name"].rstrip(".")
        owner = "" if {"self", "joint"} & set(e["owners"]) else " (spouse)" if e["owners"] == ["spouse"] else " (family)"
        text = f"{span(e['low'], e['high'])}{owner}"
        if e["share"] and not e["assets"]["later"]:
            text += f", {'up to ' if e['assets']['unknown'] else ''}about {percent(e['share'])} of reported assets"
        if e["handledBy"]:
            text += f". Sat on the {' and the '.join(e['handledBy'])}, which handles this industry"
        result.append({"id": e["id"], "date": e["filed"], "title": f"Notable trade: {who} {'bought' if e['sign'] > 0 else 'sold'} {name}",
                       "text": text + ".", "trade": e["id"]})
        for s in e["next"]:
            if s["kind"] == "trade" and s["filed"] > e["filed"]:
                verb = "bought" if s["sign"] > 0 else "sold"
                again = " more" if s["sign"] == e["sign"] else " back" if s["sign"] > 0 else ""
                result.append({"id": f"{e['id']}+{s['filing']}+{s['sign']}+{int(s['option'])}", "date": s["filed"], "title": f"Follow-up: {who} {verb}{again} {name}",
                               "text": f"{span(s['low'], s['high'])}{' in options' if s['option'] else ' by exercising options' if s.get('exercised') else ''}, traded from {s['date']}. "
                                       f"The earlier {'purchase' if e['sign'] > 0 else 'sale'} was {span(e['low'], e['high'])}.", "trade": e["id"]})
    return sorted(result, key=lambda a: (a["date"], a["id"]), reverse=True)


def review_file(file: Path) -> dict:
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else {"trades": {}, "leftOut": {}}
