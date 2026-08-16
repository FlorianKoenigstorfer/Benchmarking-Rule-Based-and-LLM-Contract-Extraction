"""norm_designation and _pairs regressions — synthetic data only."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from evaluate import _pairs, norm_designation


def test_verbose_public_designations():
    # The two already-public strings from the 2026-08-13 investigation.
    assert norm_designation("148/5110 Anteile, B-1Nr. 69, Wohnungseigentum an W 13, Keesg. 9") == ("W", 13)
    assert norm_designation("Wohnung W 13, Keesgasse 9") == ("W", 13)


def test_short_designations():
    assert norm_designation("Top 12") == ("W", 12)
    assert norm_designation("W 12") == ("W", 12)
    assert norm_designation("AP 4") == ("AP", 4)
    assert norm_designation("Abstellplatz 3") == ("AP", 3)
    assert norm_designation("") == ("", None)
    assert norm_designation(None) == ("", None)


def test_none_key_pairs_via_single_row_fallback():
    # Designation without a number → key number None; the single-row-per-doc
    # fallback must still pair it (rule-based run of doc-style cases relies on this).
    gold = [{"doc_id": "9000001", "unit": "Erdgeschoss links"}]
    new = [{"doc_id": "9000001", "unit": "EG links"}]
    pairs, without_gold, ambiguous = _pairs(gold, new)
    assert len(pairs) == 1 and not without_gold and not ambiguous


def test_none_keys_do_not_cross_match_across_docs():
    gold = [{"doc_id": "9000001", "unit": "Halle Ost"}]
    new = [{"doc_id": "9000002", "unit": "Halle Ost"}]
    pairs, without_gold, ambiguous = _pairs(gold, new)
    assert not pairs and len(without_gold) == 1 and not ambiguous
