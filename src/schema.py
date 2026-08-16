"""Shared data model of all approaches (rule-based + LLM)."""

from typing import Literal

from pydantic import BaseModel

# Exactly this text goes into mandatory columns when nothing was found/derivable.
SENTINEL = "Data point could not be found. Please check the related MD file and/or the original PDF file."

StatedAs = Literal[
    "betrag",
    "prozentsatz",
    "betrag_und_prozentsatz",
    "kombinierter_gesamtbetrag",
    "nicht_genannt",
    "nicht_ermittelbar",
]


class TextField(BaseModel):
    wert: str | None = None
    stated_as: StatedAs = "nicht_genannt"
    quote: str | None = None
    seite: int | None = None


class NumberField(BaseModel):
    wert: float | None = None
    stated_as: StatedAs = "nicht_genannt"
    quote: str | None = None
    seite: int | None = None


class ListField(BaseModel):
    werte: list[str] = []
    quote: str | None = None
    seite: int | None = None


class CostField(BaseModel):
    """Cost position: amount and/or rate plus the Bemessungsgrundlage verbatim."""

    bezeichnung: str | None = None
    betrag_eur: float | None = None
    satz_prozent: float | None = None
    bemessungsgrundlage: str | None = None
    stated_as: StatedAs = "nicht_genannt"
    quote: str | None = None
    seite: int | None = None


class Unit(BaseModel):
    """One sold Wohnungseigentumsobjekt = one row in Objekte_gesamt."""

    objektart: str | None = None
    bezeichnung: str | None = None
    b_lnr: str | None = None
    adresse: str | None = None
    plz_ort: str | None = None
    anteil: str | None = None
    anteil_aufschluesselung: str | None = None
    nutzflaeche_m2: NumberField = NumberField()
    teilkaufpreis_eur: NumberField = NumberField()
    besonderheiten: list[str] = []
    definitions_quote: str | None = None
    definitions_seite: int | None = None


class Note(BaseModel):
    fakt: str
    quote: str | None = None
    seite: int | None = None


class ContractExtraction(BaseModel):
    geschaeftszahl_tz: TextField = TextField()
    vertragsdaten_unterschriften: ListField = ListField()  # date format "TT.MM.JJJJ"
    uebergabestichtag: TextField = TextField()
    verkaeufer: TextField = TextField()
    kaeufer: TextField = TextField()
    liegenschaft_ez: NumberField = NumberField()
    katastralgemeinde: TextField = TextField()
    bezirksgericht: TextField = TextField()
    grundstuecksflaeche_gesamt_m2: NumberField = NumberField()
    kaufpreis_gesamt_eur: NumberField = NumberField()
    grunderwerbsteuer: CostField = CostField()
    eintragungsgebuehr: CostField = CostField()
    beglaubigungsgebuehren: list[CostField] = []
    sonstige_nebenkosten: list[CostField] = []
    immoest: CostField = CostField()
    objekte: list[Unit] = []
    besonderheiten_vertrag: list[Note] = []
