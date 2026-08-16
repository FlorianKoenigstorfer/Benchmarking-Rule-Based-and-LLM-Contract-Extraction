"""Deterministic plausibility checks. Every violation appends a '[PRÜFEN: …]' flag to the row."""

import re

from derive import EBG_RATE, GREST_RATE, stufentarif
from normalize import norm_share

TOLERANCE = 1.00   # rounding leeway of notarial software, in EUR


def validate_rows(ex, rows):
    """Checks tax rates, sum logic, dates and shares; adds flags in place."""
    grest_rate = ex.grunderwerbsteuer.satz_prozent
    family = any("familienverband" in b.fakt.lower() or "begünstigt" in b.fakt.lower()
                 for b in ex.besonderheiten_vertrag)
    ebg_base = (ex.eintragungsgebuehr.bemessungsgrundlage or "").lower()
    # An amount based on Einheitswert/Grundstückswert is not comparable to 1.1 % of the price.
    ebg_foreign_base = any(w in ebg_base for w in ("einheitswert", "grundstückswert", "grundstueckswert"))

    for z in rows:
        kp, t, u = z["price"], z["t"], z["u"]
        if kp and t is not None:
            # Tiered check: stated rate, then standard rate, then Stufentarif — only then flag.
            if grest_rate is not None and abs(t - grest_rate / 100 * kp) <= TOLERANCE:
                pass
            elif abs(t - GREST_RATE * kp) <= TOLERANCE:
                pass
            elif abs(t - stufentarif(kp)) <= TOLERANCE:
                z["notes"].append("entspricht Stufentarif § 7 Abs 1 Z 2 lit a GrEStG")
            else:
                text = f"[PRÜFEN: GrESt {t:.2f} weicht von 3,5 % der Basis {kp:.2f} ab"
                if family:
                    text += ("; bei Familienverband/Begünstigung ist die gesetzliche Basis womöglich der "
                             "Grundstückswert, den der Vertrag nicht nennt und die Prüfung nicht nachrechnen kann")
                z["flags"].append(text + "]")
        if kp and u is not None and not ebg_foreign_base and abs(u - EBG_RATE * kp) > TOLERANCE:
            z["flags"].append(f"[PRÜFEN: Eintragungsgebühr {u:.2f} weicht von 1,1 % der Basis {kp:.2f} ab]")
        # X sums T..W — without T or U the sum is silently too small.
        if (z["v"] or z["w"]) and (t is None or u is None):
            z["flags"].append("[PRÜFEN: Summe der Nebenkosten unvollständig, T oder U fehlt]")
        share = z["unit"].anteil
        if share and norm_share(share) is None:
            z["flags"].append(f"[PRÜFEN: Anteil '{share}' nicht als Bruch lesbar]")

    # Per the prompt specification the Übergabestichtag may be free text — check real dates only.
    handover = ex.uebergabestichtag.wert
    dates = ex.vertragsdaten_unterschriften.werte + (
        [handover] if handover and re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", handover) else [])
    for d in dates:
        year = int(d[-4:]) if re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", d or "") else None
        if year is None or not 1990 <= year <= 2030:
            for z in rows:
                z["flags"].append(f"[PRÜFEN: Datum '{d}' unplausibel]")
            break
    return rows


def is_content_duplicate(hash_value, seen):
    """True if the same deed content was already processed (same deed, two document IDs)."""
    if hash_value in seen:
        return True
    seen.add(hash_value)
    return False


def soft_duplicate_flag(ex, existing):
    """Same parties/EZ/price/date as an existing row → write it, but flag it."""
    date = ex.vertragsdaten_unterschriften.werte[0] if ex.vertragsdaten_unterschriften.werte else None
    key = (_k(ex.verkaeufer.wert), _k(ex.kaeufer.wert), ex.liegenschaft_ez.wert,
           ex.kaufpreis_gesamt_eur.wert, date)
    if not any(key[:2]) or key[3] is None:
        return None
    for v in existing:
        if (_k(v.get("verkaeufer")), _k(v.get("kaeufer")), v.get("ez"), v.get("price"), v.get("date")) == key:
            return f"[PRÜFEN: möglicherweise inhaltsgleich mit bestehender Zeile {v.get('tz')}]"
    return None


def _k(text):
    return " ".join(str(text).lower().split()) if text else None
