"""Bills and their topics."""
import io
import json
import zipfile
from datetime import date

import pytest

from pipeline.bill_topics import add_topics
from pipeline.sources import bills
from pipeline.sources.common import SourceError

XML = """<billStatus><bill><number>{0}</number><type>HR</type><introducedDate>2026-01-05</introducedDate><congress>119</congress>
<sponsors><item><bioguideId>A1</bioguideId></item></sponsors>{1}<title>An  Act</title>
<latestAction><actionDate>2026-01-06</actionDate><text>Became Public Law No: 119-1.</text></latestAction></bill></billStatus>"""
EXTRA = """<policyArea><name>Taxation</name></policyArea><laws><item/></laws>
<subjects><legislativeSubjects><item><name>Abortion</name></item></legislativeSubjects></subjects>"""


class Session:
    """Has the files of the 119th Congress only."""
    def get(self, url, timeout):
        self.status_code = 200 if "/119/" in url else 404
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as file:
            if url.endswith("-hr.zip"):
                file.writestr("1.xml", XML.format(2, ""))
                file.writestr("2.xml", XML.format(1, EXTRA))
        self.content = data.getvalue()
        return self

    def raise_for_status(self):
        assert self.status_code == 200


def test_a_bill_is_read():
    assert bills.parse(XML.format(7, EXTRA).encode()) == {
        "member": "A1", "congress": 119, "type": "HR", "number": 7, "title": "An Act", "introduced": "2026-01-05",
        "topic": "Taxation", "action": "Became Public Law No: 119-1.", "actionDate": "2026-01-06", "law": True,
        "subjects": ["Abortion"]}


def test_saved_file_reads_back(tmp_path):
    content = bills.download(Session(), date(2027, 1, 5), 1, least=1)  # the new Congress has no files yet
    file = tmp_path / "bills.json"
    bills.save(file, content)
    assert json.loads(file.read_text("utf-8")) == content
    assert [b["number"] for b in bills.by_member(content)["A1"]] == [2, 1]
    assert not bills.is_due(file, date(2027, 1, 11)) and bills.is_due(file, date(2027, 1, 12))
    file.write_text('{"updated": "2027-01-05", "bills": []}')  # the earlier format
    assert bills.is_due(file, date(2027, 1, 5))


def test_a_nearly_empty_answer_is_refused():
    with pytest.raises(SourceError):
        bills.download(Session(), date(2026, 6, 1), 1)


def topics(topic, *subjects):
    return {"topic": topic, "subjects": list(subjects)}


def test_unexpected_topics_are_listed_apart():
    usual = [topics("Health", "Abortion") for _ in range(9)] + [topics("Taxation", "Income tax credits") for _ in range(9)]
    bill, untagged = topics("Taxation", "Abortion", "Income tax credits", "Utah", "Seen once"), topics(None, "Abortion")
    everything = topics("Taxation", "Abortion", *(f"Subject {n}" for n in range(100)))
    add_topics(usual + [bill, untagged, everything])
    assert bill["also"] == {"Health": ["Abortion"]}
    assert "Income tax credits" in bill["subjects"]
    assert everything["also"] == {"Health": ["Abortion"]}  # huge bills teach nothing, but are still described
    assert untagged == {"topic": None}
    assert "also" not in usual[0]
