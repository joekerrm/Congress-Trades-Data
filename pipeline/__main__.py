"""Command line entry point: python -m pipeline [--dry-run]"""
import argparse
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import committees, config, roster, sync, wealth_sync
from .client import make_session
from .extract import extract_pending
from .members import MemberDirectory
from .sources import congress, house, lda, senate, usaspending
from .store import Store
from .wealth import WealthStore


def directory_members(data_dir: Path) -> list[dict]:
    """Everyone serving now, and everyone with filings here who was matched to a member."""
    people = json.loads((data_dir / "roster.json").read_text(encoding="utf-8"))
    return [m for m in people["members"] if m["bioguideId"]] + [{"bioguideId": i} for i in people["former"]]


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m pipeline", description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="list new filings, write nothing")
    parser.add_argument("--data-dir", type=Path, default=config.DATA_DIR)
    parser.add_argument("--year", type=int, action="append",
                        help="year of filings to read; repeatable (default: last year and this year)")
    parser.add_argument("--retry-failed", action="store_true",
                        help="try again on electronic PTRs that could not be parsed")
    parser.add_argument("--lobbying-minutes", type=float, default=20,
                        help="longest time to spend on lobbying reports; 0 skips them (default: 20)")
    parser.add_argument("--wealth-only", action="store_true",
                        help="with --year, only read annual reports, e.g. to add older years")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(message)s")
    logging.getLogger("urllib3").setLevel(logging.INFO)
    logging.getLogger("pdfminer").setLevel(logging.ERROR)

    session = make_session()
    store = Store(args.data_dir)
    today = datetime.now(timezone.utc).date()

    filings, failed = [], []
    for name, fetch in (
        ("House", lambda: house.fetch_filings(session, today, config.TIMEOUT_SECONDS, args.year)),
        ("Senate", lambda: senate.fetch_filings(session, today, config.TIMEOUT_SECONDS, args.year)),
    ):
        try:
            found = fetch()
        except Exception:  # one chamber's outage must not hold up the other
            logging.exception("%s filings could not be read", name)
            failed.append(name)
        else:
            logging.info("%s: %d in-scope filings", name, len(found))
            filings += found
    new = sync.new_filings(filings, store)
    if args.dry_run:
        for f in new:
            print(f.filing_date, f.source, f.filing_type, f.state_district or "", f"{f.last}, {f.first}",
                  f.source_url, "[scanned]" if f.is_scanned else "")
        print(f"{len(new)} not in state (includes candidate amendments a real run skips)")
        sys.exit(1 if failed else 0)

    directory = MemberDirectory.download(
        session, config.LEGISLATOR_URLS, config.OVERRIDES_FILE, config.TIMEOUT_SECONDS
    )
    if args.wealth_only:
        print(wealth_sync.sync(filings, directory, WealthStore(args.data_dir)))
        sys.exit(1 if failed else 0)
    counts = sync.apply(new, store, directory)
    counts |= extract_pending(store, args.retry_failed)
    counts |= wealth_sync.sync(filings, directory, WealthStore(args.data_dir))
    member_ids = store.refresh_profiles(directory)
    store.finish()

    try:
        people = roster.snapshot(directory, member_ids)
        store.save_roster(people)
        for group in roster.overfilled(people["members"]):
            logging.warning("Too many people for one seat: %s", ", ".join(
                f"{m['name']} ({m['chamber']} {m['state']}-{m['district']}, term ends {m['termEnd']})"
                for m in group))
    except Exception:  # the last saved copy stays in use
        logging.exception("The member list could not be saved")
        failed.append("member list")
    try:
        store.save_committees(committees.download(session, config.TIMEOUT_SECONDS))
    except Exception:  # the last saved copy stays in use
        logging.exception("Committees could not be read")
        failed.append("committees")
    try:
        if usaspending.is_due(args.data_dir / "contracts.json", today):
            checked = json.loads(config.CONTRACT_RECIPIENTS_FILE.read_text(encoding="utf-8"))["recipients"]
            store.save_contracts(usaspending.download(session, checked, today, config.TIMEOUT_SECONDS))
    except Exception:  # the last saved copy stays in use
        logging.exception("Federal contracts could not be read")
        failed.append("contracts")
    key = os.environ.get("CONGRESS_API_KEY")
    try:
        file = args.data_dir / "bills.json"
        if key and congress.is_due(file, today):
            people = sorted({m["bioguideId"] for m in directory_members(args.data_dir)})
            congress.save(file, congress.download(session, people, key, today, config.TIMEOUT_SECONDS))
    except Exception:  # the last saved copy stays in use
        logging.exception("Bills could not be read")
        failed.append("bills")
    if args.lobbying_minutes:
        try:
            counts |= lda.sync(session, lda.LobbyingStore(args.data_dir), args.lobbying_minutes,
                               config.TIMEOUT_SECONDS)
        except Exception:  # what was read so far is saved
            logging.exception("Lobbying reports could not be read")
            failed.append("lobbying")
    print("Done: " + ", ".join(f"{key}={value}" for key, value in counts.items()))
    if failed:  # everything else is saved; fail so that GitHub sends an email
        sys.exit(f"Incomplete: could not read {' and '.join(failed)}")


if __name__ == "__main__":
    main()
