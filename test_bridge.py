"""
Visual test for Phase 3 — RP name search (LAST FIRST) + HCAD fallback.
Pass the filings to check, as instrument number and grantor name pairs:
    python test_bridge.py FRCL-2026-0001 "JANE ANN DOE"
"""
import asyncio
import sys
from playwright.async_api import async_playwright
from scrape_foreclosures import rp_fallback, to_last_first

TEST_DOCS = [
    {"instrument_number": number, "name": name, "property_address": "", "ocr_confidence": ""}
    for number, name in zip(sys.argv[1::2], sys.argv[2::2])
]

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
        page    = await browser.new_page()

        for doc in TEST_DOCS:
            print(f"\n{'='*60}")
            print(f"Instrument : {doc['instrument_number']}")
            print(f"Name       : {doc['name']}")
            print(f"Last-First : {to_last_first(doc['name'])}")
            result = await rp_fallback(page, doc)
            print(f"Address    : {result['property_address']!r}")
            print(f"Confidence : {result['ocr_confidence']!r}")

        input("\nAll done — press ENTER to close the browser...")
        await browser.close()

asyncio.run(main())
