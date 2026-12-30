"""
Look up property values by address in HCAD's real_acct.txt.

Download Real_acct_owner.zip from https://hcad.org/pdata/pdata-property-downloads.html
and unzip real_acct.txt. An address is only matched when it points to exactly one
property, because a wrong value is worse than a missing one.
"""

import re

_SUFFIXES = {
    "STREET": "ST", "AVENUE": "AVE", "BOULEVARD": "BLVD", "DRIVE": "DR", "LANE": "LN",
    "ROAD": "RD", "COURT": "CT", "PLACE": "PL", "CIRCLE": "CIR", "TRAIL": "TRL",
    "HIGHWAY": "HWY", "FREEWAY": "FWY", "PARKWAY": "PKWY", "TERRACE": "TER", "SQUARE": "SQ",
}
_STREET_ENDINGS = set(_SUFFIXES.values()) | {
    "WAY", "LOOP", "BEND", "GROVE", "TRACE", "RIDGE", "PARK", "RUN", "PATH", "PASS",
}
_DIRECTIONS = {"NORTH": "N", "SOUTH": "S", "EAST": "E", "WEST": "W"}
_UNIT_RE = re.compile(r"#|\b(?:APT|UNIT|STE|SUITE|BLDG)\b", re.IGNORECASE)


def _street_tokens(street: str) -> tuple:
    words = re.sub(r"[^A-Z0-9 ]", " ", street.upper()).split()
    return tuple(_DIRECTIONS.get(w, _SUFFIXES.get(w, w)) for w in words)


def _parse_address(address: str):
    """Return (street tokens, zip), or None if the street part isn't clear."""
    address = (address or "").strip()
    if not re.match(r"\d", address) or _UNIT_RE.search(address):
        return None
    zips = re.findall(r"\b\d{5}\b", address[5:])
    if "," in address:
        tokens = _street_tokens(address.split(",")[0])
    else:
        # No comma before the city, so the street ends at its last suffix word
        tokens = _street_tokens(address)
        ends = [i for i, w in enumerate(tokens) if i >= 2 and w in _STREET_ENDINGS]
        if not ends:
            return None
        end = ends[-1] + 1
        if end < len(tokens) and tokens[end] in _DIRECTIONS.values():
            end += 1
        tokens = tokens[:end]
    if len(tokens) < 2:
        return None
    return tokens, zips[-1] if zips else ""


def _positive(raw: str):
    try:
        value = float(raw.replace(",", "").strip())
    except ValueError:
        return None
    return value if value > 0 else None


def lookup_values(addresses, path: str) -> dict:
    """Return {address: {assessed_value, year_built, sqft}} for the addresses found."""
    wanted = {a: p for a in set(addresses) if (p := _parse_address(a))}
    if not wanted:
        return {}
    streets = {tokens for tokens, _ in wanted.values()}
    numbers = {tokens[0] for tokens in streets}
    matches = {}

    with open(path, encoding="latin1") as f:
        header = [h.strip() for h in f.readline().rstrip("\r\n").split("\t")]
        missing = {"site_addr_1", "site_addr_3", "tot_mkt_val", "yr_impr", "bld_ar"} - set(header)
        if missing:
            raise ValueError(f"{path} is missing columns: {', '.join(sorted(missing))}")
        street_i, zip_i, value_i, year_i, sqft_i = (
            header.index(c) for c in ("site_addr_1", "site_addr_3", "tot_mkt_val", "yr_impr", "bld_ar")
        )
        for line in f:
            cols = line.rstrip("\r\n").split("\t")
            if len(cols) != len(header):
                continue
            street = cols[street_i].strip()
            if street.split(" ", 1)[0] not in numbers:
                continue
            tokens = _street_tokens(street)
            if tokens in streets:
                matches.setdefault(tokens, []).append(
                    (cols[zip_i].strip()[:5], cols[value_i], cols[year_i], cols[sqft_i])
                )

    found = {}
    for address, (tokens, zip_code) in wanted.items():
        rows = [r for r in matches.get(tokens, []) if not zip_code or not r[0] or r[0] == zip_code]
        if len(rows) != 1:
            continue
        value = _positive(rows[0][1])
        if value is None:
            continue
        year, sqft = _positive(rows[0][2]), _positive(rows[0][3])
        found[address] = {
            "assessed_value": value,
            "year_built":     int(year) if year else None,
            "sqft":           int(sqft) if sqft else None,
        }
    return found
