"""Constants shared across the pipeline."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
OVERRIDES_FILE = ROOT / "config" / "member_overrides.json"
STOCK_LISTS_FILE = ROOT / "config" / "stock_lists.json"
INDUSTRIES_FILE = ROOT / "config" / "industries.json"
CONTRACT_RECIPIENTS_FILE = ROOT / "config" / "contract_recipients.json"
COMPANY_NAMES_FILE = ROOT / "config" / "company_names.json"
NOTABLE_FILE = ROOT / "config" / "notable.json"

SCHEMA_VERSION = 1
LATEST_LIMIT = 100
# One filing can list thousands of trades, so latest.json carries only the first
# few of each; the member file has them all.
LATEST_TRANSACTIONS = 25

# Set PIPELINE_USER_AGENT to add a project URL or contact if you want one.
USER_AGENT = os.environ.get(
    "PIPELINE_USER_AGENT", "Mozilla/5.0 (compatible; congress-disclosure-tracker/0.1)"
)
TIMEOUT_SECONDS = 60

# Public-domain roster (github.com/unitedstates/congress-legislators): bioguide IDs.
LEGISLATOR_URLS = (
    "https://unitedstates.github.io/congress-legislators/legislators-current.json",
    "https://unitedstates.github.io/congress-legislators/legislators-historical.json",
)
