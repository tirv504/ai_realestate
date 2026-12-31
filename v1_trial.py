"""
V1 proof on 10 fictional leads. See trial/README.md for the pass rules.

    python v1_trial.py check                      compare the shortlist with the answer key
    python v1_trial.py time manual a              time yourself screening set A by hand
    python v1_trial.py time shortlist b           time yourself checking the shortlist for set B
    python v1_trial.py result                     time saved, including review and corrections
    python v1_trial.py sample                     all 10 leads as shortlist.html, to show a wholesaler

A second person should swap the sets: `time manual b --person 2`, `time shortlist a --person 2`.
"""

import argparse
import csv
import json
import re
import time
from datetime import date
from pathlib import Path

from shortlist import render, screen

TRIAL = Path(__file__).parent / "trial"
COUNTY_RECORDS = TRIAL / "county_records.txt"
RESULTS = TRIAL / "results.json"
RUN_DATE = date(2027, 1, 3)
TARGET = 0.30
BANNER = "Fictional sample. Every person and property here is made up."
NUMBERS = ("market_value", "year_built", "sqft", "arv", "repairs", "offer")


def load_filings(which: str) -> list:
    """Read a set of notices with the same parsers the scraper uses on real ones."""
    from scrape_foreclosures import parse_address, parse_grantor

    text = (TRIAL / f"set_{which}_notices.txt").read_text(encoding="utf-8")
    parts = re.split(r"^=== (\w+) \| (\S+) \| Sale date: (\S+)$", text, flags=re.MULTILINE)[1:]
    return [
        {"lead": lead, "instrument_number": number, "sale_date": sale, "ocr_confidence": "ocr_ok",
         "name": parse_grantor(body), "property_address": parse_address(body)}
        for lead, number, sale, body in zip(*[iter(parts)] * 4)
    ]


def load_key() -> dict:
    with open(TRIAL / "answer_key.csv", newline="", encoding="utf-8") as f:
        return {row["lead"]: row for row in csv.DictReader(f)}


def run_set(which: str) -> dict:
    filings = load_filings(which)
    return dict(zip((f["lead"] for f in filings), screen(filings, str(COUNTY_RECORDS), RUN_DATE)))


def critical_errors(result: dict, key: dict) -> list:
    errors = []

    def compare(label, got, want):
        if got != want:
            errors.append(f"{label}: got {got!r}, answer key says {want!r}")

    compare("decision", result["decision"], key["decision"])
    compare("name", result["name"], key["name"])
    compare("address", result["property_address"], key["property_address"])
    compare("sale date", str(result["sale_date"]), key["sale_date"])
    shown = {n["key"]: n for n in result["numbers"]}
    for field in NUMBERS:
        want = float(key[field]) if key[field] else None
        got = shown[field]["value"] if field in shown else None
        if got is None or want is None or abs(got - want) >= 1:
            compare(field, got, want)
    for n in result["numbers"]:
        if not n["source"]:
            errors.append(f"{n['key']}: no source")
        if (n["key"] in ("arv", "repairs", "offer")) != (n["kind"] == "Estimate"):
            errors.append(f"{n['key']}: wrongly marked {n['kind']!r}")
    return errors


def check() -> int:
    key, total = load_key(), 0
    results = {**run_set("a"), **run_set("b")}
    if set(results) != set(key):
        print(f"FAIL: the notices and the answer key list different leads: {sorted(set(results) ^ set(key))}")
        return 1
    for lead, result in results.items():
        errors = critical_errors(result, key[lead])
        total += len(errors)
        print(f"{lead}  {result['decision']:6}  {'ok' if not errors else 'CRITICAL'}")
        for error in errors:
            print(f"      {error}")
    print(f"\n{'PASS' if not total else 'FAIL'}: {total} critical error(s) across {len(results)} leads")
    return int(bool(total))


def save_shortlist(sets: str, path: str) -> None:
    results = [r for which in sets for r in run_set(which).values()]
    Path(path).write_text(render(results, RUN_DATE, BANNER), encoding="utf-8")


def time_round(method: str, which: str, person: str) -> int:
    key = {lead: row for lead, row in load_key().items() if lead.lower().startswith(which)}
    notices = TRIAL / f"set_{which}_notices.txt"
    print(f"Open these first:\n  {notices}\n  {COUNTY_RECORDS} (opens in Excel)\n  {TRIAL / 'README.md'} (rules)")
    print("Pretend today is January 3, 2027. Don't open answer_key.csv.")
    if method == "shortlist":
        print("The shortlist will be saved as shortlist.html. Check it against the notices and fix anything wrong.")
    input("Press Enter to start the clock. ")

    start = time.monotonic()
    if method == "shortlist":
        save_shortlist(which, "shortlist.html")
        print("Saved shortlist.html, open it now.")
    answers = {}
    for lead in key:
        decision = ""
        while decision not in ("keep", "skip", "review"):
            decision = input(f"{lead} decision (keep / skip / review): ").strip().lower()
        offer = None
        while decision == "keep" and offer is None:
            try:
                offer = float(re.sub(r"[$,\s]", "", input(f"{lead} highest offer: $")))
            except ValueError:
                print("Enter a number, such as 85000")
        answers[lead] = (decision, offer)
    input("Finish any checks and corrections you'd normally make, then press Enter to stop the clock. ")
    seconds = max(time.monotonic() - start, 1)

    wrong = [lead for lead, (decision, offer) in answers.items()
             if decision != key[lead]["decision"]
             or (decision == "keep" and abs(offer - float(key[lead]["offer"])) >= 1)]
    results = json.loads(RESULTS.read_text()) if RESULTS.exists() else {}
    if f"{person}/{method}" in results:
        print("This replaces an earlier run. Repeat runs are faster because you remember the leads.")
    results[f"{person}/{method}"] = {"set": which, "seconds": round(seconds, 1), "wrong": wrong}
    RESULTS.write_text(json.dumps(results, indent=2))
    print(f"\n{seconds / 60:.1f} minutes. Wrong answers: {', '.join(wrong) or 'none'}")
    return 0


def result() -> int:
    results = json.loads(RESULTS.read_text()) if RESULTS.exists() else {}
    people = sorted({k.split("/")[0] for k in results})
    done = [p for p in people if f"{p}/manual" in results and f"{p}/shortlist" in results]
    if not done:
        print("Not measured yet. Run `time manual a` and `time shortlist b` first.")
        return 1
    passed = True
    for person in done:
        manual, assisted = results[f"{person}/manual"], results[f"{person}/shortlist"]
        saved = 1 - assisted["seconds"] / manual["seconds"]
        same_set = manual["set"] == assisted["set"]
        ok = saved >= TARGET and not assisted["wrong"] and not same_set
        passed &= ok
        print(f"Person {person}: by hand {manual['seconds'] / 60:.1f} min ({len(manual['wrong'])} wrong), "
              f"shortlist {assisted['seconds'] / 60:.1f} min ({len(assisted['wrong'])} wrong), "
              f"{saved:.0%} less time. {'PASS' if ok else 'FAIL'}")
        if same_set:
            print("  Both rounds used the same leads, so this doesn't count. Use set A for one and B for the other.")
    return int(not passed)


def main() -> int:
    parser = argparse.ArgumentParser(description="V1 proof on fictional leads")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check")
    timing = sub.add_parser("time")
    timing.add_argument("method", choices=["manual", "shortlist"])
    timing.add_argument("set", choices=["a", "b"])
    timing.add_argument("--person", default="1")
    sub.add_parser("result")
    sub.add_parser("sample")
    args = parser.parse_args()
    if args.command == "check":
        return check()
    if args.command == "time":
        return time_round(args.method, args.set, args.person)
    if args.command == "sample":
        print("This shows the answers, so finish the timed benchmark first.")
        save_shortlist("ab", "shortlist.html")
        print("Saved shortlist.html")
        return 0
    return result()


if __name__ == "__main__":
    raise SystemExit(main())
