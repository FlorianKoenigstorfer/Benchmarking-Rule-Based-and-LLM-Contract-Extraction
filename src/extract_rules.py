"""Approach 1: deterministic extraction from the OCR Markdown into ContractExtraction."""

import re

from normalize import _NUMBER, all_dates, norm_share, parse_amount, parse_percent
from schema import ContractExtraction, CostField, ListField, Note, NumberField, TextField, Unit

ENGINE = "regelbasiert (extract_rules.py)"

_PAGE = re.compile(r"^##\s*Page\s*(\d+)", re.M)
# Three observed clause-numbering styles: Roman, section sign, word ordinals.
_CLAUSE = re.compile(
    r"^#{0,6}\s*(?:"
    r"[IVXL]{1,6}\s*\.[^\n]{0,90}"
    r"|§\s*\d{1,2}[^\n]{0,90}"
    r"|(?:Erstens|Zweitens|Drittens|Viertens|Fünftens|Sechstens|Siebentens|Achtens|Neuntens|Zehntens|Elftens|Zwölftens)\s*:[^\n]{0,90}"
    r")\s*$",
    re.M,
)
_MONEY = re.compile(
    r"(?:€|EUR\b|EURO\b|Euro\b)\s*\**\s*(" + _NUMBER + r")"
    r"|(" + _NUMBER + r")\s*\**\s*(?:€|EUR\b|Euro\b|,--)"
)
# OCR regularly mangles B-LNR (l/I/1 swapped, stray spaces).
_BLNR = re.compile(r"(?:B-?\s?[LlI1]\s?[Nn]r|BLNr|B-LNR)\.?\s*:?\s*(\d[\d ]{0,5})", re.I)
_UNIT_CODE = re.compile(r"\b(W|AP|B|G|L)\s*[-/ ]?\s*(\d{1,3})\b")
_FRACTION = re.compile(r"\b\d{1,6}\s*/\s*\d{2,6}\b")
_ADDRESS = re.compile(r"\b([A-ZÄÖÜ][\wÄÖÜäöüß.\- ]{2,40}(?:straße|strasse|gasse|weg|platz|allee|ring|zeile)\s*\d+[a-zA-Z]?)")
# Postcode: four digits only, on the same line and not part of a TZ or a year.
_PLZ = re.compile(r"(?<![\d/.])(\d{4})(?!\d)[ ]{1,3}([A-ZÄÖÜ][\wÄÖÜäöüß.\-]+(?: [A-ZÄÖÜ][\wÄÖÜäöüß.\-]+)?)")

_TAX_BASES = [
    r"des dreifachen Einheitswert\w*[^.,;)\n]{0,60}",
    r"des Einheitswert\w*[^.,;)\n]{0,60}",
    r"des Grundst[üu]ckswert\w*[^.,;)\n]{0,60}",
    r"des Kaufpreises samt [^.,;)\n]{0,90}",
    r"samt [üu]bernommener Vertragserrichtungskosten",
    r"des Kaufpreises",
    r"der Bemessungsgrundlage[^.,;)\n]{0,60}",
]
_CONTRACT_KEYWORDS = [
    "Wohnungsgebrauchsrecht", "Wohnrecht", "Fruchtgenuss", "Belastungs- und Veräußerungsverbot",
    "Vorkaufsrecht", "Wiederkaufsrecht", "Dienstbarkeit", "Servitut", "Pfandrecht",
    "Treuhand", "Bauträgervertrag", "Superädifikat", "Baurecht", "Mietvertrag",
    "Hauptwohnsitzbefreiung", "Vorbehalt", "Rangordnung", "Aufsandungserklärung",
]
_UNIT_KEYWORDS = ["Kellerabteil", "Keller", "Terrasse", "Balkon", "Loggia", "Garten", "Zubehör", "Abstellplatz"]
_UNIT_TYPE = {"W": "Wohnung", "AP": "Abstellplatz", "G": "Garage", "L": "Lager", "B": "Geschäftslokal"}


# ---------------------------------------------------------------- helpers

def engine():
    return ENGINE


def page_index(md):
    """Offsets of the '## Page N' marks; without marks everything counts as page 1."""
    hits = [(m.start(), int(m.group(1))) for m in _PAGE.finditer(md)]
    return hits or [(0, 1)]


def page_at(index, pos):
    nr = index[0][1]
    for off, n in index:
        if off <= pos:
            nr = n
        else:
            break
    return nr


def clauses(md):
    """(title, start, end) per contract clause — numbering style does not matter."""
    marks = [(m.group(0).strip(), m.start()) for m in _CLAUSE.finditer(md)]
    out = []
    for i, (title, start) in enumerate(marks):
        end = marks[i + 1][1] if i + 1 < len(marks) else len(md)
        out.append((title, start, end))
    return out


def clause_text(md, *keywords):
    """Text of the first clause whose title contains one of the keywords (whole document otherwise)."""
    for title, start, end in clauses(md):
        if any(s.lower() in title.lower() for s in keywords):
            return md[start:end], start
    return md, 0


def quote_at(md, start, end):
    """Verbatim quote of the matched line, whitespace normalised, max. 200 characters."""
    a = md.rfind("\n", 0, start) + 1
    b = md.find("\n", end)
    b = len(md) if b == -1 else b
    return " ".join(md[a:b].split())[:200]


_COST_KEYWORDS = (r"Grunderwerb|Eintragungsgeb|Beglaubigung|Vertragserrichtung|Treuhand|"
                  r"Immobilienertrag|ImmoESt|Barauslagen|Honorar|Selbstberechnung|Eingabegeb")


def window(md, start, length=400):
    """Text window from the match position, cut off before the next independent cost statement.
    Without the cut, one cost position attracts the amount of the following line.
    """
    text = md[start:start + length]
    for m in re.finditer(_COST_KEYWORDS, text[1:], re.I):
        p = m.start() + 1
        if re.search(r"\n|\.\s", text[max(0, p - 40):p]):
            return text[:p]
    return text


def money(text):
    """First monetary amount in the text (tolerates €/EUR, ',--', bold markers)."""
    m = _MONEY.search(text)
    if not m:
        return None, None
    return parse_amount(m.group(1) or m.group(2)), m


def _first(md, pattern, flags=re.I):
    m = re.search(pattern, md, flags)
    return m


def _text_field(md, idx, pattern, group=1):
    m = _first(md, pattern)
    if not m:
        return TextField()
    return TextField(wert=" ".join(m.group(group).split()), stated_as="betrag",
                     quote=quote_at(md, m.start(), m.end()), seite=page_at(idx, m.start()))


# ---------------------------------------------------------------- single fields

def case_number(md, idx):
    """Only the fee/TZ stamp of the deed itself. 'Letzte TZ' is land-register state — a classic false hit."""
    for pattern in (r"((?:BG\s*\d{1,4}\s*)?TZ\s*\d[\d ]{0,10}\s*/\s*\d{4})",
                    r"(?:zu\s+)?Erfassungsnummer\s*:?\s*([\w./\- ]{4,40})",
                    r"Erf\.?\s?-?\s?Nr\.?\s*:?\s*([\w./\- ]{4,40})"):
        for m in re.finditer(pattern, md, re.I):
            line = quote_at(md, m.start(), m.end())
            if "letzte tz" in line.lower():
                continue
            return TextField(wert=" ".join(m.group(1).split()), stated_as="betrag",
                             quote=line, seite=page_at(idx, m.start()))
    return TextField()


def signature_dates(md, idx):
    """Dates from signature/certification blocks, not every date in the contract."""
    hits, quote, page = [], None, None
    for m in re.finditer(r",\s*am\s|Unterschrift|unterfertigt|unterzeichnet|beglaubigt", md, re.I):
        window_text = md[m.start():m.start() + 200]
        for d in all_dates(window_text):
            if d not in hits:
                hits.append(d)
                if quote is None:
                    quote, page = quote_at(md, m.start(), m.end()), page_at(idx, m.start())
    return ListField(werte=hits, quote=quote, seite=page)


def handover(md, idx):
    for pattern in (r"[ÜU]bergabestichtag[^\n]{0,120}", r"[ÜU]bergabe[^\n]{0,120}", r"Stichtag[^\n]{0,120}"):
        for m in re.finditer(pattern, md, re.I):
            d = all_dates(m.group(0))
            if d:
                return TextField(wert=d[0], stated_as="betrag", quote=quote_at(md, m.start(), m.end()),
                                 seite=page_at(idx, m.start()))
    return TextField()


def party(md, idx, role):
    """Name before the role marker ('… im Folgenden kurz "Verkäufer"'). Often stays empty — baseline."""
    pattern = r"(?:als|im Folgenden|kurz|nachstehend)\s+[„\"']?\s*(?:%s)" % role
    for m in re.finditer(pattern, md, re.I):
        a = md.rfind("\n", 0, m.start()) + 1
        raw = " ".join(md[a:m.start()].split())
        raw = re.split(r"(?:^|\s)(?:und|sowie)\s+(?=[A-ZÄÖÜ])", raw)[-1].strip(" ,;-–")
        if 3 <= len(raw) <= 200:
            return TextField(wert=raw, stated_as="betrag", quote=quote_at(md, a, m.end()),
                             seite=page_at(idx, m.start()))
    return TextField()


def _number_field(md, idx, pattern, group=1):
    m = _first(md, pattern)
    if not m:
        return NumberField()
    return NumberField(wert=parse_amount(m.group(group)), stated_as="betrag",
                       quote=quote_at(md, m.start(), m.end()), seite=page_at(idx, m.start()))


def total_area(md, idx):
    """GESAMTFLÄCHE/GST-Fläche from the A1 block — even when transcribed as <table> HTML."""
    pattern = (r"(?:GESAMTFL[ÄA]CHE|Gesamtfl[äa]che|GST-Fl[äa]che|Fl[äa]che gesamt)"
               r"(?:\s|<[^>]{0,40}>|[:|.\-])*?(" + _NUMBER + r")")
    return _number_field(md, idx, pattern)


def purchase_price(md, idx):
    for pattern in (r"Gesamtkaufpreis[^\n]{0,160}", r"(?:Bar)?[Kk]aufpreis(?:\s+von|\s+in\s+H[öo]he\s+von|\s+betr[äa]gt)?[^\n]{0,160}"):
        for m in re.finditer(pattern, md):
            amount, _ = money(m.group(0))
            if amount:
                return NumberField(wert=amount, stated_as="betrag", quote=quote_at(md, m.start(), m.end()),
                                   seite=page_at(idx, m.start()))
    return NumberField()


def cost_field(md, idx, kw, designation, partner_kw=None):
    """Amount and/or rate plus the Bemessungsgrundlage verbatim."""
    for m in re.finditer(kw, md, re.I):
        f = window(md, m.start())
        amount, _ = money(f)
        rate = parse_percent(f)
        if amount is None and rate is None:
            continue
        base = None
        for b in _TAX_BASES:
            bm = re.search(b, f, re.I)
            if bm:
                base = " ".join(bm.group(0).split())
                break
        # A single amount covering GrESt AND Eintragungsgebühr cannot be attributed.
        combined = bool(partner_kw and amount is not None and re.search(partner_kw, f, re.I)
                        and len(_MONEY.findall(f)) == 1)
        if combined:
            state = "kombinierter_gesamtbetrag"
        elif amount is not None and rate is not None:
            state = "betrag_und_prozentsatz"
        elif amount is not None:
            state = "betrag"
        else:
            state = "prozentsatz"
        return CostField(bezeichnung=designation, betrag_eur=amount, satz_prozent=rate,
                         bemessungsgrundlage=base, stated_as=state,
                         quote=quote_at(md, m.start(), m.end()), seite=page_at(idx, m.start()))
    return CostField(bezeichnung=designation, stated_as="nicht_genannt")


def cost_list(md, idx, kw, exclude=None):
    out = []
    for m in re.finditer(kw, md, re.I):
        f = window(md, m.start(), 250)
        if exclude and re.search(exclude, f, re.I):
            continue
        amount, _ = money(f)
        if amount is None:
            continue
        z = quote_at(md, m.start(), m.end())
        if any(k.quote == z for k in out):
            continue
        out.append(CostField(bezeichnung=" ".join(m.group(0).split()), betrag_eur=amount,
                             satz_prozent=parse_percent(f),
                             stated_as="betrag", quote=z, seite=page_at(idx, m.start())))
    return out


def immoest(md, idx):
    kw = r"Immobilienertrag(?:s)?steuer|ImmoESt"
    for m in re.finditer(kw, md, re.I):
        f = window(md, m.start(), 350)
        amount, _ = money(f)
        if amount is not None:
            return CostField(bezeichnung="Immobilienertragsteuer", betrag_eur=amount,
                             satz_prozent=parse_percent(f), stated_as="betrag",
                             quote=quote_at(md, m.start(), m.end()), seite=page_at(idx, m.start()))
        # An explicit no-tax statement is a statement, not a missing value → 0 with the reasoning.
        exempt = re.search(r"(keine|nicht|befreit|Befreiung|Hauptwohnsitzbefreiung|Altverm[öo]gen)", f, re.I)
        if exempt:
            return CostField(bezeichnung=" ".join(quote_at(md, m.start(), m.end()).split())[:120],
                             betrag_eur=0.0, stated_as="betrag",
                             quote=quote_at(md, m.start(), m.end()), seite=page_at(idx, m.start()))
    return CostField(bezeichnung="Immobilienertragsteuer", stated_as="nicht_genannt")


def contract_notes(md, idx):
    out = []
    for word in _CONTRACT_KEYWORDS:
        m = re.search(re.escape(word), md, re.I)
        if m:
            out.append(Note(fakt=word, quote=quote_at(md, m.start(), m.end()),
                            seite=page_at(idx, m.start())))
    return out


# ---------------------------------------------------------------- units

def units(md, idx):
    """One unit per sold Wohnungseigentumsobjekt (W/AP/B + Top number)."""
    scope, off = clause_text(md, "KAUFGEGENSTAND", "Kaufgegenstand", "VERTRAGSGEGENSTAND")
    anchors = [off + m.start() for m in _UNIT_CODE.finditer(scope)]
    hits, seen, address_local = [], set(), []
    for i, m in enumerate(_UNIT_CODE.finditer(scope)):
        pos = off + m.start()
        # Window: from the line start (the unit type often sits there) to the next unit anchor.
        next_anchor = anchors[i + 1] if i + 1 < len(anchors) else off + len(scope)
        vicinity = md[md.rfind("\n", 0, pos) + 1:min(next_anchor, pos + 400)]
        # Code abbreviations without Wohnungseigentum context are almost always chance hits.
        if not re.search(r"B-?\s?[LlI1]\s?[Nn]r|BLNr|Top|Anteil|Nutzfl|Wohnungseigentum", vicinity, re.I):
            continue
        code, nr = m.group(1).upper(), m.group(2)
        designation = f"{code} {nr}"
        if designation in seen:
            continue
        seen.add(designation)
        # A deed can sell units at several addresses ("Anteile an mehreren Liegenschaften"),
        # so address and postcode cascade per unit: unit window → Kaufgegenstand clause → document.
        address, local = None, False
        for source in (vicinity, scope, md):
            am = _ADDRESS.search(source)
            if am:
                address, local = am.group(1).strip(), source is vicinity
                break
        plz_ort = None
        for source in (vicinity, scope, md):
            pm = _PLZ.search(source)
            if pm:
                plz_ort = f"{pm.group(1)} {pm.group(2).strip()}"
                break
        blnr = _BLNR.search(vicinity)
        share_m = _FRACTION.search(vicinity)
        area = re.search(r"Nutzfl[äa]che[^\d]{0,20}(" + _NUMBER + r")\s*(?:m²|m2|qm)", vicinity, re.I)
        partial = re.search(r"(?:Teilkaufpreis|anteilige[rn]?\s+Kaufpreis|Kaufpreis\s+f[üu]r)[^\n]{0,120}", vicinity, re.I)
        partial_amount = money(partial.group(0))[0] if partial else None
        unit_type = None
        for word, name in (("Wohnung", "Wohnung"), ("Abstellplatz", "Abstellplatz"), ("Garage", "Garage"),
                           ("Gesch[äa]ftslokal", "Geschäftslokal"), ("B[üu]ro", "Büro"), ("Lager", "Lager")):
            if re.search(word, vicinity, re.I):
                unit_type = name
                break
        hits.append(Unit(
            objektart=unit_type or _UNIT_TYPE.get(code),
            bezeichnung=designation,
            b_lnr=blnr.group(1).replace(" ", "") if blnr else None,
            adresse=address,
            plz_ort=plz_ort,
            anteil=norm_share(share_m.group(0)) if share_m else None,
            anteil_aufschluesselung=(" ".join(vicinity.split())[:200]
                                     if len(_FRACTION.findall(vicinity)) > 1 else None),
            nutzflaeche_m2=NumberField(wert=parse_amount(area.group(1)), stated_as="betrag",
                                       quote=quote_at(md, pos, pos + 40), seite=page_at(idx, pos)) if area else NumberField(),
            teilkaufpreis_eur=NumberField(wert=partial_amount, stated_as="betrag",
                                          quote=" ".join(partial.group(0).split())[:200],
                                          seite=page_at(idx, pos)) if partial_amount else NumberField(),
            besonderheiten=[w for w in _UNIT_KEYWORDS if re.search(w, vicinity, re.I)],
            definitions_quote=quote_at(md, pos, pos + 40),
            definitions_seite=page_at(idx, pos),
        ))
        address_local.append(local)
    if hits:
        if len(hits) > 1:
            # With several units, a document-wide address in mandatory column G needs review.
            for unit, local in zip(hits, address_local):
                if unit.adresse and not local:
                    unit.besonderheiten.append("[PRÜFEN: Adresse nicht objektnah gefunden, dokumentweit übernommen]")
        return hits
    # No Wohnungseigentum recognised → one row for the property itself.
    am = _ADDRESS.search(scope) or _ADDRESS.search(md)
    pm = _PLZ.search(scope) or _PLZ.search(md)
    return [Unit(adresse=am.group(1).strip() if am else None,
                 plz_ort=f"{pm.group(1)} {pm.group(2).strip()}" if pm else None,
                 definitions_seite=page_at(idx, off))]


# ---------------------------------------------------------------- entry point

def extract(md):
    """Markdown of a purchase contract → ContractExtraction."""
    idx = page_index(md)
    kg = _text_field(md, idx, r"Katastralgemeinde\s*:?\s*((?:\d{4,5}\s*)?[A-ZÄÖÜ][\wÄÖÜäöüß\-. ]{2,40})")
    if kg.wert is None:
        kg = _text_field(md, idx, r"\bKG\s*:?\s*((?:\d{4,5}\s*)?[A-ZÄÖÜ][\wÄÖÜäöüß\-. ]{2,40})")
    bg = _text_field(md, idx, r"Bezirksgericht\s+([A-ZÄÖÜ][\wÄÖÜäöüß\-/ ]{2,40})")
    if bg.wert is None:
        bg = _text_field(md, idx, r"\bBG\s+([A-ZÄÖÜ][\wÄÖÜäöüß\-/]{2,30})")
    grest = cost_field(md, idx, r"Grunderwerb(?:s)?steuer|GrESt", "Grunderwerbsteuer",
                       partner_kw=r"Eintragungsgeb[üu]hr|Grundbuchseintragungsgeb[üu]hr")
    ebg = cost_field(md, idx, r"(?:Grundbuchs)?[Ee]intragungsgeb[üu]hr", "Eintragungsgebühr",
                     partner_kw=r"Grunderwerb(?:s)?steuer|GrESt")
    return ContractExtraction(
        geschaeftszahl_tz=case_number(md, idx),
        vertragsdaten_unterschriften=signature_dates(md, idx),
        uebergabestichtag=handover(md, idx),
        verkaeufer=party(md, idx, r"Verk[äa]ufer(?:in)?"),
        kaeufer=party(md, idx, r"K[äa]ufer(?:in)?"),
        liegenschaft_ez=_number_field(md, idx, r"\bEZ\s*\.?\s*(\d{1,6})"),
        katastralgemeinde=kg,
        bezirksgericht=bg,
        grundstuecksflaeche_gesamt_m2=total_area(md, idx),
        kaufpreis_gesamt_eur=purchase_price(md, idx),
        grunderwerbsteuer=grest,
        eintragungsgebuehr=ebg,
        beglaubigungsgebuehren=cost_list(md, idx, r"Beglaubigung\w*"),
        sonstige_nebenkosten=cost_list(
            md, idx,
            r"Vertragserrichtung\w*|Treuhand\w*|Barauslagen|Selbstberechnung\w*|Eingabegeb[üu]hr|Honorar",
            exclude=r"Grunderwerb|Eintragungsgeb|Beglaubigung"),
        immoest=immoest(md, idx),
        objekte=units(md, idx),
        besonderheiten_vertrag=contract_notes(md, idx),
    )
