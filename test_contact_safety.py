"""Opt-outs, the do-not-contact list, and who can reach each server. Sends nothing."""

import base64
import csv
import hashlib
import hmac
import json
from datetime import date
from types import SimpleNamespace

import pytest
import requests

import acquisitions_api
import blast
import contact_safety as cs
import responder
from deal_intelligence import process_csv, score_lead

PHONE = "+17135551234"


# ---------------------------------------------------------------------------
# Wording
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "STOP", "Stop.", "STOP please", "please stop", "STOP texting me", "unsubscribe",
    "Don't call me", "don\u2019t contact me", "Don\u2019t text me again", "do not call",
    "take me off your list", "remove my number", "opt out", "I want to opt-out",
    "leave me alone", "lose my number", "no more texts", "quit messaging me", "CANCEL",
    "no me llames",
])
def test_opt_out_wording(text):
    assert cs.is_opt_out(text)


@pytest.mark.parametrize("text", [
    "", None, "yes call me", "how much are you offering", "stop by the house tomorrow",
    "you can stop over anytime", "it'll take me a week to decide", "I end my lease in May",
    "we had to cancel the listing", "not interested", "it's near the bus stop",
    "you never contacted my brother",
])
def test_not_opt_out_wording(text):
    assert not cs.is_opt_out(text)


@pytest.mark.parametrize("reply", ["STOP please", "Don't call me", "unsubscribe", "wrong number"])
def test_scorer_never_recommends_contact_after_opt_out(reply):
    r = score_lead("1 A ST HOUSTON TX 77003", "JANE DOE", "2026-06-05", PHONE, 200000, 1990, 1200, reply)
    assert r["lead_score"] == "dead"
    assert r["recommended_next_action"].startswith("Do not contact")


@pytest.mark.parametrize("reply, score", [
    ("not sure", "warm"), ("no", "cold"), ("I'm not selling", "cold"),
    ("not interested. how much do you people make", "cold"),
])
def test_scorer_does_not_call_lukewarm_replies_hot(reply, score):
    r = score_lead("1 A ST HOUSTON TX 77050", "JANE DOE", "2026-06-05", PHONE,
                   200000, 1990, 1200, reply, date(2026, 6, 1))
    assert r["lead_score"] == score


def test_declined_lead_stays_cold_in_priority_zip():
    r = score_lead("1 A ST HOUSTON TX 77003", "JANE DOE", "", PHONE, 200000, 1990, 1200, "no thanks")
    assert r["lead_score"] == "cold"


def test_batch_scoring_uses_do_not_contact_list(tmp_path):
    cs.add_do_not_contact("713-555-1234")
    path = tmp_path / "leads.csv"
    path.write_text(f"name,property_address,phone,assessed_value\nJANE,1 A ST,{PHONE},200000\n")
    assert process_csv(str(path), skip_trace_csv=None)[0]["lead_score"] == "dead"


# ---------------------------------------------------------------------------
# List
# ---------------------------------------------------------------------------

def test_list_matches_any_phone_format():
    assert cs.add_do_not_contact("(713) 555-1234")
    assert all(cs.is_do_not_contact(p) for p in (PHONE, "7135551234", "1-713-555-1234"))
    assert cs.remove_do_not_contact(PHONE)
    assert not cs.is_do_not_contact(PHONE)


@pytest.mark.parametrize("phone", ["", None, "12345", "(713) 555-0100"])
def test_unusable_numbers_are_not_listed(phone):
    assert not cs.add_do_not_contact(phone)
    assert not cs.is_do_not_contact(phone)


# ---------------------------------------------------------------------------
# blast.py
# ---------------------------------------------------------------------------

class FakeTwilio:
    def __init__(self, status=201, code=None, exc=None):
        self.status, self.code, self.exc, self.sent = status, code, exc, []

    def __call__(self, url, data=None, **kwargs):
        self.sent.append(data["To"])
        if self.exc:
            raise self.exc
        resp = requests.Response()
        resp.status_code = self.status
        resp._content = json.dumps({"sid": "SM1", "code": self.code}).encode()
        return resp


@pytest.fixture
def run_blast(tmp_path, monkeypatch):
    path = tmp_path / "outreach.csv"
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerows([["phone", "message"], ["7135551234", "Hi A"], ["7135555678", "Hi B"]])
    monkeypatch.setattr(blast, "CSV_FILE", str(path))
    monkeypatch.setattr(blast, "DELAY_SECS", 0)
    monkeypatch.setattr(blast, "TEST_MODE", False)

    def run(twilio):
        monkeypatch.setattr(blast.requests, "post", twilio)
        blast.main()
        return twilio.sent
    return run


def test_blast_skips_do_not_contact(run_blast):
    cs.add_do_not_contact(PHONE)
    assert run_blast(FakeTwilio()) == ["+17135555678"]


def test_blast_rerun_sends_nothing_twice(run_blast):
    assert len(run_blast(FakeTwilio())) == 2
    assert run_blast(FakeTwilio()) == []


def test_blast_does_not_retry_after_timeout(run_blast):
    run_blast(FakeTwilio(exc=requests.Timeout("timed out")))
    assert run_blast(FakeTwilio()) == []


def test_blast_retries_after_rejection(run_blast):
    run_blast(FakeTwilio(status=401))
    assert len(run_blast(FakeTwilio())) == 2


def test_blast_learns_opt_outs_from_twilio(run_blast):
    run_blast(FakeTwilio(status=400, code=21610))
    assert cs.is_do_not_contact(PHONE)
    assert run_blast(FakeTwilio()) == []


def test_blast_test_mode_sends_only_to_you(run_blast, monkeypatch):
    monkeypatch.setattr(blast, "TEST_MODE", True)
    assert run_blast(FakeTwilio()) == [blast.TEST_PHONE]
    monkeypatch.setattr(blast, "TEST_MODE", False)
    assert len(run_blast(FakeTwilio())) == 2


# ---------------------------------------------------------------------------
# responder.py
# ---------------------------------------------------------------------------

TOKEN = "test-token"


def fake_claude(answer):
    """answer is Claude's text, or an exception to raise."""
    def create(**kwargs):
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(content=[SimpleNamespace(text=answer)])
    return SimpleNamespace(Anthropic=lambda **kw: SimpleNamespace(messages=SimpleNamespace(create=create)))


def sign(url, form, token=TOKEN):
    """Twilio's published algorithm, written out so the library isn't testing itself."""
    payload = url + "".join(k + form[k] for k in sorted(form))
    return base64.b64encode(hmac.new(token.encode(), payload.encode(), hashlib.sha1).digest()).decode()


@pytest.fixture
def text_in(monkeypatch):
    alerts = []
    monkeypatch.setattr(responder, "TWILIO_AUTH_TOKEN", TOKEN)
    monkeypatch.setattr(responder, "_alert", alerts.append)

    def send(body, claude):
        monkeypatch.setattr(responder, "anthropic", fake_claude(claude))
        form = {"From": PHONE, "Body": body}
        # What ngrok forwards: plain http, with the public scheme in a header
        resp = responder.app.test_client().post(
            "/sms", data=form, base_url="http://abc.ngrok-free.app",
            headers={"X-Forwarded-Proto": "https",
                     "X-Twilio-Signature": sign("https://abc.ngrok-free.app/sms", form)})
        assert resp.status_code == 200
        return resp.data.decode(), alerts
    return send


def answer(label, reply="Sounds good"):
    return json.dumps({"label": label, "confidence": 0.9, "suggested_reply": reply})


def test_responder_rejects_unsigned_and_badly_signed(monkeypatch):
    monkeypatch.setattr(responder, "TWILIO_AUTH_TOKEN", TOKEN)
    form = {"From": PHONE, "Body": "STOP"}
    client = responder.app.test_client()
    assert client.post("/sms", data=form).status_code == 403
    bad = {"X-Twilio-Signature": sign("http://localhost/sms", form, "wrong-token")}
    assert client.post("/sms", data=form, headers=bad).status_code == 403
    assert not cs.is_do_not_contact(PHONE)


def test_responder_rejects_everything_without_a_token(monkeypatch):
    monkeypatch.setattr(responder, "TWILIO_AUTH_TOKEN", "")
    form = {"From": PHONE, "Body": "hi"}
    headers = {"X-Twilio-Signature": sign("http://localhost/sms", form, "")}
    assert responder.app.test_client().post("/sms", data=form, headers=headers).status_code == 403


def test_responder_opt_out_works_without_claude(text_in):
    xml, alerts = text_in("STOP texting me", RuntimeError("Claude is down"))
    assert "<Message>" not in xml
    assert cs.is_do_not_contact(PHONE)
    assert "DO NOT CONTACT" in alerts[0]


def test_responder_sends_nothing_when_claude_fails(text_in):
    for broken in (RuntimeError("Claude is down"), "sorry, no JSON", answer("SOMETHING_ELSE")):
        xml, alerts = text_in("what is this about", broken)
        assert "<Message>" not in xml
        assert "NEEDS YOUR REVIEW" in alerts[-1]


def test_responder_reads_fenced_json(text_in):
    xml, alerts = text_in("yes call me", f"```json\n{answer('INTERESTED')}\n```")
    assert "<Message>Sounds good</Message>" in xml
    assert "HOT LEAD" in alerts[0]


@pytest.mark.parametrize("label", ["DO_NOT_CONTACT", "WRONG_NUMBER"])
def test_responder_lists_what_claude_flags(text_in, label):
    text_in("some reply the rules miss", answer(label))
    assert cs.is_do_not_contact(PHONE)


def test_responder_never_answers_a_listed_number(text_in):
    cs.add_do_not_contact(PHONE)
    xml, alerts = text_in("hello?", answer("INTERESTED"))
    assert "<Message>" not in xml
    assert "texted again" in alerts[0]


def test_telegram_retries_without_markdown(monkeypatch):
    calls = []

    def post(url, data=None, **kwargs):
        calls.append(data)
        resp = requests.Response()
        resp.status_code = 400 if "parse_mode" in data else 200
        return resp
    monkeypatch.setattr(responder, "TELEGRAM_TOKEN", "t")
    monkeypatch.setattr(responder, "TELEGRAM_CHAT_ID", "c")
    monkeypatch.setattr(responder.requests, "post", post)
    responder._send_telegram("call me_now")
    assert len(calls) == 2 and "parse_mode" not in calls[1]


# ---------------------------------------------------------------------------
# acquisitions_api.py
# ---------------------------------------------------------------------------

@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(acquisitions_api, "DB_PATH", tmp_path / "leads.db")
    monkeypatch.setattr(acquisitions_api, "anthropic", fake_claude(RuntimeError("Claude is down")))
    acquisitions_api.init_db()
    return acquisitions_api.app.test_client()


def add_lead(api, start_ai=True, phone="713-555-1234"):
    return api.post("/api/leads", json={
        "first": "Jane", "last": "Doe", "street": "1 A St", "phone": phone, "start_ai": start_ai,
    }).json


def pending_outbound(api):
    return [m for m in api.get("/api/queue").json if m["direction"] == "outbound"]


@pytest.mark.parametrize("phone", ["713-555-1234", ""])
def test_api_opt_out_ends_conversation(api, phone):
    lead = add_lead(api, phone=phone)
    r = api.post(f"/api/leads/{lead['id']}/reply", json={"text": "STOP please"}).json
    assert r["lead"]["done"] and r["lead"]["status"] == "Not Interested"
    assert r["lead"]["convo"][-1]["who"] == "seller"
    assert "Do not contact" in r["warning"]
    assert pending_outbound(api) == []
    assert cs.is_do_not_contact(phone) == bool(phone)


def test_api_saves_reply_but_asks_nothing_when_claude_fails(api):
    lead = add_lead(api, start_ai=False)
    r = api.post(f"/api/leads/{lead['id']}/reply", json={"text": "it was my mom's house"}).json
    assert r["lead"]["convo"][-1]["text"] == "it was my mom's house"
    assert not r["lead"]["done"] and r["warning"]
    assert pending_outbound(api) == []


def test_api_hides_queued_text_after_opt_out_elsewhere(api):
    add_lead(api)
    assert len(pending_outbound(api)) == 1
    cs.add_do_not_contact(PHONE)
    assert pending_outbound(api) == []


def test_api_creates_no_opening_text_for_listed_number(api):
    cs.add_do_not_contact(PHONE)
    lead = add_lead(api)
    assert lead["convo"] == [] and lead["status"] == "Not Interested"
    assert pending_outbound(api) == []


def test_api_is_closed_to_other_websites(api):
    r = api.get("/api/leads", headers={"Origin": "https://evil.example"})
    assert "Access-Control-Allow-Origin" not in r.headers
    assert api.get("/api/leads", base_url="http://evil.example:5001").status_code == 403
    assert api.get("/api/leads", base_url="http://127.0.0.1:5001").status_code == 200
