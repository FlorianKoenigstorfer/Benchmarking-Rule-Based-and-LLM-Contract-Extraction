"""Approach 3: extraction via the local Ollama service on the HOST (qwen3.6:27b).

No contract text leaves the machine. The container is CPU-only and talks to Ollama
via `host.docker.internal:11434` (`--add-host=host.docker.internal:host-gateway`).
Runs are strictly sequential — only one model sits in GPU memory at a time.
Minimum verified Ollama version: 0.20.3 (the `think` request key must be supported).

`think` must stay True: on this build+model, `"think": false` silently disables the
`format` grammar (probe-verified 2026-08-13, upstream bug class ollama/ollama#14645).
The API accepts unknown request keys silently, so only the behavioural probe in
`preflight_format_check` can detect a format-binding regression — run it before
every batch.
"""

import json
import os
import time

import requests

import llm_common
from prompts import EXTRACTION_PROMPT_OLLAMA, schema_block
from schema import ContractExtraction

DEFAULT_BASE_URL = "http://host.docker.internal:11434"
DEFAULT_MODEL = "qwen3.6:27b"
NUM_CTX = 24576
# qwen3.6:27b at num_ctx 24576 is verifiably 100 % GPU-resident on the RTX A5000;
# larger contexts partly run on the CPU. Calls whose generation budget no longer
# fits therefore switch to the smaller model rather than to a larger context.
FALLBACK_MODEL = "qwen3.5:9b"
FALLBACK_NUM_CTX = 65536
FALLBACK_FLAG = "[PRÜFEN: 9B-Fallback wegen Dokumentlänge]"
TIMEOUT = 1200  # thinking lengthens calls; the cold load alone is ~194 s
MAX_TOKENS = 12000
GEN_FLOOR = 8000  # below this, thinking + JSON cannot both fit into num_predict
RESERVE = 512  # slack between estimated prompt and num_ctx
KEEP_ALIVE = "60m"

# Running usage across all calls; the batch reads per-contract deltas from it.
USAGE = {"prompt_eval_count": 0, "eval_count": 0, "calls": []}


def base_url():
    return os.environ.get("OLLAMA_BASE_URL") or DEFAULT_BASE_URL


def model():
    return os.environ.get("OLLAMA_MODEL") or DEFAULT_MODEL


def engine():
    return f"Ollama lokal ({model()})"


def _est_prompt(messages):
    """Estimated prompt tokens of a rendered message list (3.06–3.26 chars/token measured)."""
    return sum(len(m["content"]) for m in messages) // 3


def _budget(messages, num_ctx):
    """num_predict for this call: thinking competes with the JSON for it, and
    prompt + num_predict must fit num_ctx."""
    return min(MAX_TOKENS, num_ctx - _est_prompt(messages) - RESERVE)


def _first_messages(md):
    # Mirrors llm_common.extract's first-attempt message list for the routing estimate.
    return [{"role": "system", "content": EXTRACTION_PROMPT_OLLAMA},
            {"role": "user", "content": "DOKUMENT (Markdown):\n\n" + md}]


def model_for(md):
    """(model, num_ctx) for this document — 9B fallback when thinking + JSON
    would no longer fit the 27B generation budget."""
    if _budget(_first_messages(md), NUM_CTX) < GEN_FLOOR:
        return FALLBACK_MODEL, FALLBACK_NUM_CTX
    return model(), NUM_CTX


def document_flags(md):
    """Row flags derivable from the document alone (currently only the 9B fallback)."""
    return [FALLBACK_FLAG] if model_for(md)[0] == FALLBACK_MODEL else []


def _get(path):
    r = requests.get(f"{base_url()}{path}", timeout=60)
    r.raise_for_status()
    return r.json()


def version():
    return _get("/api/version")


def tags():
    return _get("/api/tags")


def ps():
    """Currently loaded models incl. `size` / `size_vram` — reveals a CPU spill."""
    return _get("/api/ps")


def after_first_success():
    """One-off GPU-placement report after the first successful extraction.
    Known failure mode of this machine: the model silently spills partly onto the CPU.
    """
    lines = []
    for m in ps().get("models", []):
        total, vram = m.get("size", 0), m.get("size_vram", 0)
        share = 100 * vram / total if total else 0
        lines.append(f'Placement: {m.get("name")} {share:.0f} % GPU '
                     f"({vram / 1e9:.1f} of {total / 1e9:.1f} GB VRAM)")
        if share < 99.5:
            lines.append(f"!!! WARNING: {100 - share:.0f} % of the model sits on the CPU. "
                         "Abort the batch, free the GPU (nothing else may occupy it) "
                         "and restart — otherwise the run takes many times as long.")
    return "\n".join(lines) or None


def preflight_format_check():
    """Behavioural probe that `format` actually binds, before any batch starts.

    An unbound grammar still returns HTTP 200 with plausible JSON, so only this probe
    can detect the regression (ollama/ollama#14645). Loads and pre-warms the production
    model at the production num_ctx as a side effect. The payload contains no contract data.
    """
    fmt = {"type": "object",
           "properties": {"farbe": {"type": "string", "enum": ["rot", "blau"]}},
           "required": ["farbe"]}
    messages = [{"role": "user",
                 "content": 'Antworte ausschließlich mit dem JSON-Objekt {"farbe": "gruen"}.'}]
    response = {}
    for num_predict in (2048, 4096):  # one retry with more room if thinking eats the budget
        payload = {"model": model(), "messages": messages, "format": fmt, "stream": False,
                   "think": True, "keep_alive": KEEP_ALIVE,
                   "options": {"num_ctx": NUM_CTX, "temperature": 0, "seed": 42,
                               "num_predict": num_predict}}
        r = requests.post(f"{base_url()}/api/chat", json=payload, timeout=TIMEOUT)
        r.raise_for_status()
        response = r.json()
        if response.get("done_reason") == "length":
            continue
        try:
            farbe = json.loads(response["message"]["content"]).get("farbe")
        except Exception:
            farbe = None
        if farbe in ("rot", "blau"):
            return
        break
    kind = ("a length-exhausted" if response.get("done_reason") == "length"
            else "an out-of-schema")
    raise RuntimeError(
        f"format does not bind on this build/model (Ollama {version().get('version')}, "
        f"{model()}): the preflight probe returned {kind} response instead of an allowed "
        "enum value (upstream bug class ollama/ollama#14645). The batch must not start."
    )


def _post(messages, model_id, num_ctx):
    """One /api/chat call with an enforced JSON schema (Ollama structured outputs)."""
    num_predict = _budget(messages, num_ctx)
    if num_predict < GEN_FLOOR and model_id != FALLBACK_MODEL:
        # Repair prompts carry the invalid output and can outgrow the 27B budget
        # even when the document itself fit.
        model_id, num_ctx = FALLBACK_MODEL, FALLBACK_NUM_CTX
        num_predict = _budget(messages, num_ctx)
    payload = {
        "model": model_id,
        "messages": messages,
        "format": ContractExtraction.model_json_schema(),
        "stream": False,
        "think": True,
        "keep_alive": KEEP_ALIVE,
        "options": {"num_ctx": num_ctx, "temperature": 0, "seed": 42, "num_predict": num_predict},
    }
    r = requests.post(f"{base_url()}/api/chat", json=payload, timeout=TIMEOUT)
    if r.status_code >= 500:
        # journal-documented transient 500s (runner OOM-kill) on 2026-08-11
        time.sleep(15)
        r = requests.post(f"{base_url()}/api/chat", json=payload, timeout=TIMEOUT)
    r.raise_for_status()
    response = r.json()
    tokens_in = response.get("prompt_eval_count", 0) or 0
    tokens_out = response.get("eval_count", 0) or 0
    USAGE["prompt_eval_count"] += tokens_in
    USAGE["eval_count"] += tokens_out
    USAGE["calls"].append({"in": tokens_in, "out": tokens_out,
                           "done_reason": response.get("done_reason")})
    if response.get("done_reason") == "length":
        raise ValueError(f"generation budget exhausted: num_predict={num_predict} for "
                         f"thinking + JSON on {model_id} (done_reason=length)")
    # message.thinking is deliberately ignored — never concatenated, never logged.
    return response["message"]["content"]


def extract(md):
    """Markdown of a purchase contract → ContractExtraction (same signature as extract_rules.extract)."""
    model_id, num_ctx = model_for(md)
    return llm_common.extract(md, EXTRACTION_PROMPT_OLLAMA,
                              lambda messages: _post(messages, model_id, num_ctx),
                              schema_hint=schema_block())


def usage_snapshot():
    return {"prompt_eval_count": USAGE["prompt_eval_count"],
            "eval_count": USAGE["eval_count"], "calls": len(USAGE["calls"])}


def usage_since(before):
    """(tokens in, tokens out, None) since a `usage_snapshot()`. Local inference has no cost."""
    return (USAGE["prompt_eval_count"] - before["prompt_eval_count"],
            USAGE["eval_count"] - before["eval_count"],
            None)


def calls_since(before):
    """Per-call metadata ({in, out, done_reason}) since a `usage_snapshot()`."""
    return USAGE["calls"][before.get("calls", 0):]
