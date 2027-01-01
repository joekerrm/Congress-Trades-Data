# KnowInfluence: congressional trades data

Website: https://knowinfluence.knowdebate.com/

Daily JSON data on U.S. congressional financial disclosures, with links to the
official filings. Not affiliated with Congress. See [DISCLAIMER.md](DISCLAIMER.md),
including the legal limits on using this data.

**Status:** House and Senate filings are indexed and linked, and trades are extracted from
electronic Periodic Transaction Reports in both chambers. Scanned reports and
annual reports are links only (`transactions` is `null`).

## Data

| File | Contents |
|---|---|
| `data/latest.json` | 100 most recent filings, with up to 25 trades each |
| `data/members/index.json` | All members with filings, for lookups |
| `data/members/<bioguideId>.json` | One member's filings |
| `data/state.json` | IDs already processed, with parse status |

Format: [schema/disclosures.schema.json](schema/disclosures.schema.json).
Trades can be `amended` or `deleted` versions of earlier ones (see `status`), so
do not simply add them all up. Skip filings with `supersededBy` set: a later Senate
amendment restates them in full. Scanned filings, and any the parser cannot read
with confidence, have `"needsManualReview": true`. `unmatched-*.json` files hold
filers who could not be confidently matched to a member; they are retried on
each run. To settle one by hand, add `"STATEDISTRICT|last|first": "bioguideId"`
(or `"senate|last|first"`)
to `config/member_overrides.json`.

## Run locally

Needs Python 3.12 or later.

```
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest                  # offline
python -m pipeline --dry-run      # list new filings, write nothing
python -m pipeline                # update data/
python preview.py                 # view the website at http://localhost:8765/
```

Member IDs come from the public-domain
[congress-legislators](https://github.com/unitedstates/congress-legislators) dataset.
