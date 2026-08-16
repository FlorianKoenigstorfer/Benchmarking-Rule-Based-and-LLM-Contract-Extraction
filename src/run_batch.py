"""Batch loop and workbook write step shared by all three notebooks."""

import time

import derive
import validate
from normalize import content_hash, doc_id
from xlsx_writer import append_contract, copy_master, existing_rows, log_entry, open_workbook


def run(md_files, engine, approach, iso, prompt_hash=""):
    """Extract, derive and validate every file with `engine`; returns (results, log_rows).
    A failing contract is logged with `error:<msg>` and the batch continues.
    """
    engine_name = engine.engine()
    document_flags = getattr(engine, "document_flags", None)
    usage_snapshot = getattr(engine, "usage_snapshot", None)
    usage_since = getattr(engine, "usage_since", None)
    calls_since = getattr(engine, "calls_since", None)
    after_first_success = getattr(engine, "after_first_success", None)

    seen_hashes = set()
    results, log_rows = [], []
    for path in md_files:
        start = time.perf_counter()
        before = usage_snapshot() if usage_snapshot else {}
        entry = {"Zeitpunkt": iso, "Datei": path.name, "Doc-ID": doc_id(path.name), "SHA-256(12)": "",
                 "Ansatz": approach, "Engine/Modell": engine_name, "Prompt-Hash": prompt_hash,
                 "Tokens in/out": "", "Kosten": "", "#Objekte": 0, "#Flags": 0,
                 "Versuche": "", "done_reason": ""}
        try:
            text = path.read_text(encoding="utf-8")
            h = content_hash(text)
            entry["SHA-256(12)"] = h[:12]
            if validate.is_content_duplicate(h, seen_hashes):
                # The same deed sits under two document IDs — evaluate it only once.
                entry["Status"] = "skipped-duplicate"
            else:
                ex = engine.extract(text)
                rows = validate.validate_rows(ex, derive.derive_rows(ex))
                results.append({"file": path.name, "ex": ex, "rows": rows,
                                "flags": document_flags(text) if document_flags else []})
                entry["Status"] = "ok"
                entry["#Objekte"] = len(rows)
                entry["#Flags"] = sum(len(z["flags"]) for z in rows)
                if after_first_success:
                    report = after_first_success()
                    after_first_success = None
                    if report:
                        print(report)
        except Exception as e:
            # A failing contract is logged and the batch continues.
            entry["Status"] = f"error:{e}"
        # Tokens are consumed by failed attempts as well and belong in the log.
        if usage_since:
            tokens_in, tokens_out, cost = usage_since(before)
            entry["Tokens in/out"] = f"{tokens_in}/{tokens_out}"
            entry["Kosten"] = f"{cost:.4f} CHF" if cost is not None else ""
        if calls_since:
            # Forensics: attempt count, chronological done_reasons and per-attempt tokens.
            calls = calls_since(before)
            entry["Versuche"] = len(calls)
            entry["done_reason"] = "/".join(str(c["done_reason"]) for c in calls)
            entry["Tokens in/out"] = "; ".join(f'{c["in"]}/{c["out"]}' for c in calls)
        entry["Dauer s"] = round(time.perf_counter() - start, 2)
        log_rows.append(entry)

    print(f"{len(results)} of {len(md_files)} contracts extracted")
    return results, log_rows


def write(results, log_rows, master, out_dir, approach, engine_name, iso, ts):
    """Copies the master, appends all result rows and the processing log; returns the target path."""
    target = copy_master(master, out_dir, approach, ts)
    wb, ws = open_workbook(target)
    existing = existing_rows(ws)

    for r in results:
        flag = validate.soft_duplicate_flag(r["ex"], existing)
        n, skipped = append_contract(ws, r["ex"], r["rows"], r["file"], approach, engine_name, iso,
                                     extra_flags=r["flags"] + ([flag] if flag else []),
                                     existing=existing)
        for e in log_rows:
            if e["Datei"] == r["file"]:
                e["#Objekte"] = n
                # Count from the rows AFTER appending — append_contract adds the extra flags.
                e["#Flags"] = sum(len(z["flags"]) for z in r["rows"])
                if n == 0 and skipped:
                    e["Status"] = "skipped-already-present"

    for e in log_rows:
        log_entry(wb, e)
    wb.save(target)
    return target
