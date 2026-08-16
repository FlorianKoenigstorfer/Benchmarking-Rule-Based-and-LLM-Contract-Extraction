"""Shared mechanics of both LLM clients: fence removal, schema binding, compact repair rounds."""

import json
import re

from schema import ContractExtraction

_FENCE = re.compile(r"^\s*```[a-zA-Z]*\s*|\s*```\s*$")
REPAIR_ROUNDS = 2  # attempts total = 1 + REPAIR_ROUNDS


def parse(raw):
    """Raw response → ContractExtraction. Markdown fences are the most common violation of rule 1."""
    return ContractExtraction.model_validate(json.loads(_FENCE.sub("", raw.strip())))


def _repair_messages(system_prompt, raw, error, schema_hint):
    """Fresh, compact message list for a repair round. The document is NOT resent:
    every observed failure is a shape error, and reshaping does not need the source.
    """
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content":
            "Deine letzte Antwort war kein gültiges JSON gemäß Schema. Gib jetzt ausschließlich "
            "das korrigierte JSON-Objekt zurück: Struktur, Schlüssel und stated_as-Werte an das "
            "Schema anpassen, extrahierte Werte und Zitate unverändert übernehmen.\n\n"
            f"VALIDIERUNGSFEHLER:\n{error}\n\n"
            f"DEINE UNGÜLTIGE ANTWORT:\n{raw}\n\n"
            f"SCHEMA-ERINNERUNG:\n{schema_hint}"},
    ]


def extract(md, system_prompt, post, schema_hint=""):
    """Markdown of a purchase contract → ContractExtraction; `post` returns the provider's raw response."""
    messages = [{"role": "system", "content": system_prompt},
                {"role": "user", "content": "DOKUMENT (Markdown):\n\n" + md}]
    error = None
    for _ in range(1 + REPAIR_ROUNDS):
        raw = post(messages)
        try:
            return parse(raw)
        except Exception as e:
            error = e
            messages = _repair_messages(system_prompt, raw, e, schema_hint)
    raise ValueError(f"no schema-conformant JSON after {REPAIR_ROUNDS} repair rounds: {error}")
