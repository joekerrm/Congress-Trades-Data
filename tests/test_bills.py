"""Bills from Congress.gov."""
import json
from datetime import date

import pytest

from pipeline.sources import congress
from pipeline.sources.common import SourceError


def bill(number, in_congress=119, kind="HR", **more):
    return {"congress": in_congress, "introducedDate": "2026-01-05", "number": str(number), "type": kind, "title": "An  Act",
            "latestAction": {"actionDate": "2026-01-06", "text": "Referred."}, "policyArea": {"name": None}, **more}


class Session:
    def __init__(self, pages, status=200):
        self.pages, self.status_code, self.asked = pages, status, []

    def get(self, url, timeout, headers, params):
        assert "secret" not in url + str(params) and headers["X-Api-Key"] == "secret"
        self.asked.append(params["offset"])
        self.page = self.pages[params["offset"] // congress.PAGE_SIZE]
        return self

    def raise_for_status(self):
        pass

    def json(self):
        return {"sponsoredLegislation": self.page}


def test_amendments_and_older_bills_are_left_out():
    amendment = {"congress": 119, "introducedDate": "2026-01-01", "number": None, "amendmentNumber": "5", "type": None}
    session = Session([[bill(2), amendment, bill(3, 118)]])
    assert congress.sponsored(session, "A1", "secret", 1) == [{
        "member": "A1", "congress": 119, "type": "HR", "number": 2, "title": "An Act", "introduced": "2026-01-05",
        "topic": None, "action": "Referred.", "actionDate": "2026-01-06"}]


def test_reading_stops_at_the_first_older_page():
    full = [bill(n) for n in range(congress.PAGE_SIZE)]
    session = Session([full, full[:-1] + [bill(1, 118)], full])
    congress.sponsored(session, "A1", "secret", 1)
    assert session.asked == [0, 250]


def test_unknown_member_has_no_bills():
    assert congress.sponsored(Session([[]], 404), "A1", "secret", 1) == []


def test_saved_file_reads_back(tmp_path):
    content = congress.download(Session([[bill(2), bill(9, kind="S", introducedDate="2026-02-01")]]), ["A1"], "secret", date(2027, 1, 1), 1, least=1)
    congress.save(tmp_path / "bills.json", content)
    assert json.loads((tmp_path / "bills.json").read_text("utf-8")) == content
    assert [b["number"] for b in congress.by_member(content)["A1"]] == [9, 2]
    assert not congress.is_due(tmp_path / "bills.json", date(2027, 1, 7))


def test_a_nearly_empty_answer_is_refused():
    with pytest.raises(SourceError):
        congress.download(Session([[bill(2)]]), ["A1"], "secret", date(2027, 1, 1), 1)
