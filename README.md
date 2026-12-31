# LTI Property Advisors — AI Real Estate Tools

> An end-to-end Python + AI stack for sourcing, contacting, and qualifying motivated seller leads in Houston, Texas. Built for real estate wholesalers who want to move faster than everyone else.

---

## System Overview

```
Harris County Clerk                   Seller's Phone
       │                                    │
       ▼                                    ▼
scrape_foreclosures.py          ┌─────────────────────┐
  • Playwright browser           │  AI Acquisitions    │
  • FRCL filing scrape           │  Assistant          │
  • PDF download + OCR           │  lti_acquisitions   │
  • Name + address extract       │  .html (React UI)   │
  • CSV export                   │  acquisitions_api.py│
       │                         │  • SQLite leads DB  │
       ▼                         │  • Claude AI convo  │
BatchSkipTracing.com             │  • Qual scoring     │
  (upload CSV, get phones)       │  • Message queue    │
       │                         └─────────────────────┘
       ▼                                    │
  blast.py                        responder.py (Flask)
  • Twilio SMS blast               • Twilio SMS webhook
  • Personalized per lead          • Claude classifies reply
  • TEST_MODE safety flag          • Auto-responds to seller
       │                           • Telegram alert if HOT
       ▼
deal_intelligence.py
  • Rule-based lead scoring
  • Hot / warm / cold / dead
  • Skip trace queue output
  • Batch CSV or single record
```

---

## Modules

### `lti_acquisitions.html` + `acquisitions_api.py` — AI Acquisitions Assistant

The core operator tool. A local web app where you manage seller leads, run AI-driven SMS qualification conversations, and track motivation scores and property data.

**What it does:**
- Add leads from any source (pre-foreclosure, absentee, inherited, tax-delinquent)
- `start_ai=true` generates a natural opening SMS via Claude
- Each seller reply is processed by Claude to extract qualification fields and update the motivation score
- Generates the next question targeting uncaptured fields
- Logs all outbound/inbound texts to a message queue for manual sending (Twilio integration pending)
- Conversation, qualification fields, scores, and timeline persist in SQLite across restarts
- Calculates MAO (`ARV × 70% − repairs − $10,000 fee`) and shows a property analysis tab

**Qualification fields tracked:** interest, motivation, timeline, occupancy, condition, debt, asking price, callback availability

**Scoring (100 pts max):**
| Field | Max | Signal |
|---|---|---|
| Interest | 20 | Yes=20, Open=14, No=0 |
| Motivation | 20 | Inherited/urgent=20, Repairs overwhelming=18, Casual=6 |
| Timeline | 20 | ≤30 days=20, 2–3 months=10, Flexible=3 |
| Distress | 15 | Vacant=15, Tenant=6, Owner-occ=2 |
| Price | 15 | Flexible=15, Reasonable=8, Top dollar=2 |
| Appointment | 10 | Agreed to call=10 |

**Usage:**
```powershell
set ANTHROPIC_API_KEY=sk-ant-xxxx
python acquisitions_api.py
# Open http://127.0.0.1:5001/ on the same computer (there is no login, so other devices can't connect)
```

---

### `scrape_foreclosures.py` — Lead Sourcing Engine

Automates the Harris County Clerk foreclosure search (FRCL filings) using Playwright.

**What it does:**
- Navigates `cclerk.hctx.net` and paginates through all FRCL filings for a given month
- Downloads each PDF instrument and runs Tesseract OCR
- Extracts grantor name (seller) and property address using pattern matching
- Falls back to Harris County Real Property records and HCAD owner search when OCR misses
- Exports a clean CSV ready for skip tracing

**Output columns:** `name`, `property_address`, `instrument_number`, `filing_date`, `sale_date`, `document_url`, `ocr_confidence`

**Usage:**
```bash
python scrape_foreclosures.py
# Edit OUTPUT and ddlMonth at top of file before running
```

---

### `blast.py` — SMS Outreach Engine

Sends personalized SMS messages to skip-traced leads via the Twilio REST API.

**What it does:**
- Reads a CSV with `phone` and `message` columns
- Normalizes phone numbers to E.164 format
- Sends via Twilio Messaging Service (direct REST, no SDK)
- `TEST_MODE = True` by default — sends to your number only before going live
- Skips numbers on the do-not-contact list, and numbers that already got the same message

**Usage:**
```bash
# Test mode (1 message to TEST_PHONE)
python blast.py

# Live blast — flip TEST_MODE = False in the file
python blast.py
```

**Required env vars:**
```powershell
set TWILIO_ACCOUNT_SID=ACxxxx
set TWILIO_AUTH_TOKEN=xxxx
set TWILIO_MESSAGING_SID=MGxxxx
```

---

### `responder.py` — AI Auto-Response + Lead Alert

Flask webhook that receives incoming seller SMS replies via Twilio and responds automatically using Claude.

**What it does:**
- Rejects any request to `/sms` that Twilio didn't sign, using `TWILIO_AUTH_TOKEN`
- Catches clear opt-outs before calling Claude, adds the number to the do-not-contact list, and sends no reply
- Classifies other replies as one of 5 labels: `INTERESTED` / `MAYBE` / `NOT_INTERESTED` / `DO_NOT_CONTACT` / `WRONG_NUMBER`
- Generates a context-appropriate SMS reply (under 160 chars)
- On `INTERESTED`: fires a Telegram notification with seller name, phone, and property address
- If Claude can't classify a reply: sends nothing and alerts you to review it
- Looks up lead details from the outreach CSV by phone number

**Usage:**
```bash
set ANTHROPIC_API_KEY=sk-ant-xxxx
set TWILIO_AUTH_TOKEN=xxxx   # required, the server won't start without it
set TELEGRAM_TOKEN=xxxx
set TELEGRAM_CHAT_ID=xxxx
python responder.py          # runs on port 5000
ngrok http 5000              # expose publicly
# Set Twilio webhook → https://your-ngrok-url/sms
# If real texts are rejected with 403, set TWILIO_WEBHOOK_URL to that exact URL
```

**Telegram bot setup (one-time):**
1. Message `@BotFather` → `/newbot` → copy token
2. Start a chat with your bot
3. Visit `https://api.telegram.org/bot<TOKEN>/getUpdates` → copy `chat.id`

---

### `contact_safety.py` — Do-Not-Contact List

Shared by every script above and by the lead scorer, so an opt-out seen by one stops them all. The list and the log of sent texts live in `contact_safety.db`, which git ignores. Back it up, and keep one copy: scripts run from another folder or computer won't see it.

```bash
python contact_safety.py list
python contact_safety.py add "(713) 555-1234" --reason "asked by phone"
python contact_safety.py remove "(713) 555-1234"   # only if they agree to be contacted again
```

---

### `deal_intelligence.py` — Rule-Based Lead Scorer

Offline batch scoring tool. No API calls. Runs against a CSV and outputs scored leads with recommended actions, MAO estimates, and a skip-trace queue.

**Usage:**
```bash
# Score a full CSV
python deal_intelligence.py --input foreclosures_may2026.csv --hcad real_acct.txt

# Score a single record
python deal_intelligence.py --address "123 Example St, Houston TX 77084" --assessed-value 185000
```

Leads without a property value rank low. Scraped CSVs don't have one, so the scorer looks it up by address in HCAD's `real_acct.txt` (in `Real_acct_owner.zip` from the [HCAD downloads page](https://hcad.org/pdata/pdata-property-downloads.html)). It uses the file automatically if it's in this folder. Addresses with a unit number, or that match more than one property, are left blank for you to look up.

---

### `shortlist.py` — Weekly Foreclosure Shortlist

Turns the scraper's CSV into one printable page. Each property is kept, sent to a person to review, or skipped with a reason, and every number shows whether it is on record or an estimate and where it came from. It has no phone numbers.

```bash
python shortlist.py --input foreclosures_may2026_v2.csv --hcad real_acct.txt
```

The V1 proof (10 fictional leads, answer key, timed benchmark and wholesaler conversation) is in [`trial/`](trial/README.md).

---

### `offer_estimator.py` — MAO Calculator + AI Deal Breakdown

CLI tool that calculates Maximum Allowable Offer and generates a plain-English deal analysis using Claude.

**The math:**
```
MAO = ARV × 70% − Estimated Repairs − $10,000 assignment fee
Offer Range = MAO − $5,000  to  MAO
```

Every tool uses this formula. To change it, edit `offer_formula.py`.

**Usage:**
```bash
python offer_estimator.py "123 EXAMPLE ST" --arv 185000 --repairs 25000
```

**Required env vars:**
```powershell
set ANTHROPIC_API_KEY=sk-ant-xxxx
```

---

## Setup

### 1. Clone & install
```bash
git clone https://github.com/tirv504/ai_realestate.git
cd ai_realestate
pip install -r requirements.txt
pip install playwright pdfplumber pytesseract Pillow openpyxl
playwright install chromium
```

### 2. System dependency
- **Tesseract OCR** — required by `scrape_foreclosures.py` only
  - Windows: [UB Mannheim installer](https://github.com/UB-Mannheim/tesseract/wiki)
  - Add to PATH: `C:\Program Files\Tesseract-OCR`

### 3. Environment variables
```powershell
# Required for acquisitions_api.py, responder.py, offer_estimator.py
set ANTHROPIC_API_KEY=sk-ant-xxxx

# Required for blast.py and responder.py
set TWILIO_ACCOUNT_SID=ACxxxx
set TWILIO_AUTH_TOKEN=xxxx
set TWILIO_MESSAGING_SID=MGxxxx

# Required for responder.py Telegram alerts
set TELEGRAM_TOKEN=xxxx
set TELEGRAM_CHAT_ID=xxxx
```

### 4. Typical workflow
```
1. scrape_foreclosures.py   → foreclosures_[month][year].csv
2. Upload to BatchSkipTracing.com → download with phones
3. deal_intelligence.py     → score and rank leads
4. blast.py                 → SMS blast to priority leads
5. responder.py             → auto-handle inbound replies
6. acquisitions_api.py      → manage hot leads through full AI qualification
7. offer_estimator.py       → run MAO on leads ready for an offer
```

---

## Tech Stack

| Layer | Technology |
|---|---|
| AI qualification & generation | Anthropic Claude (`claude-sonnet-4-6`) |
| Acquisitions UI | React 18 (CDN/Babel, no build step) |
| Acquisitions backend | Flask + SQLite (WAL mode) |
| SMS delivery | Twilio REST API |
| Lead alert notifications | Telegram Bot API |
| Browser automation | Playwright (Chromium) |
| PDF processing | pdfplumber + Tesseract OCR |
| Inbound SMS webhook | Flask (port 5000) |
| Data processing | Python csv / openpyxl |

---

## Roadmap

- [x] Foreclosure scraper (Harris County Clerk FRCL)
- [x] OCR pipeline with HCAD + RP fallback
- [x] BatchSkipTracing CSV formatter
- [x] Twilio SMS blast engine
- [x] Claude AI auto-responder with 5-label classifier (Flask webhook)
- [x] MAO calculator with AI deal breakdown
- [x] Rule-based lead scoring (`deal_intelligence.py`)
- [x] AI Acquisitions Assistant — full qualification conversation loop, scoring, message queue
- [ ] Connect inbound Twilio SMS to acquisitions DB (responder.py → acquisitions_api.py)
- [ ] CSV bulk import into acquisitions leads DB
- [ ] Live Twilio send from message queue (swap `queue_msg()` for Twilio REST call)
- [ ] Multi-county support (Fort Bend, Montgomery, Brazoria)
- [ ] Comparable sales integration for ARV automation

---

## Disclaimer

This tool accesses publicly available government records (Harris County Clerk, HCAD). All contacted individuals are sourced from public foreclosure filings. Users are responsible for compliance with TCPA, CAN-SPAM, and applicable state telemarketing laws. This is not legal or financial advice.

---

*Built for the Houston wholesale market.*
