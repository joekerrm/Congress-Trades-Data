# KnowInfluence: congressional trades data

Website: https://knowinfluence.knowdebate.com/

Daily JSON data on U.S. congressional financial disclosures, with links to the
official filings. Not affiliated with Congress. See [DISCLAIMER.md](DISCLAIMER.md),
including the legal limits on using this data.

**Status:** House and Senate filings are indexed and linked, and trades are extracted from
electronic Periodic Transaction Reports in both chambers. Scanned reports and
annual reports are links only (`transactions` is `null`). Current committee
assignments and lobbying reports (from 2026 on) are added for context.

## Data

| File | Contents |
|---|---|
| `data/latest.json` | 100 most recent filings, with up to 25 trades each |
| `data/members/index.json` | All members with filings, for lookups |
| `data/members/<bioguideId>.json` | One member's filings |
| `data/state.json` | IDs already processed, with parse status |
| `data/roster.json` | Who is in office, from the public member list |
| `data/committees.json` | Current committees, subcommittees and their members |
| `data/wealth.jsonl` | Totals of reported assets and debts, one line per annual report since 2021 |
| `data/lobbying/<month>.jsonl` | Lobbying reports by month posted, one per line |

Format: [schema/disclosures.schema.json](schema/disclosures.schema.json).
Trades can be `amended` or `deleted` versions of earlier ones (see `status`), so
do not simply add them all up. Skip filings with `supersededBy` set: a later Senate
amendment restates them in full. Scanned filings, and any the parser cannot read
with confidence, have `"needsManualReview": true`. `unmatched-*.json` files hold
filers who could not be confidently matched to a member; they are retried on
each run. To settle one by hand, add `"STATEDISTRICT|last|first": "bioguideId"`
(or `"senate|last|first"`)
to `config/member_overrides.json`.

Lobbying reports come from LDA.gov. They include amendments, and a company's own
report already includes what it pays outside firms, so do not add them all up;
`pipeline/lobbying.py` handles both. Reports are matched to companies by full name.
`config/company_names.json` lists other tickers, brands and old names for each
company (Google is GOOGL). Check additions by hand: search, company pages and lobbying use them. LDA.gov allows 15 requests a minute, so the first download takes
over five hours; a free key in the `LDA_API_KEY` secret makes it faster. The website
shows lobbying only once the download has nearly caught up.

## Run locally

Needs Python 3.12 or later.

```
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest                  # offline
python -m pipeline --dry-run      # list new filings, write nothing
python -m pipeline                # update data/ (--lobbying-minutes 0 skips lobbying)
python preview.py                 # view the website at http://localhost:8765/
```

Member IDs come from the public-domain
[congress-legislators](https://github.com/unitedstates/congress-legislators) dataset.
