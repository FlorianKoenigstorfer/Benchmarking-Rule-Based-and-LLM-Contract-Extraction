"""Evaluation against the master as gold standard: join on (doc ID, normalised unit), comparison per field class."""

import re
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook

from normalize import all_dates, doc_id, norm_share, parse_date, to_number
from schema import SENTINEL
from xlsx_writer import HEADER_ROW, SHEET

NUMERIC = ["M", "R", "T", "U", "V", "W", "X", "Y"]
# The master marks absence inconsistently; all variants count as one class "absent".
_ABSENT = re.compile(r"n\.?\s*a\.?\b.*|nicht ermittelbar.*|nicht vorhanden.*|-+", re.I)

_PREFIX = {"TOP": "W", "WOHNUNG": "W", "ABSTELLPLATZ": "AP", "STELLPLATZ": "AP",
           "PARKPLATZ": "AP", "GARAGE": "G", "LAGER": "L"}
_STOPLIST = {"geb", "geboren", "wohnhaft", "und", "sowie", "herr", "frau", "dr", "mag", "ing",
             "der", "die", "das", "von", "zu", "in"}


_UNIT_PREFIXES = ("W", "AP", "G", "L")


def norm_designation(unit):
    """Unit designation → (prefix, number): 'Top 12' and 'W 12' mean the same unit.
    A leading share fraction ('148/5110 Anteile, …') is stripped; the rest is tokenised
    into alphabetic/numeric runs, adjacent (alpha, number) token pairs become candidates,
    and alpha tokens map via _PREFIX by prefix match ('Wohnungseigentum' → W). Preferred
    is the first candidate whose mapped prefix is W/AP/G/L, else the first candidate,
    else (cleaned string, None). Example: 'Top 12' → ('W', 12).
    """
    s = re.sub(r"^\s*\d+\s*/\s*\d+\s*(?:ANTEILE?N?)?[\s,]*", "", str(unit or "").upper())
    tokens = re.findall(r"[A-ZÄÖÜ]+|\d+", s)
    candidates = [(next((v for k, v in _PREFIX.items() if a.startswith(k)), a), int(n))
                  for a, n in zip(tokens, tokens[1:])
                  if not a.isdigit() and n.isdigit()]
    for c in candidates:
        if c[0] in _UNIT_PREFIXES:
            return c
    return candidates[0] if candidates else (re.sub(r"[^A-Z0-9ÄÖÜ]", "", s), None)


def _absent(v):
    if v is None:
        return True
    s = str(v).strip()
    return s == "" or s == SENTINEL or bool(_ABSENT.fullmatch(s))


def _tz(v):
    return "".join(c for c in str(v) if c.isdigit())


def _numbers(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v)))


def _dates(v):
    return frozenset(all_dates(str(v)))


def _plz(v):
    m = re.search(r"\b(\d{4})\b", str(v))
    return m.group(1) if m else None


def _persons(v):
    """Deterministic and explainable: set of birth/other dates plus set of name tokens; near-misses
    end up as deviations in the mismatch CSV instead of vanishing into a similarity metric.
    """
    tokens = frozenset(t for t in re.findall(r"[^\W\d_]+", str(v).lower())
                       if len(t) >= 3 and t not in _STOPLIST)
    return (frozenset(all_dates(str(v))), tokens)


def _address(v):
    s = str(v).lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(a, b)
    return re.sub(r"[^a-z0-9]", "", s)


def _date_or_text(v):
    """Per the prompt specification Q may be free text: date if parseable, text comparison otherwise."""
    return parse_date(str(v)) or _address(v)


CLASSES = {**{col: ("zahl", to_number) for col in NUMERIC},
           "B": ("tz", _tz), "I": ("ez_kg", _numbers), "P": ("daten", _dates),
           "K": ("anteil", norm_share), "H": ("plz", _plz),
           "C": ("personen", _persons), "D": ("personen", _persons),
           "G": ("adresse", _address), "Q": ("datum_oder_text", _date_or_text)}
# Z is a free audit/notes column with no comparable target value.


def _rows(ws, from_row=HEADER_ROW + 1):
    out = []
    for r in range(from_row, ws.max_row + 1):
        file = ws[f"A{r}"].value
        if not file:
            continue
        z = {col: ws[f"{col}{r}"].value for col in list(CLASSES) + ["F"]}
        # X sits in the workbook as a formula and is never computed outside Excel.
        if isinstance(z.get("X"), str) and z["X"].startswith("="):
            parts = [to_number(z[k]) for k in ("T", "U", "V", "W") if isinstance(z[k], (int, float))]
            z["X"] = sum(parts) if parts else None
        z["file"], z["doc_id"], z["unit"] = file, doc_id(file), str(z.get("F") or "").strip()
        out.append(z)
    return out


def _pairs(gold, new):
    """Join gold ↔ new on (doc_id, norm_designation); single-unit fallback on doc_id alone.
    Ambiguous gold keys are resolved via the raw unit string or skipped.
    """
    gold_index, gold_per_doc, new_per_doc = {}, {}, {}
    for g in gold:
        key = norm_designation(g["unit"])
        # Keys without a number are non-identifying: they pair only via the
        # single-row fallback or exact raw-string equality, never via the index.
        if key[1] is not None:
            gold_index.setdefault((g["doc_id"], key), []).append(g)
        gold_per_doc.setdefault(g["doc_id"], []).append(g)
    for n in new:
        new_per_doc.setdefault(n["doc_id"], []).append(n)

    pairs, without_gold, ambiguous = [], [], []
    for n in new:
        key = norm_designation(n["unit"])
        candidates = gold_index.get((n["doc_id"], key), []) if key[1] is not None else []
        if not candidates and n["unit"]:
            candidates = [g for g in gold_per_doc.get(n["doc_id"], []) if g["unit"] == n["unit"]]
        if not candidates and len(gold_per_doc.get(n["doc_id"], [])) == 1 and len(new_per_doc[n["doc_id"]]) == 1:
            candidates = gold_per_doc[n["doc_id"]]
        if not candidates:
            without_gold.append(n)
            continue
        if len(candidates) > 1:
            # Never overwrite silently: exact raw string first, otherwise skip.
            exact = [g for g in candidates if g["unit"] == n["unit"]]
            if len(exact) != 1:
                ambiguous.append(n)
                continue
            candidates = exact
        pairs.append((n, candidates[0]))
    return pairs, without_gold, ambiguous


def evaluate(result_path, master_path, approach, ts, out_dir):
    """Compares the freshly appended rows with the master rows of the same deed."""
    m_ws = load_workbook(master_path, data_only=True)[SHEET]
    gold = _rows(m_ws)
    e_ws = load_workbook(result_path, data_only=False)[SHEET]
    # Everything past the first row beyond the master is the product of this run.
    new = _rows(e_ws, from_row=m_ws.max_row + 1)

    pairs, without_gold, ambiguous = _pairs(gold, new)
    print(f"{len(pairs)} of {len(new)} new rows matched against {len(gold)} gold rows")
    if ambiguous:
        print("ambiguous gold keys, skipped:",
              ", ".join(f"{n['doc_id']}/{n['unit']}" for n in ambiguous))
    if without_gold:
        print("not in gold standard:",
              ", ".join(f"{n['doc_id']}/{n['unit'] or '—'}" for n in without_gold))

    # Diagnostic instead of a hard raise: non-empty doc overlap with zero pairs is a
    # legitimate state — e.g. one gold row whose designation yields no number against
    # multiple extracted units — so a raise cannot distinguish a broken join from
    # honest non-comparability.
    gold_docs = {g["doc_id"] for g in gold}
    new_docs = {n["doc_id"] for n in new}
    overlap = sorted(gold_docs & new_docs)
    print(f"gold docs: {sorted(gold_docs)}")
    print(f"new docs:  {sorted(new_docs)}")
    print(f"overlap:   {overlap or '—'}")
    paired = {id(n) for n, _ in pairs}
    ambiguous_ids = {id(n) for n in ambiguous}
    for d in overlap:
        g_rows = [g for g in gold if g["doc_id"] == d]
        n_rows = [n for n in new if n["doc_id"] == d]
        n_pairs = sum(1 for n, _ in pairs if n["doc_id"] == d)
        print(f"doc {d}: {len(g_rows)} gold rows, {len(n_rows)} new rows, {n_pairs} pairs")
        for n in n_rows:
            if id(n) in paired:
                continue
            if id(n) in ambiguous_ids:
                reason = "ambiguous gold key"
            elif len(g_rows) > 1 or len(n_rows) > 1:
                reason = "no key match, no fallback because multiple rows"
            else:
                reason = "no key match"
            print(f"  unmatched new row: {reason}")

    hits, mismatches = [], []
    for n, g in pairs:
        for col, (comparator, norm) in CLASSES.items():
            gv, nv = g.get(col), n.get(col)
            if _absent(gv) and _absent(nv):
                ok = True
            elif _absent(gv) or _absent(nv):
                ok = False
            elif comparator == "zahl":
                a, b = norm(gv), norm(nv)
                ok = a is not None and b is not None and abs(a - b) <= 0.01
            else:
                ok = norm(gv) == norm(nv)
            hits.append({"field": col, "comparator": comparator, "ok": ok})
            if not ok:
                mismatches.append({"doc_id": n["doc_id"], "unit": n["unit"], "field": col,
                                   "gold": gv, "extracted": nv})

    df = pd.DataFrame(hits)
    if df.empty:
        return pd.DataFrame(columns=["field", "comparator", "compared", "hits", "accuracy"]), None
    acc = (df.groupby(["field", "comparator"])["ok"].agg(compared="size", hits="sum").reset_index())
    acc["accuracy"] = (acc["hits"] / acc["compared"]).round(3)

    path = Path(out_dir) / f"eval_mismatches_{approach}_{ts}.csv"
    pd.DataFrame(mismatches).to_csv(path, index=False)
    return acc, path
