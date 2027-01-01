"""HTTP session with a User-Agent and retries for transient failures."""
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from . import config


def make_session() -> requests.Session:
    session = requests.Session()
    session.headers["User-Agent"] = config.USER_AGENT
    retry = Retry(
        total=4,
        backoff_factor=2,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET", "POST"),  # our only POSTs are repeatable Senate queries
    )
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session
