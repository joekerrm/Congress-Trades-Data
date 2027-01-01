"""Source-neutral filing record. The JSON contract is schema/disclosures.schema.json."""
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class RawFiling:
    """A filing as listed by a source, before it is matched to a member."""

    source: str  # "house" | "senate"
    doc_id: str
    filing_type: str  # normalized, e.g. "ptr"
    report_year: int
    filing_date: date
    is_scanned: bool
    source_url: str
    prefix: str
    first: str
    last: str
    state_district: str | None  # e.g. "GA12"; "00" is at-large; None for the Senate
    title: str | None = None  # the source's own title, if it gives one

    @property
    def parse_status(self) -> str:
        if self.is_scanned:
            return "manual_review"
        # Only PTRs will get a transaction parser; other reports are links.
        return "pending" if self.filing_type == "ptr" else "link_only"

    def to_json(self) -> dict:
        return {
            "id": f"{self.source}-{self.doc_id}",
            "source": self.source,
            "docId": self.doc_id,
            "filingType": self.filing_type,
            "reportYear": self.report_year,
            "filingDate": self.filing_date.isoformat(),
            "format": "scanned" if self.is_scanned else "electronic",
            "parseStatus": self.parse_status,
            "needsManualReview": self.is_scanned,
            "sourceUrl": self.source_url,
            "title": self.title,
            "supersededBy": None,
            "filedAs": {
                "prefix": self.prefix,
                "first": self.first,
                "last": self.last,
                "stateDistrict": self.state_district,
            },
            # null = not extracted. An empty list would wrongly say "no trades".
            "transactions": None,
        }
