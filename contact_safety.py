"""
Shared opt-out rules, do-not-contact list, and sent-text log.

Used by blast.py, responder.py, acquisitions_api.py and deal_intelligence.py so
that an opt-out seen by one of them stops all of them.

Manage the list by hand:
    python contact_safety.py list
    python contact_safety.py add "(713) 555-1234" --reason "asked by phone"
    python contact_safety.py remove "(713) 555-1234"
"""

import argparse
import hashlib
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

DB_PATH = Path(__file__).parent / "contact_safety.db"

_SCHEMA = """\
CREATE TABLE IF NOT EXISTS do_not_contact (
    phone    TEXT PRIMARY KEY,
    reason   TEXT DEFAULT '',
    added_at INTEGER
);
CREATE TABLE IF NOT EXISTS sent_texts (
    phone     TEXT NOT NULL,
    body_hash TEXT NOT NULL,
    sent_at   INTEGER,
    PRIMARY KEY (phone, body_hash)
);
"""

# ---------------------------------------------------------------------------
# Reply wording
#
# These lean toward treating a reply as an opt-out. A false positive costs one
# lead, which can be restored with `remove`; a miss texts someone who said stop.
# ---------------------------------------------------------------------------

_OPT_OUT_KEYWORDS = {
    "stop", "stopall", "stop all", "unsubscribe", "cancel", "end", "quit",
    "revoke", "optout", "opt out",
}

_OPT_OUT_RE = re.compile(
    r"""
      ^\W*stop\b(?!\s+(?:by|over|in)\b)
    | \b(?:please|just|said)\s+stop\b(?!\s+(?:by|over|in)\b)
    | \bunsubscribe\b
    | \bopt(?:ing|ed)?[\s-]*(?:me\s+)?out\b
    | \b(?:stop|quit|cease)\s+(?:texting|calling|messaging|contacting|sending|bothering|harassing)\b
    | \b(?:don't|dont|do\s+not|never)\s+(?:ever\s+)?(?:text|call|contact|message|msg|bother|harass)\b
    | \b(?:remove|delete)\s+(?:me|(?:my|this)\s+(?:number|name|phone|info))\b
    | \btake\s+(?:me|(?:my|this)\s+(?:number|name|phone))\s+off\b
    | \bleave\s+(?:me|us)\s+alone\b
    | \blose\s+(?:my|this)\s+number\b
    | \bno\s+more\s+(?:texts?|messages?|calls?)\b
    | \bno\s+me\s+(?:llam|escrib|text|mand|contact|molest)\w*
    """,
    re.VERBOSE,
)

_WRONG_NUMBER_RE = re.compile(r"\bwrong\s+(?:number|person)\b|\bn[uú]mero\s+equivocado\b")


def _clean(text) -> str:
    text = str(text or "").lower().replace("\u2019", "'").replace("\u2018", "'")
    return re.sub(r"\s+", " ", text).strip()


def is_opt_out(text) -> bool:
    """True if the reply asks us to stop contacting them."""
    cleaned = _clean(text)
    if re.sub(r"[^\w\s]", "", cleaned).strip() in _OPT_OUT_KEYWORDS:
        return True
    return bool(_OPT_OUT_RE.search(cleaned))


def is_wrong_number(text) -> bool:
    return bool(_WRONG_NUMBER_RE.search(_clean(text)))


def normalize_phone(raw) -> str:
    """Return a US number as +1XXXXXXXXXX, or '' if it isn't usable."""
    digits = re.sub(r"\D", "", str(raw or ""))
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) != 10:
        return ""
    # 555-01XX is reserved for fiction. Older leads saved without a phone all
    # share (713) 555-0100, so listing it would block every one of them.
    if digits[3:8] == "55501":
        return ""
    return f"+1{digits}"


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), timeout=10)
    conn.executescript(_SCHEMA)
    return conn


def add_do_not_contact(phone, reason: str = "") -> bool:
    """Add a number. Returns False if the number isn't usable."""
    number = normalize_phone(phone)
    if not number:
        return False
    with closing(_connect()) as conn, conn:
        conn.execute(
            "INSERT OR IGNORE INTO do_not_contact (phone, reason, added_at) VALUES (?,?,?)",
            (number, reason[:200], int(time.time())),
        )
    return True


def remove_do_not_contact(phone) -> bool:
    with closing(_connect()) as conn, conn:
        cur = conn.execute("DELETE FROM do_not_contact WHERE phone=?", (normalize_phone(phone),))
        return cur.rowcount > 0


def is_do_not_contact(phone) -> bool:
    with closing(_connect()) as conn:
        return conn.execute(
            "SELECT 1 FROM do_not_contact WHERE phone=?", (normalize_phone(phone),)
        ).fetchone() is not None


def list_do_not_contact() -> list:
    with closing(_connect()) as conn:
        return conn.execute(
            "SELECT phone, reason, added_at FROM do_not_contact ORDER BY added_at"
        ).fetchall()


def _body_hash(body: str) -> str:
    return hashlib.sha256(body.strip().encode("utf-8")).hexdigest()


def claim_send(phone: str, body: str) -> bool:
    """
    Record a text just before sending it. Returns False if this number already
    got this exact message. Claiming first means a crash or timeout mid-send
    can't lead to a second copy on the next run.
    """
    with closing(_connect()) as conn, conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO sent_texts (phone, body_hash, sent_at) VALUES (?,?,?)",
            (normalize_phone(phone), _body_hash(body), int(time.time())),
        )
        return cur.rowcount > 0


def release_send(phone: str, body: str) -> None:
    """Undo claim_send for a text that definitely wasn't sent."""
    with closing(_connect()) as conn, conn:
        conn.execute(
            "DELETE FROM sent_texts WHERE phone=? AND body_hash=?",
            (normalize_phone(phone), _body_hash(body)),
        )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description="Manage the do-not-contact list")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    add = sub.add_parser("add")
    add.add_argument("phone")
    add.add_argument("--reason", default="added by hand")
    remove = sub.add_parser("remove")
    remove.add_argument("phone")
    args = parser.parse_args()

    if args.command == "list":
        rows = list_do_not_contact()
        for phone, reason, added_at in rows:
            print(f"{phone}  {time.strftime('%Y-%m-%d', time.localtime(added_at))}  {reason}")
        print(f"{len(rows)} number(s)")
        return 0
    if args.command == "add":
        if not add_do_not_contact(args.phone, args.reason):
            print(f"Not a usable US phone number: {args.phone}")
            return 1
        print(f"Added {normalize_phone(args.phone)}")
        return 0
    if not remove_do_not_contact(args.phone):
        print(f"Not on the list: {args.phone}")
        return 1
    print(f"Removed {normalize_phone(args.phone)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
