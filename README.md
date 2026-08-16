# Benchmarking-Rule-Based-and-LLM-Contract-Extraction

Batch pipeline that turns OCR-transcribed Austrian purchase contracts (Markdown) into one row per
condominium unit (Wohnungseigentumsobjekt) in an Excel evaluation workbook.

## Contents

* [Problem & Solution](#problem--solution)
* [Quick Start](#quick-start)
* [Usage](#usage)
  * [Model choice](#model-choice)
  * [Approach 2 — Infomaniak, Qwen3.5-122B](#approach-2--notebooks02_infomaniak_qwen35_122bipynb-infomaniak-qwen35-122b)
  * [Approach 3 — local, Ollama qwen3.6:27b](#approach-3--notebooks03_lokal_qwen36_27bipynb-local-ollama-qwen3627b)
* [Data, privacy and responsibility](#data-privacy-and-responsibility)
* [Project Structure](#project-structure)
* [Hard requirements](#hard-requirements)
* [License](#license)

## Problem & Solution

Purchase contracts from the Austrian land register (Grundbuch) come as PDFs, are transcribed to
Markdown by OCR, and have so far been transferred into the workbook
`Kaufvertraege_Auswertung_Gesamt.xlsx` by hand — unit designation, co-ownership shares, floor area,
purchase price, real estate transfer tax (Grunderwerbsteuer), registration fee (Eintragungsgebühr),
ancillary costs. This pipeline does that unattended: it extracts the data points, derives missing
amounts from the statutory rates (3.5 % GrESt, 1.1 % registration fee), checks them for
plausibility, appends the rows to a **copy** of the workbook, and logs every run. Anything not found
gets an unambiguous sentinel string instead of a silent gap; anything derived or doubtful gets a
`[PRÜFEN: …]` flag.

Three approaches produce identically formatted rows in the same workbook, so they can be compared
against the same gold standard: a rule-based baseline, a hosted LLM, and a local LLM. All three
share the same modules — `schema`, `normalize`, `derive`, `validate`, `xlsx_writer`, `evaluate` —
and the same batch and write logic in `run_batch`; only the extraction step differs.

The repository contains code only: **no purchase contracts and no evaluation workbooks are
published**, and users supply the input data themselves. The pipeline processes the full contract
text and does not anonymise or pseudonymise anything — see
[Data, privacy and responsibility](#data-privacy-and-responsibility).

Note: PDF-to-Markdown transcription (OCR) currently lives in a separate notebook; merging it into
this pipeline to form a single end-to-end PDF-to-Excel workflow is a planned future improvement.

## Quick Start

Start the container (from the repository root):

```bash
cp docker/.env.example docker/.env
```

```bash
docker run -it --rm -p 8888:8888 \
  --add-host=host.docker.internal:host-gateway \
  --env-file docker/.env \
  -v "$PWD":/home/jovyan/work \
  quay.io/jupyter/base-notebook:python-3.13
```

Inside the container:

```bash
pip install -r work/requirements.txt
```

Then open the URL printed in the terminal, `http://127.0.0.1:8888/lab?token=…`, and run
`work/notebooks/01_regelbasiert.ipynb` (menu *Run → Run All Cells*).

Notes:

* `cp docker/.env.example docker/.env` must run **before** `docker run` — `--env-file` aborts if the
  file is missing.
* The image is CPU-only, by design: approach 3 talks to Ollama on the **host**
  (`http://host.docker.internal:11434`), so the container needs no GPU.
* Ports 3000, 3001 and 11434 are occupied on this machine and must never be mapped.
* Before the first run, your own contracts and your own evaluation workbook must be present under
  `data/` — the repository ships no data (see *Usage*, steps 1 and 2).

## Usage

1. Place contracts you obtained yourself as Markdown in `data/contracts_md/` — the repository
   provides none. File names follow the pattern `GB_DOCUMENT_<a>_<b>_<c>_<d>.md`; the third number
   is the deed document ID and serves as the join and dedupe key. Whatever sits here is processed
   unfiltered — if the contracts contain personal data, see
   [Data, privacy and responsibility](#data-privacy-and-responsibility).
2. Place your own evaluation workbook at `data/master/Kaufvertraege_Auswertung_Gesamt.xlsx`. It is
   only read, never written, and doubles as the gold standard for the evaluation — without it
   neither the result workbook nor `eval_mismatches_*.csv` can be produced.
3. Run `notebooks/01_regelbasiert.ipynb` end to end (*Run All Cells*).
4. Results land in `data/out/`:
   * `Kaufvertraege_Auswertung_1-regelbasiert_<YYYYMMDD-HHMM>.xlsx` — a copy of the master with the
     new rows in the sheet `Objekte_gesamt` (shaded grey) and the sheet `Verarbeitungslog`
     (processing log).
   * `eval_mismatches_1-regelbasiert_<YYYYMMDD-HHMM>.csv` — every deviation from the gold standard,
     with columns `doc_id, unit, field, gold, extracted`.

**Evaluation:** new rows are joined to the master's gold rows via (doc ID, normalised unit
designation) — "Top 3" and "W 3" count as the same unit, and single-object deeds fall back to the
doc ID alone. Compared columns and their comparator classes: B (TZ, digits only), C and D
(seller/buyer as birth-date set plus name-token set — deterministic and explainable, near-misses
land in the mismatch CSV), G (address, transliterated and reduced to alphanumerics), H (town via
postcode), I (EZ/KG as number tuple), K (co-ownership share as reduced fraction), M/R/T/U/V/W/X/Y
(amounts and areas, numeric with ±0.01 tolerance), P (signature dates as a set), Q (handover date
if parseable as a date, otherwise normalised free text). Column Z is deliberately excluded: it is a
free-text audit column with no comparable gold value. Absence counts as a statement of its own —
a cell absent on both sides is a hit, absent on only one side a mismatch. The accuracy table has
the columns `field, comparator, compared, hits, accuracy`. If new rows exist but none can be
joined, the evaluation raises an error listing the unmatched keys instead of silently reporting
nothing.

**Allocation of per-deed amounts:** a deed can sell several units, and the pipeline writes one row
per unit. Amounts that are levied per deed rather than per unit — notarial certification fees (V),
other ancillary costs (W) and Immobilienertragsteuer (Y) — are written to the **first** unit row of
that deed only, and are empty on the remaining rows. Column X (`=SUM(T:W)`) therefore stays a
per-row figure and never double-counts. GrESt (T) and the registration fee (U) are allocated across
units where the contract states per-unit prices, and flagged where it does not.

**Processing log** (`Verarbeitungslog`, one entry per input file): timestamp, file, doc ID,
SHA-256(12), approach, engine/model, prompt hash (empty for approach 1), status, number of units,
number of flags, duration, tokens, cost. The flag count is taken after the rows have been written,
so it includes flags added during the write step. Status values:

| Status | Meaning |
| --- | --- |
| `ok` | processed and written |
| `skipped-duplicate` | identical in content to an already processed file (hash excluding the heading line) |
| `skipped-already-present` | (doc ID, unit) already present as an automatically generated row in the workbook |
| `error:<msg>` | this contract failed, the batch continued |

**`[PRÜFEN: …]` flags** in column Z mark rows that must be reviewed before they are taken over into
the master — amounts derived rather than stated, a total price without an allocation across several
units, a tax base (Grundstückswert, dreifacher Einheitswert) the contract does not quantify,
deviations from 3.5 % / 1.1 %, implausible dates, or a possible substantive duplicate entry. Two
markers are not plausibility violations and are therefore not counted in the log's flag column, but
still appear in column Z: `[PRÜFEN: Adresse nicht objektnah gefunden, dokumentweit übernommen]`
(approach 1, see below) and `[PRÜFEN: 9B-Fallback wegen Dokumentlänge]` (approach 3).

**Sentinel:** mandatory columns with no match contain
`Data point could not be found. Please check the related MD file and/or the original PDF file.`
Optional columns are left empty in that case.

**Address resolution in approach 1:** the rule-based extractor looks for a street address and
postcode per unit, in this order — the text window around the unit, then the Kaufgegenstand clause,
then the whole document. Deeds selling units at more than one address are the reason for the
cascade; where a deed has several units and the address had to be taken from beyond the unit
window, the affected row carries the marker named above. The LLM approaches assign addresses per
unit directly from the contract text.

### Model choice

`qwen3.6:27b` was chosen for the local approach because it is the largest model that still runs
entirely on the target GPU (RTX A5000, 24 GB) at the `num_ctx` 24576 a full contract requires —
decisive because contracts containing personal data must not leave the machine, and pseudonymisation
is impossible when the identities are themselves extraction targets; `qwen3.5:9b` covers the rare
over-long document at `num_ctx` 65536. Qwen3.5-122B on Infomaniak was chosen as the hosted
counterpart for its capability step-up on judgment-heavy passages, under Swiss jurisdiction (EU
adequacy decision), behind an OpenAI-compatible API, at a few centimes per contract.

| Model | Host | Role here | Why / why not |
| --- | --- | --- | --- |
| — (rules) | — | **Approach 1, baseline** | Deterministic, auditable, zero inference cost; brittle against OCR noise and unusual clause wording |
| `qwen3.6:27b` | local (Ollama) | **Approach 3, primary** | Fits 100 % on the 24 GB GPU at `num_ctx` 24576; no data leaves the machine; JSON guaranteed via Ollama structured outputs |
| `qwen3.5:9b` | local (Ollama) | **Approach 3, long-doc fallback** | Validated on-GPU to `num_ctx` 131072; weaker on legal nuance, so affected rows are flagged |
| Qwen3.5-122B-A10B | Infomaniak (CH) | **Approach 2** | Largest step-up under Swiss jurisdiction; CHF 0.40 in / 3.20 out per 1M tokens; free starting credit |
| Qwen3.5-397B-A17B | Infomaniak (CH) | considered | Strongest hosted option available; capability beyond what the schema-bound task needs |
| Mistral-Small-4-119B | Infomaniak (CH) | considered | Permissively aligned, Apache-licensed lineage; no advantage over Qwen3.5-122B on this task |
| Apertus-70B | Infomaniak (CH) | considered | Fully open Swiss model, cleanest licence; weaker on long structured German legal text |
| gemma-4-31B | Infomaniak (CH) | considered | Most refusal-prone family — a poor fit for documents full of names and social security numbers |
| `qwen3.6-27b` | Regolo (IT) | considered | Identical weights to the local model — zero prompt-behaviour drift when bursting to an API; EUR 0.50 / 2.10 per 1M tokens |
| GPT-OSS-120B | Regolo (IT) | considered | Viable; no advantage over the chosen 122B, and Regolo keeps no server-side session |
| GLM-5.2 | Scaleway (FR) / Regolo (IT) | considered | Strong long-context model; Chinese-origin weights add a provenance axis without solving anything here |
| Mistral-medium-3.5-128b | Scaleway (FR) | considered | Scaleway documents JSON-schema enforcement; kept as a fallback if Infomaniak schema support proves unreliable |

Candidates were compared on paper — GPU fit, jurisdiction and data handling, cost, structured-output
support — not benchmarked head-to-head on this task. `eval_mismatches_*.csv` against the gold
standard is the harness that would turn this into a measured comparison.

**Licences and prices (verified 2026-08-11):** `qwen3.6:27b` and `qwen3.5:9b` are Apache License 2.0
(read via `ollama show` on the host); Qwen3.5-122B-A10B is `apache-2.0` according to its Hugging Face
model card. The price of CHF 0.40 / 3.20 per 1M tokens for Qwen3.5-122B-A10B matches Infomaniak's
current public price list (web check). Two items are stated but **not** verified against a live
account, because `docker/.env` with the credentials is absent on this machine: whether the booked
API product actually lists a model ID containing `qwen3.5-122b`, and whether that product's price
tier matches the public list. Re-check both before relying on the cost figures in the processing
log.

### Approach 2 — `notebooks/02_infomaniak_qwen35_122b.ipynb` (Infomaniak, Qwen3.5-122B)

Same inputs, same outputs, same modules — only the extraction is done by an LLM instead of the
rules. Additionally required:

1. Enter the API token and product ID in `docker/.env` (`INFOMANIAK_API_TOKEN`,
   `INFOMANIAK_PRODUCT_ID`; optionally `INFOMANIAK_MODEL`, otherwise the model ID containing
   "qwen3.5-122b" is picked automatically from the product's model list). The file is read at
   `docker run` time via `--env-file` — restart the container after changing it.
2. Run the notebook end to end. The outputs are named
   `Kaufvertraege_Auswertung_2-infomaniak-qwen3.5-122b_<YYYYMMDD-HHMM>.xlsx` and
   `eval_mismatches_2-infomaniak-qwen3.5-122b_<YYYYMMDD-HHMM>.csv`.

**Data transfer:** inference runs on Infomaniak infrastructure in Switzerland. What is transferred is
the **full contract text** — that is, everything in the file you supplied, including third parties'
personal data (names, dates of birth, addresses) where natural persons are contracting parties. If
you do not want to, or may not, hand data to a third party, use approach 1 or the local approach 3.
The obligations attached to this transfer are set out under
[Data, privacy and responsibility](#data-privacy-and-responsibility).

**Cost:** CHF 0.40 per million input tokens, CHF 3.20 per million output tokens (price list for
Qwen3.5-122B-A10B, checked 2026-08-09, re-verified by web search 2026-08-11). One contract therefore
costs a few centimes; the "Tokens in/out" and "Kosten" cells in the processing log record this per
file, and the notebook prints the batch total. Infomaniak's free starting credit covers the first
few batches.

**Prompt:** the extraction prompt is assembled in `src/prompts.py` as
`EXTRACTION_PROMPT_INFOMANIAK` from a shared body plus this approach's schema block; the first 12
characters of the assembled prompt's SHA-256 go into the prompt hash column of the processing log,
so runs using different prompt versions stay distinguishable. If the model does not return
schema-conformant JSON, up to two compact repair rounds follow (validation errors + invalid output +
schema reminder; the document is not resent); if those fail too, the contract gets status
`error:no schema-conformant JSON after 2 repair rounds: …` and the batch continues.

### Approach 3 — `notebooks/03_lokal_qwen36_27b.ipynb` (local, Ollama qwen3.6:27b)

Same inputs, same outputs, same modules — the extraction is done by an LLM on this machine.
Prerequisites:

1. The Ollama service runs on the **host**, listens on `0.0.0.0:11434`, and has the model:
   `ollama pull qwen3.6:27b`. `qwen3.5:9b` is only needed for over-long documents (see below) and may
   be absent as long as none occurs. The client sends `think: true` unconditionally — on this build
   (verified against Ollama 0.20.3) `think: false` silently disables the `format` grammar (upstream
   bug class ollama/ollama#14645), which is exactly why the notebook runs a behavioural preflight
   (`llm_ollama.preflight_format_check()`, a schema-constrained enum probe) before every batch and
   refuses to start if the grammar does not bind. Older releases that do not know the `think` key are
   not supported. The model's thinking output is ignored and never logged.
2. During a batch **nothing else may occupy the GPU** — no second model, no training run, no image
   generation.
3. Optional in `docker/.env`: `OLLAMA_BASE_URL` (default `http://host.docker.internal:11434`) and
   `OLLAMA_MODEL` (default `qwen3.6:27b`).
4. Run the notebook end to end. The outputs are named
   `Kaufvertraege_Auswertung_3-lokal-qwen3.6-27b_<YYYYMMDD-HHMM>.xlsx` and
   `eval_mismatches_3-lokal-qwen3.6-27b_<YYYYMMDD-HHMM>.csv`.

**Runtime:** the first call of a batch loads the model (~3 minutes cold start); after that a contract
takes minutes. Only one request runs at a time; there is deliberately no parallelism. After the first
successful extraction the batch queries `/api/ps` once and reports the GPU/CPU split — any CPU
share is a reason to abort the run and free up the GPU.

**Data transfer:** no contract text leaves the machine. That is the point of this approach, and the
only way to process contracts containing personal data without involving a processor. The GDPR
obligations towards the data subjects remain fully in force (see
[Data, privacy and responsibility](#data-privacy-and-responsibility)); only the transfer to a third
party is eliminated. There are no costs, so the "Kosten" column in the processing log stays empty
(token counts are still logged from `prompt_eval_count` / `eval_count`).

**Context limit and generation budget:** qwen3.6:27b runs fully on the GPU on the RTX A5000 at
`num_ctx` 24576. Thinking competes with the JSON for the generation budget, so per call
`num_predict = min(12000, num_ctx − estimated prompt − 512)`; if that falls below 8000 tokens on the
27B, the call switches to `qwen3.5:9b` at `num_ctx` 65536 and the affected rows get the flag
`[PRÜFEN: 9B-Fallback wegen Dokumentlänge]` in column Z. The prompt estimate is a character heuristic
(`len//3`, measured at 3.06–3.26 chars/token on this corpus), not a tokenizer count. A response with
`done_reason=length` fails that attempt with a message naming the exhausted budget.

**Prompt:** the extraction prompt is assembled in `src/prompts.py` as `EXTRACTION_PROMPT_OLLAMA`
from the same shared body as approach 2, plus this approach's closing paragraph and a compact schema
description generated from `schema.ContractExtraction` (`prompts.schema_block()` — defence in depth
against a silently unbound grammar); the first 12 characters of its SHA-256 go into the processing
log. Ollama enforces the response format via structured outputs against the JSON schema of
`schema.ContractExtraction` — syntactically valid JSON is thereby guaranteed, while the semantic
check stays in `validate.py`. If validation fails anyway, up to two compact repair rounds follow
(validation errors + invalid output + schema reminder; the document is not resent), then `error:…`,
and the batch continues. The `Verarbeitungslog` records per file the attempt count (`Versuche`),
the chronological `done_reason` values and per-attempt token counts.

**Limitations:** the evaluation gold standard currently covers **1 of the 14 deeds**, so the
accuracy figures of all three approaches carry little signal until it is extended — extending it is
manual curation of the master workbook and out of scope for the code.

## Data, privacy and responsibility

### What this repository contains — and what it does not

This repository contains **code only. No data is published** — neither purchase contracts nor the
evaluation workbook nor result files. `data/contracts_md/`, `data/master/` and `data/out/` are empty
in the repository (only `.gitkeep`) and are fully excluded from version control via `.gitignore`.
That is the technical safeguard for this commitment, not a substitute for it — check what is actually
in the working tree before every commit.

Anyone wanting to try the pipeline or reproduce its results must therefore **obtain the purchase
contracts themselves** and place them in `data/contracts_md/`, and supply their own evaluation
workbook under `data/master/` — without both, no batch and no evaluation will run. Deeds from the
collection of deeds (Urkundensammlung) of the Austrian land register are obtained against a fee
through a billing agency (Verrechnungsstelle) of the land register database, or through a notary or
lawyer; check the available routes and their terms of use yourself before obtaining anything. The OCR
transcription of the PDFs to Markdown currently lives in a separate notebook (see the note under
*Problem & Solution*).

Should sample data be added later, it will consist exclusively of purchase contracts **between
companies (legal persons) and without personal data**. Contracts with natural persons as contracting
parties — and hence names, dates of birth, private addresses or social security numbers — will
neither be added to this repository nor passed on in any other way.

### What the code can do

The pipeline is not restricted to corporate contracts in substance and **filters nothing out** — it
processes whatever users place in `data/contracts_md/`. Applied to purchase contracts involving
natural persons, it processes their full contract text and can extract personal data (names, dates of
birth, addresses, social security numbers), write it to `data/out/` and — in approach 2 — transmit it
to an external provider. The processing log (file name, doc ID, hash) can also establish a personal
reference in that setting. This is a deliberate property of the tool, not a side effect; whoever uses
it that way takes on the role of controller.

### Responsibility of users

**Anyone using this code is responsible for complying with all applicable laws — in particular the
GDPR (Regulation (EU) 2016/679) and the Austrian Data Protection Act (DSG).** That starts with
acquisition: users bring their own contracts and are responsible for ensuring that obtaining,
storing and further processing the deeds is lawful and that any usage restrictions imposed by the
source are observed. The author merely provides the code, publishes no data, and is not involved in
the processing of anyone else's data.

Where personal data is processed, the deploying entity is the controller within the meaning of
Art. 4(7) GDPR. Its responsibilities include, among others:

* the legal basis for the processing (Art. 6), plus a separate basis for special categories and for
  national identifiers such as the social security number;
* purpose limitation, data minimisation and storage limitation (Art. 5) — in particular whether every
  extracted field is actually necessary for the analytical purpose;
* information duties towards data subjects (Art. 13/14) and handling of data subject rights
  (Art. 15 ff.), including with respect to the copies in `data/out/`;
* a record of processing activities (Art. 30), technical and organisational measures (Art. 32), and a
  deletion policy covering inputs, outputs and logs;
* for approach 2 additionally: a data processing agreement with the provider (Art. 28). The transfer
  to Switzerland relies on the Commission's adequacy decision, which the Commission confirmed under
  the GDPR in its report of 2024-01-15 — this replaces neither the processing agreement nor the other
  obligations. Verify the current status of the decision where relevant.

On the AI Act (Regulation (EU) 2024/1689): using a model supplied via an API or via Ollama makes the
deploying entity a deployer, not a provider. Anyone who modifies the models themselves (fine-tuning,
quantisation, abliteration) or places the system on the market under their own name may move into the
provider role, with the accompanying documentation and transparency obligations. Classifying the
specific use case is up to the deploying entity.

These notes are not legal advice. The code is provided "as is" under the MIT licence, without warranty
and without liability (see [LICENSE](LICENSE)).

## Project Structure

```
src/schema.py         Pydantic models (shared across all approaches) + SENTINEL
src/normalize.py      Austrian number/date formats, shares, doc ID, content hash
src/extract_rules.py  rule-based extraction engine (approach 1)
src/derive.py         derivation of GrESt / registration fee / ancillary costs
src/validate.py       plausibility checks, duplicate detection, [PRÜFEN] flags
src/run_batch.py      shared batch loop and workbook write step for all three approaches
src/xlsx_writer.py    copy of the master, row appending, processing log
src/evaluate.py       comparison against the master as gold standard
src/prompts.py        prompt texts of the LLM approaches (shared body + per-approach block)
src/llm_common.py     shared LLM client machinery: fence stripping, schema binding, repair round
src/llm_infomaniak.py Infomaniak AI Services, Qwen3.5-122B (approach 2)
src/llm_ollama.py     local Ollama on the host, qwen3.6:27b (approach 3)
notebooks/01_regelbasiert.ipynb
notebooks/02_infomaniak_qwen35_122b.ipynb
notebooks/03_lokal_qwen36_27b.ipynb
data/contracts_md/    input: contract Markdown files — empty in the repo, obtain yourself, not versioned
data/master/          input: Kaufvertraege_Auswertung_Gesamt.xlsx — empty in the repo, supply yourself
data/out/             output: result workbooks and eval CSVs — not versioned
docker/.env.example   template for docker/.env
```

The three notebooks are deliberately thin: environment check, configuration, one call to
`run_batch.run`, one call to `run_batch.write`, evaluation. Extraction is the only step that
differs between them, and each engine module (`extract_rules`, `llm_infomaniak`, `llm_ollama`)
exposes the same small interface to `run_batch` — `extract(md)` and `engine()`, plus optional
`document_flags`, `usage_snapshot`, `usage_since` and `after_first_success`. Anything added to the
batch or write step belongs in `run_batch.py`, not in a notebook.

Identifiers, docstrings and comments are English; German is kept for domain terms
(Grunderwerbsteuer, Eintragungsgebühr, Stufentarif), for the JSON field names of
`ContractExtraction`, which both extraction prompts describe verbatim, and for user-visible strings
in the workbook — sheet names, log column headers and the `[PRÜFEN: …]` markers.

### Pre-publish check

The notebook gate runs inside the project container (see Quick Start), after
`pip install -r work/requirements.txt`:

```bash
pytest --nbmake notebooks/01_regelbasiert.ipynb
```

Notebooks `02` and `03` are deliberately excluded from the gate: `02` needs credentials and
transfers personal contract data to a paid external provider, `03` occupies the host GPU for an
hour or more — both runs are the operator's decision, not a CI step. The operator runs them
himself, end to end, with:

```bash
jupyter nbconvert --to notebook --execute --inplace notebooks/02_infomaniak_qwen35_122b.ipynb
jupyter nbconvert --to notebook --execute --inplace notebooks/03_lokal_qwen36_27b.ipynb
```

## Hard requirements

* Container image `quay.io/jupyter/base-notebook:python-3.13` (Python 3.13); the pins in
  `requirements.txt` target it.
* No GPU required in the container — approach 3 uses Ollama on the host.
* Do not map ports 3000, 3001, 11434.
* Approach 2 needs `INFOMANIAK_API_TOKEN` and `INFOMANIAK_PRODUCT_ID` in `docker/.env` (optionally
  `INFOMANIAK_MODEL`). Without the first two, the notebook aborts in the environment check; the
  values are never printed. Provider: Infomaniak AI Services (Switzerland); model
  Qwen3.5-122B-A10B, Apache-2.0; catalogue and price list verified 2026-08-11.
* Approach 3 needs an Ollama service on the **host**, version 0.20.3 or newer, reachable from the
  container over port 11434 (`--add-host=host.docker.internal:host-gateway`, Ollama on
  `0.0.0.0:11434`), with the model `qwen3.6:27b` (Apache-2.0); `qwen3.5:9b` only for over-long
  documents. Optionally `OLLAMA_BASE_URL`, `OLLAMA_MODEL` in `docker/.env`. Without a reachable
  service the notebook aborts in the environment check.
* **Your own input data is a prerequisite: the repository publishes no purchase contracts and no
  evaluation workbook. Both must be obtained yourself and placed under `data/contracts_md/` and
  `data/master/` respectively; `/data` is fully excluded from version control (see `.gitignore`) and
  is never committed or passed on. Anyone applying the code to contracts involving natural persons
  processes personal data and is solely responsible for complying with the GDPR and all other
  applicable laws; see [Data, privacy and responsibility](#data-privacy-and-responsibility).**

## License

MIT — see [LICENSE](LICENSE). The code is provided without warranty and without liability;
responsibility for lawful processing of your own data rests with you.