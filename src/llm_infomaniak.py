"""Approach 2: extraction via the Infomaniak AI Services API (OpenAI-compatible, Qwen3.5-122B).

Inference runs on Infomaniak infrastructure in Switzerland — the full contract text
leaves the machine for that. Token and API product come from the environment and are
never printed.
"""

import os
import time

import requests

import llm_common
from prompts import EXTRACTION_PROMPT_INFOMANIAK, SCHEMA_INFOMANIAK

BASE_URL = "https://api.infomaniak.com/2/ai/{product}/openai/v1"
MODEL_SEARCH = "qwen3.5-122b"
# Infomaniak price list for Qwen3.5-122B-A10B, checked 09.08.2026.
IN_CHF_PER_MTOK = 0.40
OUT_CHF_PER_MTOK = 3.20
TIMEOUT = 600
BACKOFF = (10, 30, 60)  # three retries on 429/5xx
MAX_TOKENS = 12000

# Running usage across all calls; the batch reads per-contract deltas from it.
USAGE = {"prompt_tokens": 0, "completion_tokens": 0, "calls": []}
_MODEL = None


def _headers():
    return {"Authorization": f"Bearer {os.environ['INFOMANIAK_API_TOKEN']}",
            "Content-Type": "application/json"}


def _base_url():
    return BASE_URL.format(product=os.environ["INFOMANIAK_PRODUCT_ID"])


def model():
    """Model ID: override from INFOMANIAK_MODEL, otherwise found once in the product's model list."""
    global _MODEL
    if _MODEL is None:
        _MODEL = os.environ.get("INFOMANIAK_MODEL") or _find_model()
    return _MODEL


def _find_model():
    r = requests.get(f"{_base_url()}/models", headers=_headers(), timeout=60)
    r.raise_for_status()
    ids = [m.get("id", "") for m in r.json().get("data", [])]
    for i in ids:
        if MODEL_SEARCH in i.lower():
            return i
    raise RuntimeError(f"No model matching '{MODEL_SEARCH}' in the product. Available: {ids}")


def engine():
    return f"Infomaniak API ({model()})"


def _post(messages):
    """Chat completion with a simple retry on 429/5xx — no extra package needed."""
    payload = {"model": model(), "messages": messages, "temperature": 0, "seed": 42,
               "max_tokens": MAX_TOKENS, "stream": False}
    for wait in BACKOFF + (None,):
        r = requests.post(f"{_base_url()}/chat/completions", headers=_headers(), json=payload, timeout=TIMEOUT)
        if wait is not None and (r.status_code == 429 or r.status_code >= 500):
            time.sleep(wait)
            continue
        break
    r.raise_for_status()
    response = r.json()
    usage = response.get("usage") or {}
    tokens_in = usage.get("prompt_tokens", 0) or 0
    tokens_out = usage.get("completion_tokens", 0) or 0
    USAGE["prompt_tokens"] += tokens_in
    USAGE["completion_tokens"] += tokens_out
    choice = response["choices"][0]
    USAGE["calls"].append({"in": tokens_in, "out": tokens_out,
                           "done_reason": choice.get("finish_reason")})
    return choice["message"]["content"]


def extract(md):
    """Markdown of a purchase contract → ContractExtraction (same signature as extract_rules.extract)."""
    return llm_common.extract(md, EXTRACTION_PROMPT_INFOMANIAK, _post,
                              schema_hint=SCHEMA_INFOMANIAK)


def cost_chf(tokens_in, tokens_out):
    return tokens_in / 1e6 * IN_CHF_PER_MTOK + tokens_out / 1e6 * OUT_CHF_PER_MTOK


def usage_snapshot():
    return {"prompt_tokens": USAGE["prompt_tokens"],
            "completion_tokens": USAGE["completion_tokens"], "calls": len(USAGE["calls"])}


def usage_since(before):
    """(tokens in, tokens out, CHF) since a `usage_snapshot()`."""
    ti = USAGE["prompt_tokens"] - before["prompt_tokens"]
    to = USAGE["completion_tokens"] - before["completion_tokens"]
    return ti, to, cost_chf(ti, to)


def calls_since(before):
    """Per-call metadata ({in, out, done_reason=finish_reason}) since a `usage_snapshot()`."""
    return USAGE["calls"][before.get("calls", 0):]
