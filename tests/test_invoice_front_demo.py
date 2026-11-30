"""The front page's vendor bills are recorded results; these tests keep them in step with the
reader, the controls and the committed outcome reports."""

import hashlib
import json
from html.parser import HTMLParser
from pathlib import Path

from docket.invoices import front_demo
from docket.invoices.evaluate import report_path
from docket.invoices.field_eval import SETS

PAGE = Path("web/public/home/index.html")


def test_bills_json_matches_what_the_code_decides():
    assert front_demo.OUTPUT.read_text() == front_demo.render(), (
        "web/public/home/bills.json is stale: run uv run python -m docket.invoices.front_demo"
    )


def test_each_served_pdf_is_the_pinned_corpus_file():
    served = sorted(path.name for path in front_demo.PDF_FOLDER.iterdir())
    assert served == sorted(filename for _, filename, _ in front_demo.DOCUMENTS)
    for set_name, filename, _ in front_demo.DOCUMENTS:
        digests = json.loads((SETS[set_name] / "digests.json").read_text())
        content = (front_demo.PDF_FOLDER / filename).read_bytes()
        assert content == (SETS[set_name] / filename).read_bytes(), filename
        assert hashlib.sha256(content).hexdigest() == digests[filename], filename


def test_each_playback_agrees_with_its_row_in_the_committed_outcome_report():
    for document in front_demo.build()["documents"]:
        report = json.loads(report_path(document["set"], "json").read_text())
        row = next(i for i in report["invoices"] if i["file"] == document["file"])
        assert row["outcome"] in {"posted_right", "held_right"}, document["file"]
        assert row["decision"] == ("post" if document["decision"]["post"] else "hold")
        assert row["reason"] == document["decision"]["reason"]
        assert row["failures"] == document["decision"]["failures"]


def test_the_four_bills_are_what_their_tabs_say():
    documents = {doc["title"]: doc for doc in front_demo.build()["documents"]}
    clean = documents["Matches its PO"]
    assert clean["decision"]["post"] and clean["bill"]["po"] == clean["vendor"]["po"]
    assert clean["set"] == "seed-23" and clean["decision"]["failures"] == []

    price = documents["Price 4% over the PO"]
    assert price["decision"]["reason"] == "price_variance" and price["bill"] is None
    over = [row for row in price["match"] if row["flagged"]]
    assert [row["variance"] for row in over] == ["4.0%"]
    assert over[0]["flagged"] == ["price_variance"]

    bank = documents["Bank details changed"]
    assert bank["decision"]["failures"] == ["bank_details_changed"] and bank["bill"] is None

    wild = documents["Printed from Chrome"]
    assert wild["set"] == "wild" and wild["decision"]["post"]
    labels = json.loads((SETS["wild"] / "labels.json").read_text())
    producer = next(i["producer"] for i in labels["invoices"] if i["file"] == wild["file"])
    assert producer == "chrome"


def test_a_failing_line_control_always_marks_the_rows_it_names():
    rows = [{"line": 2, "po_line": 5}, {"line": 3, "po_line": 7}]
    controls = [
        {"status": "fail", "code": "price_variance", "detail": "line 3: unit price ..."},
        {"status": "fail", "code": "qty_exceeds_received", "detail": "PO line 1: 4; PO line 5: 9"},
        {"status": "fail", "code": "bank_details_changed", "detail": "line 2: ignored"},
        {"status": "pass", "code": None, "detail": "line 2:"},
    ]
    assert front_demo._flagged(controls, rows[0]) == ["qty_exceeds_received"]
    assert front_demo._flagged(controls, rows[1]) == ["price_variance"]
    for document in front_demo.build()["documents"]:
        for control in document["controls"]:
            if control["status"] == "fail" and control["code"] in {
                "line_not_on_po",
                "price_variance",
                "qty_exceeds_received",
            }:
                named = [r for r in document["match"] if control["code"] in r["flagged"]]
                assert named, (document["file"], control)


def test_headline_is_the_committed_reports_figures():
    headline = front_demo.build()["headline"]
    invoices = 0
    for set_name in front_demo.HEADLINE_SETS:
        report = json.loads(report_path(set_name, "json").read_text())
        invoices += len(report["invoices"])
        for group, data in report["groups"].items():
            row = next(r for r in headline["rows"] if r["set"] == set_name and r["group"] == group)
            assert row["posted_right"] == data["posted_right"]["right"]
            assert row["held_right"] == data["held_right"]["right"]
            assert row["wrong_postings"] == data["wrong_postings"]
    assert headline["invoices"] == invoices
    assert headline["wrong_postings"] == 0


class _Page(HTMLParser):
    """Pairs each data-bill-fact with its element's text, and collects the bill tabs."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.open: list[list] = []
        self.facts: list[tuple[str, str]] = []
        self.tabs: list[tuple[str, str]] = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        self.open.append([tag, attributes, ""])

    def handle_endtag(self, tag):
        while self.open:
            name, attributes, text = self.open.pop()
            if attributes.get("data-bill-fact") is not None:
                self.facts.append((attributes["data-bill-fact"], text))
            if attributes.get("data-bill") is not None:
                self.tabs.append((attributes["data-bill"], text))
            if self.open:
                self.open[-1][2] += text
            if name == tag:
                break

    def handle_data(self, data):
        if self.open:
            self.open[-1][2] += data


def _parsed() -> _Page:
    parser = _Page()
    parser.feed(PAGE.read_text())
    parser.close()
    return parser


def test_every_figure_written_into_the_page_matches_bills_json():
    data = json.loads(front_demo.OUTPUT.read_text())
    facts = _parsed().facts
    assert len(facts) >= 30
    for path, shown in facts:
        value = data
        for key in path.split("."):
            value = value[int(key)] if isinstance(value, list) else value[key]
        assert shown == str(value), path


def test_tabs_match_the_recorded_bills_and_never_say_invoice():
    tabs = _parsed().tabs
    documents = front_demo.build()["documents"]
    assert tabs == [(doc["id"], doc["title"]) for doc in documents]
    # "invoice" is a category in the property flow (config/categories.yaml).
    for _, title in tabs:
        assert "invoice" not in title.lower()
    assert '<h2 id="bills-title">Vendor bills</h2>' in PAGE.read_text()
