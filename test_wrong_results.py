"""Offers, property values, address parsing and seller replies. Uses made-up data only."""

import csv
import json
import sys
from datetime import date
from types import ModuleType, SimpleNamespace

import pytest

import acquisitions_api
import deal_intelligence
import mao_tool
import offer_estimator
from hcad_lookup import lookup_values
from offer_formula import calculate_mao

HCAD_COLS = ["acct", "site_addr_1", "site_addr_2", "site_addr_3", "yr_impr", "bld_ar", "tot_mkt_val"]


@pytest.fixture
def hcad(tmp_path):
    path = tmp_path / "real_acct.txt"
    rows = [
        ["1", "4510 EXAMPLE ST", "HOUSTON", "77035", "1990", "1200", "200000"],
        ["2", "12 N SAMPLE OAKS DR", "HOUSTON", "77084", "1975", "1500", "150000"],
        ["3", "99 TWIN LN", "HOUSTON", "77001", "1980", "1000", "100000"],
        ["4", "99 TWIN LN", "KATY", "77449", "1980", "1000", "300000"],
        ["5", "7 EMPTY RD", "HOUSTON", "77002", "0", "0", "0"],
        ["6", "8 QUOTE\" ST", "HOUSTON", "77002", "0", "0", "90000"],
    ]
    path.write_text("\n".join("\t".join(r) for r in [HCAD_COLS] + rows) + "\n", encoding="latin1")
    return str(path)


# ---------------------------------------------------------------------------
# One offer formula
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("arv, repairs, offer", [(300_000, 40_000, 160_000), (185_000, 25_000, 94_500)])
def test_every_tool_gives_the_same_offer(arv, repairs, offer, tmp_path, monkeypatch):
    assert calculate_mao(arv, repairs) == pytest.approx(offer)
    assert offer_estimator.calculate_offer(arv, repairs)["offer_high"] == pytest.approx(offer)
    assert f"${offer:,.2f}" in mao_tool.mao_calculator(arv, repairs)

    monkeypatch.setattr(acquisitions_api, "DB_PATH", tmp_path / "leads.db")
    acquisitions_api.init_db()
    lead = acquisitions_api.app.test_client().post("/api/leads", json={
        "first": "J", "last": "D", "street": "1 A St", "arv": arv, "repairs": repairs}).json
    assert lead["offer"]["mao"] == pytest.approx(offer)


def test_county_data_offer_is_never_negative():
    assert deal_intelligence.estimate_offer(50_000, 1990, 3_000) == 0
    assert deal_intelligence.estimate_offer(200_000, 1990, 1_200) == pytest.approx(126_000)


# ---------------------------------------------------------------------------
# Property values for scraped leads
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("address, value", [
    ("4510 Example Street, Houston, TX 77035", 200_000),
    ("4510 EXAMPLE ST HOUSTON TX 77035", 200_000),
    ("12 North Sample Oaks Dr, Houston, TX 77084", 150_000),
    ("99 Twin Ln, Katy, TX 77449", 300_000),
    ("8 Quote St, Houston, TX 77002", 90_000),
])
def test_lookup_finds_value(hcad, address, value):
    assert lookup_values([address], hcad)[address]["assessed_value"] == value


@pytest.mark.parametrize("address", [
    "99 Twin Ln",                                # two properties, no ZIP to tell them apart
    "4510 Example St, Houston, TX 77099",        # wrong ZIP
    "4510 Example St Apt 4, Houston, TX 77035",  # one unit of a building
    "4510 Example Dr, Houston, TX 77035",        # different street
    "7 Empty Rd, Houston, TX 77002",             # no value on file
    "", "Houston TX",
])
def test_lookup_leaves_unclear_addresses_blank(hcad, address):
    assert lookup_values([address], hcad) == {}


def score_csv(tmp_path, header, row, **kwargs):
    src, out = tmp_path / "in.csv", tmp_path / "out.csv"
    with open(src, "w", newline="") as f:
        csv.writer(f).writerows([header, row])
    scored = deal_intelligence.process_csv(str(src), str(out), skip_trace_csv=None,
                                           run_date=date(2026, 6, 1), **kwargs)
    with open(out, newline="") as f:
        return scored[0], next(csv.DictReader(f)), str(out)


def test_scraped_lead_ranks_with_hcad_value(tmp_path, hcad):
    header = ["name", "property_address", "sale_date", "phone"]
    row = ["JANE DOE", "4510 Example St, Houston, TX 77035", "06/02/2026", "7135551234"]
    assert score_csv(tmp_path, header, row)[0]["lead_score"] == "cold"
    scored, _, _ = score_csv(tmp_path, header, row, hcad_path=hcad)
    assert scored["lead_score"] == "warm"
    assert any("from HCAD: $200,000" in n for n in scored["notes"])


def test_csv_value_wins_over_hcad(tmp_path, hcad):
    scored, _, _ = score_csv(tmp_path, ["property_address", "assessed_value"],
                             ["4510 Example St, Houston, TX 77035", "175000"], hcad_path=hcad)
    assert scored["assessed_value"] == 175_000


def test_csv_header_spaces_and_own_notes_survive(tmp_path):
    _, out, path = score_csv(tmp_path, ["name", " property_address", "phone ", "notes"],
                             ["JANE", "1 A St", "7135551234", "met at church"])
    assert out["property_address"] == "1 A St" and out["phone"] == "7135551234"
    assert out["notes"].startswith("met at church")
    with open(path) as f:
        header = f.readline().strip().split(",")
    assert len(header) == len(set(header))


# ---------------------------------------------------------------------------
# Scraper address parsing
# ---------------------------------------------------------------------------

@pytest.fixture
def parse_address(monkeypatch):
    """Import the scraper without its browser and OCR packages."""
    for name in ("pytesseract", "pdfplumber", "playwright", "playwright.async_api"):
        monkeypatch.setitem(sys.modules, name, ModuleType(name))
    sys.modules["pytesseract"].pytesseract = SimpleNamespace(tesseract_cmd="")
    sys.modules["playwright.async_api"].async_playwright = None
    monkeypatch.delitem(sys.modules, "scrape_foreclosures", raising=False)
    import scrape_foreclosures
    monkeypatch.delitem(sys.modules, "scrape_foreclosures")
    return scrape_foreclosures.parse_address


HOUSE = "4510 Example St, Houston, TX 77035"


@pytest.mark.parametrize("text, expected", [
    (HOUSE, HOUSE),
    (f"Property Address: {HOUSE}", HOUSE),
    (f"Mortgage Servicer: 1600 Lender Road, Dallas, TX 75001. Property Address: {HOUSE}", HOUSE),
    (f"Mortgagee: Big Bank, 900 Tower St, Houston, TX 77002\nThe property is commonly known as {HOUSE}", HOUSE),
    (f"Substitute Trustee: 900 Tower St, Houston, TX 77002\n\n{'x ' * 80}\n{HOUSE}", HOUSE),
    (f"Deed of Trust dated June 3, 2019 and secured by {HOUSE}", HOUSE),
    ("12345 FM 1960 Rd, Houston, TX 77065", "12345 FM 1960 Rd, Houston, TX 77065"),
    ("Mortgage Servicer: 1600 Lender Road, Dallas, TX 75001", ""),
    ("Return to: 900 Tower St, Houston, TX 77002", ""),
    ("Sale at 9401 Knight Rd, Houston, TX 77045", ""),
])
def test_parse_address(parse_address, text, expected):
    assert parse_address(text) == expected


# ---------------------------------------------------------------------------
# Seller replies
# ---------------------------------------------------------------------------

@pytest.fixture
def reply(tmp_path, monkeypatch):
    """Post one seller reply, with Claude's extraction answer given as a dict."""
    monkeypatch.setattr(acquisitions_api, "DB_PATH", tmp_path / "leads.db")
    acquisitions_api.init_db()
    client = acquisitions_api.app.test_client()
    lead = client.post("/api/leads", json={"first": "J", "last": "D", "street": "1 A St"}).json

    def send(extraction):
        def create(system, **kwargs):
            text = json.dumps(extraction) if system == acquisitions_api.EXTRACT_SYSTEM else "Next question?"
            return SimpleNamespace(content=[SimpleNamespace(text=text)])
        monkeypatch.setattr(acquisitions_api, "anthropic", SimpleNamespace(
            Anthropic=lambda **kw: SimpleNamespace(messages=SimpleNamespace(create=create))))
        resp = client.post(f"/api/leads/{lead['id']}/reply", json={"text": "a real answer"})
        assert resp.status_code == 200
        return resp.json["lead"]
    return send


@pytest.mark.parametrize("scores", [
    {"interest": None}, {"interest": "high"}, None, [], {"made_up": 50},
])
def test_reply_survives_bad_scores(reply, scores):
    lead = reply({"field_updates": {"interest": "Open"}, "score_updates": scores, "next_field": "motivation"})
    assert lead["convo"][0]["text"] == "a real answer"
    assert lead["qual"] == {"interest": "Open"}
    assert lead["score"] == 0


def test_scores_are_capped(reply):
    assert reply({"score_updates": {"interest": 90, "price": 8}, "next_field": "motivation"})["score"] == 28


def test_conversation_does_not_end_with_questions_left(reply):
    lead = reply({"field_updates": {"interest": "Open", "motivation": ""}, "next_field": "done"})
    assert not lead["done"]
    assert lead["timeline"][-1]["t"] == "AI asked: motivation"


def test_conversation_ends_when_everything_is_answered(reply):
    everything = {f: "x" for f in acquisitions_api.QUAL_FIELD_ORDER}
    assert reply({"field_updates": everything, "next_field": "callback"})["done"]
