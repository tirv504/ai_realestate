"""
Weekly foreclosure shortlist: one printable page where every number shows its source.

    python shortlist.py --input foreclosures.csv --hcad real_acct.txt

--input is the CSV from scrape_foreclosures.py. The page has no phone numbers.
The keep / skip / review rules are in trial/README.md.
"""

import argparse
import csv
import html
from datetime import date

from deal_intelligence import (
    ARV_UPLIFT, REPAIR_RATE_NEW, REPAIR_RATE_OLD, _days_until, _parse_date, estimate_equity,
)
from hcad_lookup import _parse_address, lookup_values
from offer_formula import ASSIGN_FEE, MAO_FACTOR

COUNTY = "Harris County Clerk foreclosure notice"
HCAD = "HCAD property record"

NOT_CHECKED = (
    "What the owner still owes, other liens, unpaid taxes, title problems, the condition inside, "
    "and whether the sale has been postponed or cancelled. Check these before making an offer."
)


def screen(filings: list, hcad_path: str, run_date: date) -> list:
    """Return one result per filing, in the same order, with a decision and its reason."""
    values = lookup_values([f.get("property_address", "") for f in filings], hcad_path)
    dates_by_property = {}
    for f in filings:
        dates_by_property.setdefault(_property_key(f), set()).add(_parse_date(f.get("sale_date")))

    results, seen = [], {}
    for f in filings:
        result = _screen_one(f, values.get(f.get("property_address", "")), run_date)
        key = _property_key(f)
        if key and result["decision"] != "skip":
            if len(dates_by_property[key]) > 1:
                result.update(decision="review", numbers=[],
                              reason="Notices for this property give different sale dates")
            elif key in seen:
                result.update(decision="skip", numbers=[], reason=f"Repeats notice {seen[key]}")
            else:
                seen[key] = f.get("instrument_number", "")
        results.append(result)
    return results


def _property_key(filing: dict):
    address = (filing.get("property_address") or "").strip()
    return _parse_address(address) or address.upper()


def _screen_one(filing: dict, record, run_date: date) -> dict:
    result = {
        "instrument_number": filing.get("instrument_number", ""),
        "document_url":      filing.get("document_url", ""),
        "name":              filing.get("name", ""),
        "property_address":  filing.get("property_address", ""),
        "sale_date":         _parse_date(filing.get("sale_date")),
        "days_left":         _days_until(filing.get("sale_date"), run_date),
        "numbers":           [],
    }

    def decide(decision, reason):
        result.update(decision=decision, reason=reason)
        return result

    if result["days_left"] is not None and result["days_left"] <= 0:
        return decide("skip", "The sale date has passed or is today")
    if not result["property_address"]:
        return decide("review", "No property address could be read from the notice")
    if filing.get("ocr_confidence") != "ocr_ok":
        # The scraper's fallbacks take the first address found under the owner's name
        return decide("review", "The address came from a name search, not from the notice")
    if not result["name"]:
        return decide("review", "No owner name could be read from the notice")
    if result["days_left"] is None:
        return decide("review", "The sale date is missing or unreadable")
    if not record:
        return decide("review", "The address doesn't match exactly one county property")
    if not record["year_built"] or not record["sqft"]:
        return decide("review", "The county record has no year built or size, so repairs can't be estimated")

    value, year, sqft = record["assessed_value"], record["year_built"], record["sqft"]
    rating, offer, repairs = estimate_equity(value, year, sqft)
    arv  = value * ARV_UPLIFT
    rate = REPAIR_RATE_OLD if year < 1980 else REPAIR_RATE_NEW
    age  = "before" if year < 1980 else "in or after"
    result["numbers"] = [
        _number("market_value", "County market value", value, "On record", HCAD),
        _number("year_built", "Year built", year, "On record", HCAD),
        _number("sqft", "Building size (sqft)", sqft, "On record", HCAD),
        _number("arv", "Value after repairs (ARV)", arv, "Estimate",
                f"County market value x {ARV_UPLIFT:.2f}. Not based on comparable sales"),
        _number("repairs", "Repair cost", repairs, "Estimate",
                f"{sqft:,} sqft x ${rate}, the rate for homes built {age} 1980. Nobody has inspected it"),
        _number("offer", "Highest offer", offer, "Estimate",
                f"ARV x {MAO_FACTOR:.0%} - repairs - ${ASSIGN_FEE:,} fee"),
    ]
    if rating in ("high", "medium"):
        return decide("keep", f"{(offer + ASSIGN_FEE) / value:.0%} of market value is left after the "
                              f"{MAO_FACTOR:.0%} rule and repairs")
    if rating == "dead":
        return decide("skip", "No workable offer after repairs and the fee")
    return decide("skip", "Too little left after repairs")


def _number(key, label, value, kind, source) -> dict:
    return {"key": key, "label": label, "value": value, "kind": kind, "source": source}


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------

_STYLE = """
body{font:15px/1.5 system-ui,sans-serif;color:#1a2b28;max-width:820px;margin:32px auto;padding:0 20px}
h1{font-size:25px;margin:0} h2{font-size:18px;margin:30px 0 8px} h3{font-size:17px;margin:0}
.sub,.src{color:#56615c} .note{background:#fdf6e7;border:1px solid #ead9b0;border-radius:8px;padding:11px 14px;margin:16px 0}
.lead{border:1px solid #d9d5ca;border-radius:10px;padding:15px 17px;margin:13px 0;break-inside:avoid}
.top{display:flex;justify-content:space-between;gap:16px} .offer{font-size:21px;font-weight:700;color:#245446;white-space:nowrap;text-align:right}
.offer small{display:block;font-size:12px;font-weight:400;color:#56615c}
table{border-collapse:collapse;width:100%;margin-top:10px;font-size:13.5px}
td,th{text-align:left;padding:5px 10px 5px 0;border-top:1px solid #ebe8df;vertical-align:top} td.n{white-space:nowrap;font-weight:600}
@media(max-width:560px){.top{display:block}.offer{text-align:left;margin-top:6px}}
"""


def _show(number: dict) -> str:
    if number["key"] == "year_built":
        return str(number["value"])
    if number["key"] == "sqft":
        return f"{number['value']:,}"
    return f"${number['value']:,.0f}"


def render(results: list, run_date: date, banner: str = "") -> str:
    e = html.escape
    keeps = sorted((r for r in results if r["decision"] == "keep"),
                   key=lambda r: (r["days_left"], -r["numbers"][-1]["value"]))

    def day(d):
        return f"{d:%b} {d.day}, {d.year}" if d else "unknown"

    def notice(r):
        number = e(r["instrument_number"])
        url = r["document_url"]
        return f'<a href="{e(url)}">{number}</a>' if url.startswith("https://") else number

    def card(r):
        rows = "".join(
            f"<tr><td>{e(n['label'])}</td><td class=n>{_show(n)}</td><td>{n['kind']}</td>"
            f"<td class=src>{e(n['source'])}</td></tr>" for n in r["numbers"])
        left = "day" if r["days_left"] == 1 else "days"
        return (
            f"<div class=lead><div class=top><div><h3>{e(r['property_address'])}</h3>"
            f"Owner: {e(r['name'])}<br>Sale: <b>{day(r['sale_date'])}</b> ({r['days_left']} {left} away)"
            f"<div class=src>Address, owner and sale date: {COUNTY} {notice(r)}</div></div>"
            f"<div class=offer>{_show(r['numbers'][-1])}<small>highest offer, estimate</small></div></div>"
            f"<p style='margin:9px 0 0'>Why it's here: {e(r['reason'])}.</p>"
            f"<table><tr><th>Number<th>Value<th>Type<th>Where it came from</tr>{rows}</table></div>")

    def others(decision):
        rows = "".join(
            f"<tr><td>{e(r['property_address']) or 'Address not found'}</td><td>{notice(r)}</td>"
            f"<td>{e(r['reason'])}</td></tr>" for r in results if r["decision"] == decision)
        return f"<table><tr><th>Property<th>Notice<th>Why</tr>{rows}</table>" if rows else "<p>None.</p>"

    return (
        "<!DOCTYPE html><html lang=en><meta charset=utf-8>"
        "<meta name=viewport content='width=device-width,initial-scale=1'>"
        f"<title>Houston foreclosure shortlist</title><style>{_STYLE}</style>"
        f"<h1>Houston foreclosure shortlist</h1><div class=sub>Screened {day(run_date)}. "
        f"{len(keeps)} worth a look out of {len(results)} notices.</div>"
        + (f"<div class=note><b>{e(banner)}</b></div>" if banner else "")
        + f"<div class=note><b>Not checked:</b> {NOT_CHECKED}</div>"
        "<h2>Worth a look, soonest sale first</h2>" + ("".join(map(card, keeps)) or "<p>None this week.</p>")
        + "<h2>Needs a person to check</h2>" + others("review")
        + "<h2>Skipped</h2>" + others("skip") + "</html>\n"
    )


def main():
    parser = argparse.ArgumentParser(description="Build the weekly foreclosure shortlist")
    parser.add_argument("--input", required=True, help="CSV from scrape_foreclosures.py")
    parser.add_argument("--hcad", default="real_acct.txt", help="HCAD real_acct.txt")
    parser.add_argument("--output", default="shortlist.html")
    args = parser.parse_args()

    with open(args.input, newline="", encoding="utf-8-sig") as f:
        filings = list(csv.DictReader(f))
    results = screen(filings, args.hcad, date.today())
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(render(results, date.today()))
    counts = {d: sum(r["decision"] == d for r in results) for d in ("keep", "review", "skip")}
    print(f"{args.output}: {counts['keep']} to keep, {counts['review']} to review, {counts['skip']} skipped")


if __name__ == "__main__":
    main()
