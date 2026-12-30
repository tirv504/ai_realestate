"""
Twilio SMS webhook -> Claude AI -> reply to seller.

Labels:
  INTERESTED      -- any openness to selling; alert + auto-reply
  MAYBE           -- soft interest / on the fence; auto-reply only
  NOT_INTERESTED  -- clear decline; polite goodbye reply
  DO_NOT_CONTACT  -- hostile / explicit opt-out; alert only, no reply
  WRONG_NUMBER    -- not the intended recipient; brief apology reply

DO_NOT_CONTACT and WRONG_NUMBER senders go on the shared do-not-contact list
(contact_safety.py). Clear opt-outs are caught before Claude is called. If
Claude can't classify a reply, nothing is sent and you get an alert instead.

Setup:
  1. Set environment variables:
       ANTHROPIC_API_KEY   -- your Anthropic key
       TWILIO_AUTH_TOKEN   -- used to check that requests really come from Twilio
       TELEGRAM_TOKEN      -- bot token from @BotFather
       TELEGRAM_CHAT_ID    -- your chat ID (see getUpdates)
  2. Run:  python responder.py
  3. Expose: ngrok http 5000
  4. Twilio -> your number -> Messaging -> Webhook: https://<ngrok>/sms
     If valid texts are rejected with 403, set TWILIO_WEBHOOK_URL to that exact URL.
"""

import json
import os
import csv
import threading
import requests
from flask import Flask, request
import anthropic
from twilio.request_validator import RequestValidator
from werkzeug.middleware.proxy_fix import ProxyFix

import contact_safety

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_WEBHOOK_URL = os.getenv("TWILIO_WEBHOOK_URL", "")
TELEGRAM_TOKEN    = os.getenv("TELEGRAM_TOKEN", "")
TELEGRAM_CHAT_ID  = os.getenv("TELEGRAM_CHAT_ID", "")

CSV_FILE = r"c:\ai_real_estate_tools\outreach_ready_june2026.csv"

VALID_LABELS    = {"INTERESTED", "MAYBE", "NOT_INTERESTED", "DO_NOT_CONTACT", "WRONG_NUMBER"}
SEND_REPLY_FOR  = {"INTERESTED", "MAYBE", "NOT_INTERESTED", "WRONG_NUMBER"}
STOP_CONTACT_FOR = {"DO_NOT_CONTACT", "WRONG_NUMBER"}

app = Flask(__name__)
# Twilio signs the public https URL, but ngrok forwards to us over http
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=0, x_proto=1)


# ---------------------------------------------------------------------------
# Lead lookup
# ---------------------------------------------------------------------------

def _normalize(raw: str) -> str:
    digits = "".join(c for c in str(raw) if c.isdigit())
    if len(digits) == 10:
        return f"+1{digits}"
    if len(digits) == 11 and digits.startswith("1"):
        return f"+{digits}"
    return raw if str(raw).startswith("+") else ""


def _load_leads(path: str) -> dict:
    leads = {}
    try:
        with open(path, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                phone = _normalize(row.get("phone", ""))
                if phone:
                    leads[phone] = {
                        "first_name": row.get("first_name", "").strip(),
                        "street":     row.get("street", "").strip(),
                    }
    except FileNotFoundError:
        print(f"[WARN] CSV not found: {path}")
    return leads


LEADS = _load_leads(CSV_FILE)
print(f"[INFO] Loaded {len(LEADS)} leads from CSV")


# ---------------------------------------------------------------------------
# Claude -- 5-label classifier, JSON output
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """\
You handle incoming SMS replies for a real estate company that sent outreach about cash offers.

Classify the message into exactly one label and suggest a short, natural reply.

LABELS:
  INTERESTED      -- any openness: asks price, wants more info, says yes/maybe, asks to call
  MAYBE           -- soft / on the fence: "depends", "not sure yet", "possibly", "what would you offer"
  NOT_INTERESTED  -- clear decline: "no thanks", "not selling", "not interested", "pass"
  DO_NOT_CONTACT  -- hostile, angry, or explicit opt-out: "stop texting", "remove me now", threats, profanity-laced refusals
  WRONG_NUMBER    -- wrong person: "wrong number", "I don't own property", "not [name]"

Return ONLY valid JSON with exactly these three keys — no markdown, no explanation:
{
  "label": "<one of the five labels above>",
  "confidence": <float 0.0–1.0>,
  "suggested_reply": "<under 160 chars; warm and direct — avoid robotic phrases like 'Certainly!' or 'I understand your concern'. Write like a real person.>"
}

Reply tone guidelines:
  INTERESTED      -- warm, ask when they're free for a quick call this week
  MAYBE           -- light and low-pressure, one short question to keep it moving
  NOT_INTERESTED  -- brief, gracious, no pushback ("Got it, thanks for letting me know. Best of luck!")
  DO_NOT_CONTACT  -- return the string "NONE" as suggested_reply; we will not reply to this contact
  WRONG_NUMBER    -- short apology, confirm they won't hear from us again"""


def _parse_classification(raw: str) -> dict:
    """Parse Claude's JSON answer. Raises ValueError if it can't be used."""
    # Claude sometimes wraps the JSON in a ```json fence or adds a sentence around it
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end < start:
        raise ValueError(f"no JSON in Claude's answer: {raw!r}")
    data  = json.loads(raw[start:end + 1])
    label = str(data.get("label", "")).upper()
    if label not in VALID_LABELS:
        raise ValueError(f"unknown label in Claude's answer: {raw!r}")
    try:
        confidence = max(0.0, min(1.0, float(data.get("confidence", 0.5))))
    except (TypeError, ValueError):
        confidence = 0.5
    return {
        "label":           label,
        "confidence":      confidence,
        "suggested_reply": str(data.get("suggested_reply") or "").strip(),
    }


def _call_claude(seller_message: str) -> dict:
    """Returns dict with keys: label, confidence, suggested_reply."""
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    resp   = client.messages.create(
        model     ="claude-sonnet-4-6",
        max_tokens=300,
        system    =SYSTEM_PROMPT,
        messages  =[{"role": "user", "content": seller_message}],
    )
    return _parse_classification(resp.content[0].text)


# ---------------------------------------------------------------------------
# Telegram alerts
# ---------------------------------------------------------------------------

def _send_telegram(text: str) -> None:
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        print(f"[TELEGRAM NOT CONFIGURED]\n{text}")
        return
    url  = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    data = {"chat_id": TELEGRAM_CHAT_ID, "text": text}
    resp = requests.post(url, data={**data, "parse_mode": "Markdown"}, timeout=10)
    if resp.status_code == 400:
        # A stray * or _ in the seller's text makes Telegram reject the Markdown
        resp = requests.post(url, data=data, timeout=10)
    if not resp.ok:
        print(f"[TELEGRAM ERR] {resp.status_code} {resp.text}")


def _build_interested_alert(sender: str, message: str, confidence: float) -> str:
    lead   = LEADS.get(sender, {})
    name   = lead.get("first_name") or "Unknown"
    street = lead.get("street")    or "Unknown address"
    return "\n".join([
        "*HOT LEAD — SELLER INTERESTED*",
        "",
        f"*Name:*       {name}",
        f"*Phone:*      {sender}",
        f"*Property:*   {street}, Houston TX",
        f"*Confidence:* {confidence:.0%}",
        "",
        f'*Said:* "{message[:200]}"',
        "",
        "*Next step — grab HCAD value, then run:*",
        f'`python offer_estimator.py "{street}, HOUSTON TX" --arv [VALUE] --repairs 25000`',
        "https://search.hcad.org/",
    ])


def _build_dnc_alert(sender: str, message: str) -> str:
    lead   = LEADS.get(sender, {})
    name   = lead.get("first_name") or "Unknown"
    street = lead.get("street")    or "Unknown address"
    return "\n".join([
        "*DO NOT CONTACT — Remove from list*",
        "",
        f"*Name:*     {name}",
        f"*Phone:*    {sender}",
        f"*Property:* {street}",
        "",
        f'*Said:* "{message[:200]}"',
        "",
        "Added to the do-not-contact list. If this is a mistake, run:",
        f'`python contact_safety.py remove "{sender}"`',
    ])


def _build_review_alert(sender: str, message: str, reason: str) -> str:
    lead   = LEADS.get(sender, {})
    name   = lead.get("first_name") or "Unknown"
    street = lead.get("street")    or "Unknown address"
    return "\n".join([
        "*REPLY NEEDS YOUR REVIEW — nothing was sent back*",
        "",
        f"*Name:*     {name}",
        f"*Phone:*    {sender}",
        f"*Property:* {street}",
        f"*Why:*      {reason}",
        "",
        f'*Said:* "{message[:200]}"',
    ])


def _alert(text: str) -> None:
    """Send a Telegram alert without holding up the reply to Twilio."""
    def run():
        try:
            _send_telegram(text)
        except Exception as e:
            print(f"[ERR] Telegram notification failed: {e}")

    threading.Thread(target=run, daemon=True).start()


# ---------------------------------------------------------------------------
# Flask webhook
# ---------------------------------------------------------------------------

def _is_from_twilio() -> bool:
    if not TWILIO_AUTH_TOKEN:
        print("[ERR] TWILIO_AUTH_TOKEN is not set, so requests can't be verified")
        return False
    return RequestValidator(TWILIO_AUTH_TOKEN).validate(
        TWILIO_WEBHOOK_URL or request.url,
        request.form,
        request.headers.get("X-Twilio-Signature", ""),
    )


def _twiml(reply: str = ""):
    safe = reply.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    body = f"<Message>{safe}</Message>" if safe else ""
    return (
        f"<?xml version='1.0' encoding='UTF-8'?><Response>{body}</Response>",
        200,
        {"Content-Type": "text/xml"},
    )


@app.route("/sms", methods=["POST"])
def sms_reply():
    if not _is_from_twilio():
        print("[WARN] Rejected a request to /sms that Twilio didn't sign")
        return "Forbidden", 403

    sender = request.form.get("From", "unknown")
    body   = request.form.get("Body", "").strip()

    print(f"\n[IN]  {sender}: {body!r}")

    if contact_safety.is_opt_out(body):
        contact_safety.add_do_not_contact(sender, f"replied: {body}")
        print(f"[OUT] {sender}: <no reply sent — opted out>")
        _alert(_build_dnc_alert(sender, body))
        return _twiml()

    if contact_safety.is_do_not_contact(sender):
        print(f"[OUT] {sender}: <no reply sent — on the do-not-contact list>")
        _alert(_build_review_alert(sender, body, "On your do-not-contact list, but texted again"))
        return _twiml()

    try:
        result = _call_claude(body)
    except Exception as e:
        print(f"[ERR] Could not classify reply: {e}")
        _alert(_build_review_alert(sender, body, "Claude could not classify this reply"))
        return _twiml()

    label      = result["label"]
    confidence = result["confidence"]
    reply      = result["suggested_reply"]

    print(f"[CLS] {label} ({confidence:.0%})")

    if label in STOP_CONTACT_FOR:
        contact_safety.add_do_not_contact(sender, f"{label}: {body}")

    if label == "INTERESTED":
        _alert(_build_interested_alert(sender, body, confidence))
    elif label == "DO_NOT_CONTACT":
        _alert(_build_dnc_alert(sender, body))

    # Only send SMS reply for certain labels, and only if reply isn't "NONE"
    if label in SEND_REPLY_FOR and reply.upper() != "NONE" and reply:
        print(f"[OUT] {sender}: {reply!r}")
        return _twiml(reply)

    print(f"[OUT] {sender}: <no reply sent — label={label}>")
    return _twiml()


if __name__ == "__main__":
    if not TWILIO_AUTH_TOKEN:
        raise SystemExit("Set TWILIO_AUTH_TOKEN first. Without it every incoming text is rejected.")
    app.run(port=5000)
