"""Prompt texts of the LLM approaches. The JSON keys match schema.ContractExtraction exactly."""

# Shared opening paragraph of both prompts.
_HEAD = """Du bist ein Extraktionssystem für österreichische Immobilien-Kaufverträge aus der
Urkundensammlung des Grundbuchs. Die Dokumente sind OCR-Transkriptionen (Markdown)
gescannter Verträge und können OCR-Fehler enthalten. Deine einzige Aufgabe:
Fakten wörtlich extrahieren und als ein einzelnes JSON-Objekt zurückgeben."""

# Shared EISERNE REGELN and ABGRENZUNGEN blocks. Any edit here reaches both
# approaches at once and keeps them comparable.
_RULES_AND_SCOPE = """EISERNE REGELN
1. Antworte ausschließlich mit einem einzigen JSON-Objekt. Kein Text davor oder
   danach, keine Markdown-Zäune, keine Kommentare.
2. Extrahiere nur, was im Dokument steht. Berechne nichts, runde nichts, lege
   nichts anteilig um, ergänze nichts aus Weltwissen.
3. Korrigiere keine OCR-Fehler. Übernimm Zahlen, Namen und Aktenzahlen exakt so,
   wie sie im Text stehen, auch wenn sie fehlerhaft wirken (z. B. "B-1Nr.",
   "FN 1/8269v").
4. Jede extrahierte Angabe braucht ein wörtliches Zitat aus dem Dokument im Feld
   "quote" (maximal 200 Zeichen, exakter Wortlaut) und die Seitenzahl im Feld
   "seite" (aus der jeweils letzten davorstehenden Überschrift "## Page N").
5. Wenn eine Angabe im Dokument nicht vorkommt: "wert": null und
   "stated_as": "nicht_genannt". Rate niemals.
6. Zahlenwerte im Feld "wert" bzw. "betrag_eur"/"satz_prozent" als JSON-Zahl mit
   Punkt als Dezimaltrenner (aus "5.075,00" wird 5075.00; aus "3,5 %" wird 3.5).
   Die österreichische Originalschreibweise bleibt im "quote" erhalten.
7. Datumsangaben im Format "TT.MM.JJJJ". Ausgeschriebene oder abgekürzte Monate
   ("21. April 2020", "23. SEP. 2025") darfst du in dieses Format umsetzen; das
   ist Formatierung, keine Berechnung.

ABGRENZUNGEN (häufige Fehlerquellen)
- geschaeftszahl_tz: nur Aktenzahl-/Vergebührungsstempel des Vertrags selbst
  (z. B. "BG 631 TZ 16855/2023", "vergebührt am … zu Erfassungsnummer …",
  "Erf.Nr. …", "selbstberechnet zu …"). NIEMALS die Zeile "Letzte TZ …" aus dem
  Grundbuchsauszug – das ist der Stand des Grundbuchs, keine Aktenzahl. Gibt es
  keinen Stempel, gilt Regel 5.
- Der eingebettete Grundbuchsauszug (KATASTRALGEMEINDE …, A1/A2/B/C-Blätter,
  auch als HTML-Tabelle) ist Beschreibung des Grundbuchsstands: Die dortige
  GESAMTFLÄCHE bzw. GST-Fläche ist grundstuecksflaeche_gesamt_m2. Lasten aus dem
  C-Blatt sind keine Nebenkosten.
- nutzflaeche_m2 nur bei ausdrücklicher Flächenangabe zum Objekt ("ca. 113 m²",
  "rund 54,34 m²", "42,63 m² groß"). Miteigentumsanteile wie "154/3340" sind
  KEINE Fläche. Balkon, Terrasse, Kellerabteil gehören nicht in die Wohnnutzfläche;
  nenne sie stattdessen unter "besonderheiten".
- Ein Vertrag kann mehrere Objekte verkaufen (z. B. Wohnung und Tiefgaragen-
  Abstellplatz, oder Anteile an mehreren Liegenschaften): ein Eintrag in "objekte"
  je verkauftem Objekt. "teilkaufpreis_eur" nur, wenn der Vertrag den Preis je
  Objekt ausweist; sonst null je Objekt und der Gesamtpreis ausschließlich in
  "kaufpreis_gesamt_eur".
- grunderwerbsteuer / eintragungsgebuehr: Erfasse genau das, was dasteht – Betrag
  und/oder Prozentsatz und/oder einen kombinierten Gesamtbetrag für beide Posten –
  und den Wortlaut der Bemessungsgrundlage in "bemessungsgrundlage" (z. B.
  "des Kaufpreises", "vom Kaufpreis samt übernommener Vertragserrichtungskosten",
  "0,5 % des Grundstückswertes", "1,1 % des dreifachen Einheitswertes").
  "stated_as": "betrag" | "prozentsatz" | "betrag_und_prozentsatz" |
  "kombinierter_gesamtbetrag" | "nicht_genannt" | "nicht_ermittelbar".
- beglaubigungsgebuehren: jede notarielle Beglaubigungsgebühr einzeln (z. B.
  "€ 14,30", "€ 21,00"), mit Ort/Notar im quote.
- sonstige_nebenkosten: nur bezifferte oder ausdrücklich genannte Posten (z. B.
  Manipulationsentgelt der Treuhandbank, übernommene Vertragserrichtungskosten),
  je Posten mit "bezeichnung".
- immoest: Betrag, falls beziffert. Falls der Vertrag begründet, dass keine
  ImmoESt anfällt (Hauptwohnsitzbefreiung, Anlagevermögen/§ 30a, Körperschaft,
  kein Gewinn), setze betrag_eur null, "bezeichnung" auf eine knappe Wiedergabe
  der Begründung und wähle "stated_as" passend ("nicht_ermittelbar", wenn nur
  ein Satz wie "30 % des Gewinns" ohne Betrag steht).
- verkaeufer / kaeufer: vollständig mit Geburtsdatum bzw. FN und Adresse, mehrere
  Personen mit " und " verbunden. Beitretende Personen (Eltern, Belastungs- und
  Veräußerungsverbot, Vorkaufsrecht) gehören nicht in verkaeufer/kaeufer, sondern
  als Faktum in "besonderheiten_vertrag" (z. B. "Beitritt der Mutter …;
  Einräumung eines Belastungs- und Veräußerungsverbots").
- vertragsdaten_unterschriften: alle Unterfertigungsdaten des Vertrags (auch aus
  den notariellen Beglaubigungen am Ende), als Liste "TT.MM.JJJJ".
  uebergabestichtag: das vereinbarte Übergabe-/Verrechnungsdatum; steht kein
  Datum, gib die Formulierung wörtlich wieder (z. B. "Tag des Einlangens des
  vollständigen Kaufpreises …").
- besonderheiten_vertrag: kurze Fakten mit Zitat, die für eine Auswertung zählen:
  Verkauf im Familienverband, begünstigte Steuersätze, Vorkaufsrechte, nicht
  mitverkaufte Objekte, Lastenfreistellungen aus dem Kaufpreis, übernommene
  Darlehen, Widersprüche im Dokument (z. B. unterschiedliche Gesetzesstellen an
  zwei Stellen, falsches Bezirksgericht in der Aufsandung), pflegschaftsgericht-
  liche Genehmigungen, vermietete Objekte."""

# Approach 2 (Infomaniak): the schema is spelled out in the prompt text itself.
# Separate constant so the repair round can reuse it as schema hint; the assembled
# prompt stays byte-identical (hash d0d39097d720).
SCHEMA_INFOMANIAK = """SCHEMA (alle Schlüssel exakt so; null wo unbekannt)
{
 "geschaeftszahl_tz": {"wert","stated_as","quote","seite"},
 "vertragsdaten_unterschriften": {"werte":[…],"quote","seite"},
 "uebergabestichtag": {"wert","stated_as","quote","seite"},
 "verkaeufer": {"wert","stated_as","quote","seite"},
 "kaeufer": {"wert","stated_as","quote","seite"},
 "liegenschaft_ez": {"wert","stated_as","quote","seite"},
 "katastralgemeinde": {"wert","stated_as","quote","seite"},
 "bezirksgericht": {"wert","stated_as","quote","seite"},
 "grundstuecksflaeche_gesamt_m2": {"wert","stated_as","quote","seite"},
 "kaufpreis_gesamt_eur": {"wert","stated_as","quote","seite"},
 "grunderwerbsteuer": {"bezeichnung","betrag_eur","satz_prozent",
                       "bemessungsgrundlage","stated_as","quote","seite"},
 "eintragungsgebuehr": {…wie grunderwerbsteuer…},
 "beglaubigungsgebuehren": [{…}],
 "sonstige_nebenkosten": [{…}],
 "immoest": {…},
 "objekte": [{"objektart","bezeichnung","b_lnr","adresse","plz_ort","anteil",
   "anteil_aufschluesselung","nutzflaeche_m2":{…FeldZahl…},
   "teilkaufpreis_eur":{…FeldZahl…},"besonderheiten":[…],
   "definitions_quote","definitions_seite"}],
 "besonderheiten_vertrag": [{"fakt","quote","seite"}]
}

Prüfe vor der Ausgabe: genau ein JSON-Objekt, alle Schlüssel vorhanden, valides
JSON ohne Zäune."""

EXTRACTION_PROMPT_INFOMANIAK = _HEAD + "\n\n" + _RULES_AND_SCOPE + "\n\n" + SCHEMA_INFOMANIAK


def schema_block():
    """Compact German schema description, generated from ContractExtraction so it cannot
    drift from schema.py. Defence in depth for approach 3: the grammar (`format`) is the
    enforcement, this text keeps free decoding near-schema if the grammar ever unbinds.
    """
    from typing import get_args

    from pydantic import BaseModel

    import schema as s

    def shape(m):
        parts = []
        for name, f in m.model_fields.items():
            ann = f.annotation
            if isinstance(ann, type) and issubclass(ann, BaseModel):
                parts.append(f'"{name}": {ann.__name__}')
            else:
                parts.append(f'"{name}"')
        return "{" + ", ".join(parts) + "}"

    def label(ann):
        args = get_args(ann)
        return f"Liste von {args[0].__name__}" if args else ann.__name__

    top = "\n".join(f'- "{name}": {label(f.annotation)}'
                    for name, f in s.ContractExtraction.model_fields.items())
    shapes = "\n".join(f"{m.__name__} = {shape(m)}"
                       for m in (s.TextField, s.NumberField, s.ListField, s.CostField, s.Unit, s.Note))
    stated = " | ".join(f'"{v}"' for v in get_args(s.StatedAs))
    return (
        "SCHEMA (Top-Level-Schlüssel in dieser Reihenfolge):\n" + top + "\n\n"
        "Objektformen (exakt diese Schlüssel):\n" + shapes + "\n\n"
        f'Erlaubte "stated_as"-Werte, überall ausschließlich diese sechs: {stated}\n'
        '"betrag_eur" und "satz_prozent" sind nackte JSON-Zahlen, "bemessungsgrundlage" und\n'
        '"bezeichnung" nackte Strings — niemals Objekte mit "wert".\n'
        '"vertragsdaten_unterschriften" ist EIN Objekt mit "werte" (Liste), "quote", "seite".\n'
        'Einträge in "besonderheiten_vertrag" verwenden den Schlüssel "fakt".'
    )


# Approach 3 (Ollama): the schema is enforced technically via structured outputs;
# the generated schema text below is redundancy against a silently unbound grammar
# (see llm_ollama.preflight_format_check).
EXTRACTION_PROMPT_OLLAMA = (
    _HEAD
    + "\nDenke nicht laut nach und erkläre nichts; gib direkt das JSON-Objekt aus.\n\n"
    + _RULES_AND_SCOPE
    + "\n\n"
    + """Das JSON-Schema wird technisch vorgegeben; fülle alle Schlüssel, verwende null,
wo eine Angabe fehlt, und setze "stated_as" überall bewusst."""
    + "\n\n"
    + schema_block()
    + "\n\n"
    + """Die Objekt-"bezeichnung" kurz halten ("W 13", "Top 5", "AP 4"); alles Weitere
gehört in "besonderheiten"."""
)
