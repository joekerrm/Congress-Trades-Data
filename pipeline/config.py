"""Constants shared across the pipeline."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
OVERRIDES_FILE = ROOT / "config" / "member_overrides.json"

SCHEMA_VERSION = 1
LATEST_LIMIT = 100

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
