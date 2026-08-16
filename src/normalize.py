"""Parsing of Austrian numbers/dates, shares, doc IDs and the content hash."""

import hashlib
import re

_MONTHS = {
    "jaenner": 1, "jänner": 1, "januar": 1, "februar": 2, "maerz": 3, "märz": 3,
    "april": 4, "mai": 5, "juni": 6, "juli": 7, "august": 8, "september": 9,
    "oktober": 10, "november": 11, "dezember": 12,
}
# OCR often shortens month names to three upper-case letters ("23. SEP. 2025").
_MONTHS_SHORT = {name[:3]: nr for name, nr in _MONTHS.items()}

_NUMBER = r"\d(?:[\d. ]*\d)?(?:,(?:\d{1,2}|--|-))?"
_DATE_NUMERIC = re.compile(r"\b(\d{1,2})\s*\.\s*(\d{1,2})\s*\.\s*(\d{4})\b")
_DATE_WORD = re.compile(r"\b(\d{1,2})\s*\.\s*([A-Za-zÄÖÜäöüß]{3,10})\.?\s*(\d{4})\b")
_DOC = re.compile(r"GB_DOCUMENT_(\d+)_(\d+)_(\d+)_(\d+)")


def parse_amount(text):
    """'€ 208.860,--' / 'EUR 24.581,50' → float. Thousands '.', decimal ','."""
    if not text:
        return None
    m = re.search(_NUMBER, text.replace(" ", " "))
    if not m:
        return None
    whole, _, frac = m.group(0).partition(",")
    whole = re.sub(r"[. ]", "", whole)
    # ",--" is the notarial notation for zero cents.
    cents = 0 if frac in ("", "--", "-") else int(frac.ljust(2, "0"))
    return int(whole) + cents / 100


def to_number(value):
    """Cell value → float. Numbers stay numbers; str(7310.1) must not be read as a thousands dot."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return parse_amount(str(value))


def parse_percent(text):
    """'3,5 %' / '1,1%' → 3.5 / 1.1."""
    if not text:
        return None
    m = re.search(r"(\d{1,3}(?:,\d{1,3})?)\s*(?:%|Prozent)", text)
    return float(m.group(1).replace(",", ".")) if m else None


def parse_date(text):
    """dd.mm.yyyy, '21. April 2020', '23. SEP. 2025' → 'TT.MM.JJJJ' or None."""
    if not text:
        return None
    hits = all_dates(text)
    return hits[0] if hits else None


def all_dates(text):
    """All dates in order of appearance, deduplicated, as 'TT.MM.JJJJ'."""
    raw = []
    for day, month, year in _DATE_NUMERIC.findall(text or ""):
        raw.append((int(day), int(month), int(year)))
    for day, word, year in _DATE_WORD.findall(text or ""):
        w = word.lower().rstrip(".")
        month = _MONTHS.get(w) or _MONTHS_SHORT.get(w[:3])
        if month:
            raw.append((int(day), month, int(year)))
    out = []
    for day, month, year in raw:
        s = f"{day:02d}.{month:02d}.{year}"
        if s not in out:
            out.append(s)
    return out


def norm_share(text):
    """'154 / 3340' → '154/3340'."""
    if not text:
        return None
    m = re.search(r"(\d+)\s*/\s*(\d+)", text)
    return f"{m.group(1)}/{m.group(2)}" if m else None


def doc_id(filename):
    """Third group of GB_DOCUMENT_a_b_c_d is the deed document ID (join/dedupe key)."""
    m = _DOC.search(str(filename))
    return m.group(3) if m else None


def content_hash(text):
    """SHA-256 over the text WITHOUT the first Markdown heading.
    The same deed sometimes sits under two document IDs that differ only in the heading.
    """
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.lstrip().startswith("#"):
            lines = lines[:i] + lines[i + 1:]
            break
    body = "\n".join(lines).strip()
    return hashlib.sha256(body.encode("utf-8")).hexdigest()
