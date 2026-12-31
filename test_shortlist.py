"""The V1 trial, plus the shortlist rules it doesn't cover. Uses made-up data only."""

import json
import sys
from datetime import date
from types import ModuleType, SimpleNamespace

import pytest

import shortlist
import v1_trial

TODAY = date(2027, 1, 3)
HOUSE = "4102 Fictional Oak Dr, Houston, TX 77084"


@pytest.fixture
def parsers(monkeypatch):
    """Let the scraper's parsers import without its browser and OCR packages."""
    for name in ("pytesseract", "pdfplumber", "playwright", "playwright.async_api"):
        monkeypatch.setitem(sys.modules, name, ModuleType(name))
    sys.modules["pytesseract"].pytesseract = SimpleNamespace(tesseract_cmd="")
    sys.modules["playwright.async_api"].async_playwright = None
    monkeypatch.delitem(sys.modules, "scrape_foreclosures", raising=False)
    import scrape_foreclosures
    yield scrape_foreclosures
    sys.modules.pop("scrape_foreclosures", None)


def filing(**changes):
    return {"instrument_number": "F-1", "name": "JANE EXAMPLE", "property_address": HOUSE,
            "sale_date": "02/02/2027", "ocr_confidence": "ocr_ok", **changes}


def screen(*filings):
    return shortlist.screen(list(filings), str(v1_trial.COUNTY_RECORDS), TODAY)


def test_ten_fictional_leads_have_no_critical_errors(parsers, capsys):
    assert v1_trial.check() == 0, capsys.readouterr().out


def test_check_catches_a_wrong_number(parsers):
    result = v1_trial.run_set("a")["A1"]
    result["numbers"][-1]["value"] += 1
    assert v1_trial.critical_errors(result, v1_trial.load_key()["A1"])


@pytest.mark.parametrize("text, name", [
    ("Deed of Trust dated June 3, 2019, executed by ROBERT SAMPLE, a single man, securing", "ROBERT SAMPLE"),
    ("Deed of Trust executed by ROBERT SAMPLE secures", "ROBERT SAMPLE"),
    ("Grantor(s): JANE EXAMPLE\n", "JANE EXAMPLE"),
])
def test_owner_name_leaves_out_the_words_before_it(parsers, text, name):
    assert parsers.parse_grantor(text) == name


@pytest.mark.parametrize("changes, decision", [
    ({}, "keep"),
    ({"sale_date": "01/03/2027"}, "skip"),
    ({"sale_date": "soon"}, "review"),
    ({"name": ""}, "review"),
    ({"property_address": ""}, "review"),
    ({"property_address": "1 Nowhere St, Houston, TX 77001"}, "review"),
    ({"ocr_confidence": "hcad_name"}, "review"),
])
def test_decisions(changes, decision):
    result = screen(filing(**changes))[0]
    assert result["decision"] == decision
    assert bool(result["numbers"]) == (decision == "keep")


def test_repeat_notice_is_skipped_and_conflicting_dates_go_to_review():
    assert [r["decision"] for r in screen(filing(), filing(instrument_number="F-2"))] == ["keep", "skip"]
    moved = screen(filing(), filing(instrument_number="F-2", sale_date="03/02/2027"))
    assert [r["decision"] for r in moved] == ["review", "review"]


def test_two_unreadable_addresses_are_not_duplicates():
    blank = screen(filing(property_address=""), filing(property_address="", instrument_number="F-2",
                                                       sale_date="03/02/2027"))
    assert all("address" in r["reason"] for r in blank)


def test_page_shows_sources_and_escapes_scanned_text():
    page = shortlist.render(screen(filing(name="<script>x</script>", document_url="javascript:x")), TODAY)
    assert "<script>" not in page and "javascript:" not in page
    assert "$147,800" in page and shortlist.HCAD in page and "Not based on comparable sales" in page
    assert "Not checked:" in page and "still owes" in page


@pytest.mark.parametrize("assisted, wrong, which, code", [
    (420, [], "b", 0), (421, [], "b", 1), (300, ["B1"], "b", 1), (300, [], "a", 1),
])
def test_result_needs_30_percent_right_answers_and_different_leads(tmp_path, monkeypatch, assisted, wrong, which, code):
    monkeypatch.setattr(v1_trial, "RESULTS", tmp_path / "r.json")
    assert v1_trial.result() == 1
    v1_trial.RESULTS.write_text(json.dumps({
        "1/manual": {"set": "a", "seconds": 600, "wrong": []},
        "1/shortlist": {"set": which, "seconds": assisted, "wrong": wrong}}))
    assert v1_trial.result() == code
