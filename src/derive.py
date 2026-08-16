"""Derivation of the row values (price, GrESt, Eintragungsgebühr, ancillary costs) — identical for all approaches."""

from schema import Unit

GREST_RATE = 0.035   # standard rate § 7 Abs 1 Z 3 GrEStG
EBG_RATE = 0.011     # TP 9 lit b Z 1 GGG, registration of ownership
STUFENTARIF = ((250_000, 0.005), (150_000, 0.02), (None, 0.035))


def stufentarif(base):
    """Stufentarif § 7 Abs 1 Z 2 lit a GrEStG (family circle per § 26a Abs 1 Z 1 GGG).
    Not applied in derive; validate consumes it as one plausibility tier.
    """
    amount, rest = 0.0, base
    for limit, rate in STUFENTARIF:
        tier = rest if limit is None else min(rest, limit)
        amount += tier * rate
        rest -= tier
        if rest <= 0:
            break
    return round(amount, 2)


def _tax_base(field, price, ex):
    """Bemessungsgrundlage from the wording → (base, note, flag). None = base not stated in the contract."""
    text = (field.bemessungsgrundlage or "").lower()
    if "einheitswert" in text or "grundstückswert" in text or "grundstueckswert" in text:
        return None, None, None   # Grundstückswert/Einheitswert appear nowhere in the contract
    if price is None:
        return None, None, None
    if "vertragserrichtungskosten" in text or "samt übernommener" in text:
        addition = sum(k.betrag_eur for k in ex.sonstige_nebenkosten
                       if k.betrag_eur and "vertragserrichtung" in (k.bezeichnung or "").lower())
        if addition:
            return price + addition, f"Bemessungsgrundlage = Kaufpreis + Vertragserrichtungskosten ({addition:.2f})", None
        return price, None, ("[PRÜFEN: Bemessungsgrundlage nennt Vertragserrichtungskosten, "
                             "im Vertrag nicht beziffert — nur Kaufpreis angesetzt]")
    return price, None, None


def _cost(field, statutory_rate, price, ex, n_units, i, parts):
    """Decision tree for T (GrESt) and U (Eintragungsgebühr). None → sentinel in the writer."""
    notes, flags = [], []
    amount = field.betrag_eur
    if field.stated_as == "kombinierter_gesamtbetrag" and amount is not None:
        amount = round(amount * statutory_rate / (GREST_RATE + EBG_RATE), 2)
        notes.append("aus kombiniertem Gesamtbetrag im gesetzlichen Verhältnis 3,5 : 1,1 aufgeteilt")
        flags.append("[PRÜFEN: GrESt und Eintragungsgebühr nur als Gesamtbetrag genannt; "
                     "die Aufteilung 3,5 : 1,1 unterstellt den Normaltarif]")

    base, base_note, base_flag = _tax_base(field, price, ex)
    rate = (field.satz_prozent / 100) if field.satz_prozent else None

    # 1 amount stated
    if amount is not None:
        if n_units == 1:
            return amount, notes, flags
        # 3 total amount over several units with stated partial prices → exactly proportional:
        # the STATED amount is apportioned, the last row carries the rounding remainder,
        # so the parts sum exactly to the stated amount.
        if base is not None and all(t is not None for t in parts):
            notes.append("aus Gesamtbetrag exakt proportional zum Teilkaufpreis aufgeteilt")
            shares = [round(amount * t / sum(parts), 2) for t in parts[:-1]]
            if i < n_units - 1:
                return shares[i], notes, flags
            return round(amount - sum(shares), 2), notes, flags
        flags.append("[PRÜFEN: Gesamtbetrag für mehrere Objekte, keine Aufteilung möglich]")
        if i == 0:
            notes.append("Gesamtbetrag in der ersten Objektzeile ausgewiesen")
            return amount, notes, flags
        return None, notes, flags

    # 2 rate only, base derivable
    if rate is not None and base is not None:
        notes.append("berechnet aus Satz")
        if base_note:
            notes.append(base_note)
        if base_flag:
            flags.append(base_flag)
        return round(rate * base, 2), notes, flags

    # 4 rate on a base the contract does not quantify
    if rate is not None and base is None and field.bemessungsgrundlage:
        flags.append(f"[PRÜFEN: Bemessungsgrundlage '{field.bemessungsgrundlage}' nicht im Vertrag beziffert]")
        return None, notes, flags

    # 5 nothing found
    return None, notes, flags


def derive_rows(ex):
    """One row per unit with derived amounts, notes and flags."""
    units = ex.objekte or [Unit()]
    total = ex.kaufpreis_gesamt_eur.wert
    parts = [o.teilkaufpreis_eur.wert for o in units]
    certification = sum(k.betrag_eur for k in ex.beglaubigungsgebuehren if k.betrag_eur) or None
    other = sum(k.betrag_eur for k in ex.sonstige_nebenkosten if k.betrag_eur) or None

    rows = []
    for i, o in enumerate(units):
        notes, flags = [], []
        price = parts[i] if parts[i] is not None else total
        if len(units) > 1 and parts[i] is None and total is not None:
            flags.append("[PRÜFEN: Gesamtpreis für mehrere Objekte, keine Aufteilung im Vertrag]")
        t, n1, f1 = _cost(ex.grunderwerbsteuer, GREST_RATE, price, ex, len(units), i, parts)
        u, n2, f2 = _cost(ex.eintragungsgebuehr, EBG_RATE, price, ex, len(units), i, parts)
        rows.append({
            "unit": o,
            "price": price,
            "t": t,
            "u": u,
            # Beglaubigungsgebühren accrue per deed, not per unit → first row only.
            "v": certification if i == 0 else None,
            "w": other if i == 0 else None,
            # ImmoESt is levied per deed as well → first row only, otherwise a
            # column-wise total over the workbook double-counts it.
            "y": ex.immoest.betrag_eur if i == 0 else None,
            "notes": notes + n1 + n2,
            "flags": flags + f1 + f2,
        })
    return rows
