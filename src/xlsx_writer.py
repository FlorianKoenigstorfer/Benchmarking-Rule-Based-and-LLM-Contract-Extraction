"""Writes result rows into a COPY of the master workbook. The master is never touched."""

import shutil
from copy import copy
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.styles import PatternFill
from openpyxl.utils import get_column_letter

from normalize import doc_id, to_number
from schema import SENTINEL

SHEET = "Objekte_gesamt"
LOG_SHEET = "Verarbeitungslog"
HEADER_ROW = 1
AUTO_PREFIX = "Automatisch extrahiert"
GREY = PatternFill("solid", fgColor="FFF2F2F2")
# Mandatory columns per the sentinel policy: empty is not a valid state here.
REQUIRED = ["B", "C", "D", "G", "I", "K", "M", "P", "R", "T", "U"]
LOG_HEADER = ["Zeitpunkt", "Datei", "Doc-ID", "SHA-256(12)", "Ansatz", "Engine/Modell", "Prompt-Hash",
              "Status", "#Objekte", "#Flags", "Dauer s", "Tokens in/out", "Kosten",
              "Versuche", "done_reason"]


def copy_master(master_path, out_dir, approach, ts):
    """Only ever read the master; output always goes to a new file in /data/out."""
    target = Path(out_dir) / f"Kaufvertraege_Auswertung_{approach}_{ts}.xlsx"
    shutil.copy2(master_path, target)
    return target


def existing_rows(ws):
    """Existing data rows as dicts — basis for idempotency, soft duplicates and evaluation."""
    out = []
    for r in range(HEADER_ROW + 1, ws.max_row + 1):
        file = ws[f"A{r}"].value
        if not file:
            continue
        location = str(ws[f"I{r}"].value or "")
        ez = None
        for part in location.replace(",", " ").split():
            if part.isdigit():
                ez = float(part)
                break
        p = str(ws[f"P{r}"].value or "")
        out.append({
            "row": r, "file": file, "doc_id": doc_id(file), "unit": str(ws[f"F{r}"].value or "").strip(),
            "tz": ws[f"B{r}"].value, "verkaeufer": ws[f"C{r}"].value, "kaeufer": ws[f"D{r}"].value,
            "ez": ez, "price": to_number(ws[f"R{r}"].value),
            "date": p.split(" / ")[0].strip() if p else None,
            "auto": str(ws[f"Z{r}"].value or "").startswith(AUTO_PREFIX),
        })
    return out


def _template_row(ws):
    """The last existing data row serves as the style template for new rows."""
    for r in range(ws.max_row, HEADER_ROW, -1):
        if ws[f"A{r}"].value:
            return r
    return None


def _note(ex, z, approach, engine, iso):
    parts = [f"{AUTO_PREFIX} (Ansatz {approach}, {engine}, {iso})."]
    parts += z["unit"].besonderheiten
    parts += [b.fakt for b in ex.besonderheiten_vertrag]
    if ex.immoest.betrag_eur == 0 and ex.immoest.bezeichnung:
        parts.append(f"ImmoESt: {ex.immoest.bezeichnung}")
    parts += z["notes"]
    parts += z["flags"]
    return " ".join(t.strip() for t in parts if t)


def append_contract(ws, ex, rows, file, approach, engine, iso, extra_flags=(), existing=None):
    """Appends one row per unit. Returns (rows written, units skipped).
    `existing` avoids re-reading the sheet when the rows are already loaded.
    """
    template = _template_row(ws)
    if existing is None:
        existing = existing_rows(ws)
    # Only rows produced automatically block a re-run. Hand-curated master rows are
    # the gold standard of the evaluation and must not suppress the extraction.
    known = {(v["doc_id"], v["unit"]) for v in existing if v["auto"]}
    did = doc_id(file)
    signatures = ex.vertragsdaten_unterschriften.werte
    p = " / ".join(signatures) + (" (Unterzeichnungen)" if len(signatures) > 1 else "")
    location_parts = [f"EZ {int(ex.liegenschaft_ez.wert)}" if ex.liegenschaft_ez.wert else None,
                      f"KG {ex.katastralgemeinde.wert}" if ex.katastralgemeinde.wert else None,
                      f"BG {ex.bezirksgericht.wert}" if ex.bezirksgericht.wert else None]
    location = ", ".join(t for t in location_parts if t)

    written, skipped = 0, 0
    for z in rows:
        o = z["unit"]
        if (did, (o.bezeichnung or "").strip()) in known:
            skipped += 1
            continue
        z["flags"].extend(extra_flags)
        r = ws.max_row + 1
        values = {
            "A": file, "B": ex.geschaeftszahl_tz.wert, "C": ex.verkaeufer.wert, "D": ex.kaeufer.wert,
            "E": o.objektart, "F": o.bezeichnung, "G": o.adresse, "H": o.plz_ort, "I": location,
            "J": o.b_lnr, "K": o.anteil, "L": o.anteil_aufschluesselung, "M": o.nutzflaeche_m2.wert,
            "O": ex.grundstuecksflaeche_gesamt_m2.wert, "P": p, "Q": ex.uebergabestichtag.wert,
            "R": z["price"], "T": z["t"], "U": z["u"], "V": z["v"], "W": z["w"],
            "Y": z["y"], "Z": _note(ex, z, approach, engine, iso),
        }
        for col in (get_column_letter(i) for i in range(1, 27)):
            value = values.get(col)
            # A missing town in H stays empty instead of the sentinel.
            if value in (None, "") and col in REQUIRED:
                value = SENTINEL
            cell = ws[f"{col}{r}"]
            if template:
                cell._style = copy(ws[f"{col}{template}"]._style)
            cell.value = value
            cell.fill = GREY
        # Only set formulas when the referenced values are numeric — otherwise #WERT! in the workbook.
        if isinstance(values["M"], (int, float)):
            ws[f"S{r}"] = f"=R{r}/M{r}"
        if ex.liegenschaft_ez.wert == 65:
            # The factor 1.83 comes from the Nutzwertgutachten of EZ 65 and applies only there.
            ws[f"N{r}"] = f"=K{r}/1.83"
        ws[f"X{r}"] = f"=SUM(T{r}:W{r})" if isinstance(values["T"], (int, float)) and isinstance(values["U"], (int, float)) else SENTINEL
        ws.row_dimensions[r].height = 120
        written += 1

    if written:
        ws.auto_filter.ref = f"A{HEADER_ROW}:Z{ws.max_row}"
    return written, skipped


def log_entry(wb, row):
    """One log row per input file; the sheet is created on demand.
    The header is located by content — max_row lies on pre-existing empty sheets
    (openpyxl reports 1 even when A1 is empty), which used to push it into row 2.
    """
    ws = wb[LOG_SHEET] if LOG_SHEET in wb.sheetnames else wb.create_sheet(LOG_SHEET)
    header = next((r for r in range(1, min(ws.max_row, 10) + 1)
                   if ws[f"A{r}"].value == "Zeitpunkt"), None)
    if header is None:
        if any(c.value is not None for c in ws[1]):
            ws.insert_rows(1)
        for i, name in enumerate(LOG_HEADER, 1):
            ws.cell(row=1, column=i, value=name)
    ws.append([row.get(k, "") for k in LOG_HEADER])


def open_workbook(path):
    wb = load_workbook(path)
    return wb, wb[SHEET]
