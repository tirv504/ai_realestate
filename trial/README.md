# V1 proof

LTI's hypothesis: Houston wholesalers will pay for a weekly, trustworthy shortlist of
foreclosure opportunities because it saves them hours of screening.

| Prove | Pass | How |
|---|---|---|
| Reliability | Zero critical errors on the 10 fictional leads | `python v1_trial.py check` |
| ROI | At least 30% less time, including review and corrections | `python v1_trial.py time`, then `result` |
| Demand | One wholesaler wants next week's list and discusses a price | `wholesaler_conversation.md` |

All dates assume the screening happens on January 3, 2027.

## What counts as a critical error

Fixed before the shortlist code was written:

1. The wrong decision: keep, skip or review.
2. A wrong name, address, sale date, market value, year built, size, ARV, repair cost or offer.
3. A number shown without its source, or an estimate shown as a fact.
4. A price on a lead that should have gone to review.

## Screening rules

- **Skip** if the sale has passed, it repeats another notice for the same property and sale,
  or 70% of ARV minus repairs is 25% of market value or less.
- **Review** if the address, sale date, market value, year built or size is missing or unclear.
- **Keep** everything else.

ARV is estimated as county market value x 1.10. Repairs are $20 per sqft if built before 1980,
otherwise $15. Offer = 70% of ARV - repairs - $10,000.

## Running the benchmark

Install once: `pip install -r requirements.txt playwright pdfplumber pytesseract Pillow`.
Don't open `answer_key.csv` or run `sample` first.

1. `python v1_trial.py time manual a`
2. `python v1_trial.py time shortlist b`
3. `python v1_trial.py result`

The clock covers building the shortlist, checking it and fixing it. A saving only counts if the
final answers are right. The sets are matched but not identical, and whichever round comes second gets
a practice advantage, so have a second person swap the sets if you can (see `python v1_trial.py -h`).

## What this can't prove

- **Real filings.** The notices are clean text. Real ones are scanned, so spot-check a real week by
  hand before a wholesaler relies on it.
- **The estimates themselves.** The check proves the rules were followed, not that county value x 1.10
  is a good ARV or $15-20 per sqft is a good repair figure. An appraiser should judge those.
- **Full weekly time.** Looking up fictional records in one file is faster than searching county sites,
  and the shortlist round leaves out running the scraper. Time both on a real week.
