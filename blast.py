"""
SMS blast via Twilio — reads outreach_ready_june2026.csv and sends the
pre-built message in the 'message' column to the 'phone' column.

Credentials via environment variables (never hardcode):
    set TWILIO_ACCOUNT_SID=ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
    set TWILIO_AUTH_TOKEN=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
    set TWILIO_MESSAGING_SID=MGxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx

Live sends skip anyone on the do-not-contact list and anyone who already got the
same message, so an interrupted run is safe to repeat. See contact_safety.py.
"""

import os
import csv
import time
import requests

import contact_safety
from contact_safety import normalize_phone

ACCOUNT_SID           = os.getenv("TWILIO_ACCOUNT_SID",    "FILL_IN_YOUR_ACCOUNT_SID")
AUTH_TOKEN            = os.getenv("TWILIO_AUTH_TOKEN",      "FILL_IN_YOUR_AUTH_TOKEN")
MESSAGING_SERVICE_SID = os.getenv("TWILIO_MESSAGING_SID",  "FILL_IN_YOUR_MESSAGING_SID")

CSV_FILE   = r"c:\ai_real_estate_tools\outreach_ready_june2026.csv"
DELAY_SECS = 2

TEST_MODE        = True                  # ← flip to False for the real blast
TEST_PHONE       = "+15044391997"


# Twilio's code for a recipient who has replied STOP to this sender
TWILIO_UNSUBSCRIBED = 21610

TWILIO_URL = f"https://api.twilio.com/2010-04-01/Accounts/{ACCOUNT_SID}/Messages.json"


def send_sms(to: str, body: str) -> str:
    resp = requests.post(
        TWILIO_URL,
        auth=(ACCOUNT_SID, AUTH_TOKEN),
        data={"MessagingServiceSid": MESSAGING_SERVICE_SID, "To": to, "Body": body},
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()["sid"]


def send_live(phone: str, body: str) -> tuple[str, str]:
    """Send one real text. Returns (outcome, detail); outcome is sent, skipped or error."""
    if contact_safety.is_do_not_contact(phone):
        return "skipped", "on the do-not-contact list"
    if not contact_safety.claim_send(phone, body):
        return "skipped", "already sent this message"

    try:
        return "sent", f"SID={send_sms(phone, body)}"
    except requests.HTTPError as e:
        if e.response.status_code < 500:
            contact_safety.release_send(phone, body)
            if _twilio_error_code(e.response) == TWILIO_UNSUBSCRIBED:
                contact_safety.add_do_not_contact(phone, "Twilio reports this number opted out")
                return "skipped", "opted out with Twilio, added to the do-not-contact list"
            return "error", str(e)
        return "error", f"{e} (may have been sent, so it won't be retried)"
    except Exception as e:
        return "error", f"{e} (may have been sent, so it won't be retried)"


def _twilio_error_code(resp):
    try:
        return resp.json().get("code")
    except ValueError:
        return None


def main():
    with open(CSV_FILE, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    if TEST_MODE:
        rows = rows[:1]
        print(f"TEST MODE — sending 1 message to {TEST_PHONE}\n")
    else:
        print(f"Loaded {len(rows)} rows from {CSV_FILE}\n")

    sent = skipped = errors = 0

    for i, row in enumerate(rows, 1):
        phone_raw = row.get("phone", "").strip()
        body      = row.get("message", "").strip()
        name      = row.get("first_name", "").strip() or "unknown"

        if not phone_raw or not body:
            print(f"  [{i}/{len(rows)}] SKIP  — missing phone or message  ({name})")
            skipped += 1
            continue

        phone = normalize_phone(phone_raw)
        if not phone:
            print(f"  [{i}/{len(rows)}] SKIP  — bad phone '{phone_raw}'  ({name})")
            skipped += 1
            continue

        if TEST_MODE:
            try:
                outcome, detail = "sent", f"SID={send_sms(TEST_PHONE, body)}"
            except Exception as e:
                outcome, detail = "error", str(e)
        else:
            outcome, detail = send_live(phone, body)

        if outcome == "skipped":
            print(f"  [{i}/{len(rows)}] SKIP  — {detail}  {phone}  ({name})")
            skipped += 1
            continue
        if outcome == "sent":
            print(f"  [{i}/{len(rows)}] SENT  {phone}  {detail}  ({name})")
            sent += 1
        else:
            print(f"  [{i}/{len(rows)}] ERROR {phone}  ({name}): {detail}")
            errors += 1

        time.sleep(DELAY_SECS)

    print(f"\nDone. sent={sent}  skipped={skipped}  errors={errors}")


if __name__ == "__main__":
    main()
