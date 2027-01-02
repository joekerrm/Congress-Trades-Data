"""Assemble the finished website in _site/: python -m pipeline.build_site

Needs only the standard library. Everything derived from the stored data
(company, committee and lobbying pages) is built here and not kept in the
repository.
"""
import hashlib
import json
import shutil
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import activity, committees, companies, config, groups, industries, lobbying, notable, notes, outlay, roster, wealth
from .committee_history import CommitteeHistory
from .company_names import CompanyNames
from .stock_lists import StockLists
from .sources import bills as bill_source
from .sources import awards, usaspending
from .sources.lda import START, LobbyingStore
from .store import Store

OUTPUT = config.ROOT / "_site"
# Quarterly totals are misleading while the first download is still under way,
# so lobbying appears only once it has nearly caught up.
MAX_LOBBYING_LAG = timedelta(days=21)
# Long enough for reports that a chamber lists late.
ALERT_WINDOW = timedelta(days=45)
APP_ALERTS = 100  # notable trades and follow-ups, newest first


def _write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"schemaVersion": config.SCHEMA_VERSION, **payload},
                      ensure_ascii=False, separators=(",", ":"))
    path.write_text(text + "\n", encoding="utf-8", newline="\n")


def _build_lobbying(data_dir: Path, folder: Path, names: CompanyNames, have: set[str],
                    today: date) -> set[str]:
    """Write one file per first letter. Return the companies that have reports."""
    store = LobbyingStore(data_dir)
    through = datetime.fromisoformat(store.cursor).date()
    if today - through > MAX_LOBBYING_LAG:
        return set()
    found = lobbying.build(store.read_all(), names, have)
    letters = defaultdict(dict)
    for company, summary in found.items():
        letters[companies.shard_name(company)][company] = summary
    for letter, content in letters.items():
        _write(folder / f"{letter}.json", {
            "from": START[:10], "through": through.isoformat(), "accessed": store.retrieved,
            "companies": content})
    return set(found)


def _sources(data_dir: Path, records: list[dict], lobbying_shown: bool) -> dict:
    """How current each source is: the newest report filed, or when we last read a list."""
    dates = {}
    for source in ("house", "senate"):
        dates[source] = max((f["filingDate"] for r in records for f in r["filings"]
                             if f["source"] == source and f.get("filingType") == "ptr"), default=None)
    for name in ("committees", "contracts", "bills", "campaigns"):
        saved = data_dir / f"{name}.json"
        dates[name] = json.loads(saved.read_text(encoding="utf-8")).get("updated") if saved.exists() else None
    dates["lobbying"] = LobbyingStore(data_dir).cursor[:10] if lobbying_shown else None
    return dates


def _build_latest(data_dir: Path, output: Path, records: list[dict]) -> None:
    """latest.json again, with notes. Its filings may hold only their first trades."""
    latest = json.loads((data_dir / "latest.json").read_text(encoding="utf-8"))
    noted = {f["id"]: f for record in records for f in record["filings"]}
    filings = []
    for filing in latest["filings"]:
        full = noted[filing["id"]]
        filings.append({**filing, "transactions": full["transactions"] and
                        full["transactions"][:config.LATEST_TRANSACTIONS],
                        **({"notes": full["notes"]} if "notes" in full else {})})
    _write(output / "data" / "latest.json", {"filings": filings})


def _build_alerts(output: Path, records: list[dict], names: CompanyNames) -> None:
    """A small list of recent trade reports, which the Android app checks for alerts.

    The app depends on this format: add fields if needed, but keep these.
    """
    recent = []
    for record in records:
        for filing in record["filings"]:
            if filing.get("filingType") == "ptr" and not filing.get("supersededBy"):
                trades = filing["transactions"]
                recent.append({
                    "id": filing["id"], "filed": filing["filingDate"],
                    "member": record["member"]["id"], "name": record["member"]["name"],
                    "trades": None if trades is None else len(trades),
                    "companies": sorted({names.company(t) for t in trades or []})})
    recent.sort(key=lambda f: (f["filed"], f["id"]), reverse=True)
    if recent:
        since = (date.fromisoformat(recent[0]["filed"]) - ALERT_WINDOW).isoformat()
        recent = [f for f in recent if f["filed"] >= since]
    _write(output / "data" / "alerts.json", {"filings": recent})


def _build_members(data_dir: Path, folder: Path, records: list[dict], worth: dict,
                   bills: dict, campaigns: dict, today: date) -> list[dict]:
    """Add each person's status, and a page for current members without filings.

    Returns the records with both. Repository files keep only what was filed.
    """
    source = data_dir / "roster.json"
    if not source.exists():
        for record in records:
            _write(folder / f"{record['member']['id']}.json", record)
        return records
    people = json.loads(source.read_text(encoding="utf-8"))
    status = roster.statuses(people, today)
    have = {record["member"]["id"] for record in records}
    records = records + [
        {"member": {k: v for k, v in m.items() if k != "termEnd"}, "filings": [], "years": [],
         "wealth": worth.get(m["id"], []), "bills": bills.get(m["id"]), "campaigns": campaigns.get(m["id"])}
        for m in people["members"] if m["id"] not in have]
    records = [{**r, "member": {**r["member"], **status.get(r["member"]["id"], {"status": None, "leftOn": None})}}
               for r in records]
    for record in records:
        _write(folder / f"{record['member']['id']}.json", record)
    _write(folder / "index.json", {"updated": people["updated"], "members": [
        {**r["member"], "filingCount": len(r["filings"]),
         "latestFilingDate": r["filings"][0]["filingDate"] if r["filings"] else None} for r in records]})
    return records


def _build_committees(data_dir: Path, output: Path, records: list[dict],
                      names: CompanyNames, trades: dict, labels: dict[str, str],
                      lists: industries.Industries) -> dict[str, str]:
    """Write the committee pages and return the committees' names by ID."""
    source = data_dir / "committees.json"
    if not source.exists():
        return {}
    saved = json.loads(source.read_text(encoding="utf-8"))
    everything, updated = saved["committees"], saved.get("updated")
    by_id = {record["member"]["id"]: record for record in records}
    counts = industries.trades_by_member(trades)
    overlaps = {c["id"]: found for c in everything if (found := industries.overlap(
        lists, c["id"], [m["id"] for m in c["members"]], counts, labels))}
    folder = output / "data" / "committees"
    _write(folder / "index.json", {"updated": updated, "committees": [
        {"id": c["id"], "name": c["name"], "chamber": c["chamber"], "members": len(c["members"]),
         **({"industries": overlaps[c["id"]]["industries"], "industryTrades": overlaps[c["id"]]["trades"]}
            if c["id"] in overlaps else {})}
        for c in everything]})
    for committee in everything:
        handled = overlaps.get(committee["id"])
        _write(folder / f"{committee['id']}.json", {
            "updated": updated, **committees.with_trades(committee, by_id, names), "overlap": handled,
            "trades": industries.committee_rows(trades, [m["id"] for m in committee["members"]],
                                                [c["id"] for c in handled["companies"]] if handled else [])})
    for member_id, seats in committees.by_member(everything, overlaps).items():
        if member_id in by_id:
            _write(output / "data" / "members" / f"{member_id}.json",
                   {**by_id[member_id], "committees": seats, "committeesUpdated": updated})
    return {c["id"]: c["name"] for c in everything}


def _build_groups(output: Path, records: list[dict], trades: dict, index: list[dict],
                  stocks: StockLists) -> dict[str, dict]:
    """Write every group of trades to one file, and return them by company."""
    labels = {c["id"]: c["name"] for c in index if c["ticker"] and not stocks.is_fund(c["ticker"], c["name"])}
    found = groups.by_company(trades, set(labels))
    everything = [{"company": company, "name": labels[company], "traders": entry["traders"], **group}
                  for company, entry in found.items() for group in entry["groups"]]
    everything.sort(key=lambda g: (g["to"], len(g["members"]), g["company"]), reverse=True)
    used = {m["id"] for g in everything for m in g["members"]}
    _write(output / "data" / "groups.json", {
        "members": {r["member"]["id"]: r["member"] for r in records if r["member"]["id"] in used}, "groups": everything})
    return found


def _build_notable(data_dir: Path, output: Path, records: list[dict], names: CompanyNames, stocks: StockLists,
                   lists: industries.Industries, worth: dict, grouped: dict, bills: dict, committee_names: dict, today: date) -> int:
    """The approved notable trades, and what the Android app says about them."""
    review = notable.review_file(config.NOTABLE_FILE)
    found = notable.find(records, names, stocks, lists, CommitteeHistory(data_dir / "committee_history.json"), worth, grouped,
                         awards.load(data_dir / "awards.json")["awards"], bills, committee_names)
    shown = notable.published(found, review["trades"], today)
    _write(output / "data" / "notable.json", {"trades": shown})
    _write(output / "data" / "notable_alerts.json", {"alerts": notable.alerts(shown)[:APP_ALERTS]})
    return len(shown)


def _version_files(output: Path) -> None:
    """Put a code for the content in the address of each shared file, as in app.js?v=1a2b3c4d.

    The server lets browsers keep these files for 30 days, but pages for only 10
    minutes. Without this, a new page runs with an old script and breaks.
    """
    pages = {page: page.read_text(encoding="utf-8") for page in output.glob("*.html")}
    for name in ("app.js", "style.css", "icon.svg", "apple-touch-icon.png"):
        code = hashlib.sha256((output / name).read_bytes()).hexdigest()[:8]
        pages = {page: text.replace(f'"{name}"', f'"{name}?v={code}"') for page, text in pages.items()}
    for page, text in pages.items():
        page.write_text(text, encoding="utf-8", newline="\n")


def build(data_dir: Path = config.DATA_DIR, output: Path = OUTPUT, today: date | None = None) -> dict:
    today = today or datetime.now(timezone.utc).date()
    if output.exists():
        shutil.rmtree(output)
    shutil.copytree(config.ROOT / "site", output)
    _version_files(output)
    shutil.copytree(data_dir / "members", output / "data" / "members")
    records = Store(data_dir).member_records()
    names = CompanyNames(records, config.COMPANY_NAMES_FILE)
    worth = wealth.by_member(wealth.WealthStore(data_dir).reports.values())
    saved = data_dir / "bills.json"
    content = json.loads(saved.read_text(encoding="utf-8")) if saved.exists() else {"updated": None, "bills": []}
    bills = {member: {"updated": content["updated"], "list": found}
             for member, found in bill_source.by_member(content).items()}
    saved = data_dir / "campaigns.json"
    content = json.loads(saved.read_text(encoding="utf-8")) if saved.exists() else {"updated": None, "members": {}}
    campaigns = {member: {"updated": content["updated"], "periods": rows} for member, rows in content["members"].items()}
    records = [{**notes.annotate(record, names.company), "years": outlay.by_year(record["filings"]),
                "wealth": worth.get(record["member"]["id"], []), "bills": bills.get(record["member"]["id"]),
                "campaigns": campaigns.get(record["member"]["id"])}
               for record in records]
    lists = industries.Industries(config.INDUSTRIES_FILE)
    saved = data_dir / "committees.json"
    seats = committees.by_member(json.loads(saved.read_text(encoding="utf-8"))["committees"]) if saved.exists() else {}
    records = [industries.tag_trades(r, seats.get(r["member"]["id"], []), lists, names.company) for r in records]
    _build_latest(data_dir, output, records)
    _build_alerts(output, records, names)
    everyone = _build_members(data_dir, output / "data" / "members", records, worth, bills, campaigns, today)
    stocks = StockLists(config.STOCK_LISTS_FILE)
    index, shards = companies.build(records, names, stocks)
    trades = activity.by_company(records, names)
    _write(output / "data" / "companies" / "trades.json", trades)
    grouped = _build_groups(output, everyone, trades, index, stocks)
    committee_names = _build_committees(data_dir, output, everyone, names, trades,
                                        {c["id"]: c["name"] for c in index}, lists)
    notable_count = _build_notable(data_dir, output, records, names, stocks, lists, worth, grouped,
                                   {m: b["list"] for m, b in bills.items()}, committee_names, today)
    saved = data_dir / "contracts.json"
    contracts = usaspending.by_company(json.loads(saved.read_text(encoding="utf-8"))) if saved.exists() else {}
    for entry in index:
        if entry["id"] in contracts:
            entry["contracts"] = contracts[entry["id"]]["amount"]
    _write(output / "data" / "recent.json", activity.recent(records, today))
    lobbied = _build_lobbying(data_dir, output / "data" / "lobbying", names,
                              {entry["id"] for entry in index}, today)
    _write(output / "data" / "sources.json", _sources(data_dir, records, bool(lobbied)))
    _write(output / "data" / "companies" / "index.json", {"listsUpdated": stocks.updated, "companies": index})
    for letter, shard in shards.items():
        for key, company in shard["companies"].items():
            company["lobbying"] = key in lobbied
            company["contracts"] = contracts.get(key)
            company["grouped"] = grouped.get(key)
            company["industry"] = lists.label(key)
            company["committees"] = [{"id": c, "name": committee_names[c]} for c in lists.handled_by(key)
                                     if c in committee_names]
        _write(output / "data" / "companies" / f"{letter}.json", shard)
    return {"companies": len(index), "companiesWithLobbying": len(lobbied),
            "companiesWithContracts": len(contracts), "notable": notable_count, "groups": sum(len(g["groups"]) for g in grouped.values())}


if __name__ == "__main__":
    print(f"Built {OUTPUT}: {build()}")
