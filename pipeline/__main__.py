"""Command line entry point: python -m pipeline [--dry-run]"""
import argparse
import logging
from datetime import datetime, timezone
from pathlib import Path

from . import config, sync
from .client import make_session
from .extract import extract_pending
from .members import MemberDirectory
from .sources import house
from .store import Store


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m pipeline", description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="list new filings, write nothing")
    parser.add_argument("--data-dir", type=Path, default=config.DATA_DIR)
    parser.add_argument("--year", type=int, action="append",
                        help="index year to read; repeatable (default: last year and this year)")
    parser.add_argument("--retry-failed", action="store_true",
                        help="try again on electronic PTRs that could not be parsed")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(message)s")
    logging.getLogger("urllib3").setLevel(logging.INFO)
    logging.getLogger("pdfminer").setLevel(logging.ERROR)

    session = make_session()
    store = Store(args.data_dir)
    today = datetime.now(timezone.utc).date()

    filings = house.fetch_filings(session, today, config.TIMEOUT_SECONDS, args.year)
    new = sync.new_filings(filings, store)
    if args.dry_run:
        for f in new:
            print(f.filing_date, f.filing_type, f.state_district, f"{f.last}, {f.first}",
                  f.source_url, "[scanned]" if f.is_scanned else "")
        print(f"{len(new)} not in state (includes candidate amendments a real run skips)")
        return

    directory = MemberDirectory.download(
        session, config.LEGISLATOR_URLS, config.OVERRIDES_FILE, config.TIMEOUT_SECONDS
    )
    counts = sync.apply(new, store, directory)
    counts |= extract_pending(store, args.retry_failed)
    store.finish()
    print("Done: " + ", ".join(f"{key}={value}" for key, value in counts.items()))


if __name__ == "__main__":
    main()
