"""
I nomi che SoundText prende dalla libreria. Se un test qui fallisce, la
modifica romperebbe SoundText: si aggiunge un nome nuovo, non si cambia quello
che c'e'. Il controllo completo, con i test di SoundText, e' in
.github/scripts/soundtext_check.py.
"""

import importlib
import inspect
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import st_language as st
from st_language import musicxml

# (modulo, nome pubblico, nome usato dalle versioni di SoundText fino alla 1.27.8)
NAMES = [
    ("accidentals", "plain_tokens", "_plain_tokens"),
    ("midi", "ARTICULATION_DURATION_FACTOR", "_ARTICULATION_DURATION_FACTOR"),
    ("midi", "apply_articulation", "_apply_articulation"),
    ("midi", "assign_channels", "_assign_channels"),
    ("notation", "NOTE_VALUE_NAMES", "_NOTE_VALUES"),
    ("notation", "parse_tokens_exact", "_parse_tokens_exact"),
    ("notation", "sings", "_sings"),
    ("notation", "tokenize_spans_raw", "_tokenize_spans_raw"),
    ("notation", "transpose_key_name", "_transpose_key_name"),
    ("song", "DEFAULT_STATE_PREFIX", "_DEFAULT_STATE_PREFIX"),
    ("song", "FILL_GRID_TOKEN", "_FILL_GRID_TOKEN"),
    ("stfile", "TRACK_HEADER_PATTERNS", "_TRACK_HDR_PATTERNS"),
    ("stfile", "convert_pan_to_0_127", "_convert_pan_to_0_127"),
    ("stfile", "convert_volume", "_convert_volume"),
    ("stfile", "extract_box_blocks", "_extract_box_blocks"),
    ("stfile", "extract_named_blocks", "_extract_named_blocks"),
    ("stfile", "notation_body_lines", "_notation_body_lines"),
    ("stfile", "pan_0_127_to_normalized", "_pan_0_127_to_normalized"),
    ("stfile", "parse_bar_value_list", "_parse_bar_value_list"),
    ("stfile", "parse_instrument_body", "_parse_instrument_body"),
    ("stfile", "parse_kv_body", "_parse_kv_body"),
    ("stfile", "parse_mixer_body", "_parse_mixer_body"),
    ("stfile", "parse_yes_no", "_si"),
    ("transform", "spell_in_key", "_spell"),
    ("musicxml", "swing_changes", "_swing_changes"),
    ("midi", "resolve_event_notes", "_resolve_event_notes"),
]


@pytest.mark.parametrize("module, public, old", NAMES)
def test_public_and_old_names(module, public, old):
    found = importlib.import_module(f"st_language.{module}")
    if public == "resolve_event_notes":        # una funzione a se', stessi parametri
        assert inspect.signature(getattr(found, public)) == inspect.signature(getattr(found, old))
    else:
        assert getattr(found, public) is getattr(found, old)


def test_swing_changes_can_be_replaced(monkeypatch):
    song = st.read_song("Piano:\n  4: swing=66 8: c d e f swing=50 c d e f |\n")
    assert "Straight" in musicxml.project_to_musicxml(song)
    musicxml.set_swing_changes(lambda items: [m for m in musicxml.swing_changes(items) if m[1] != "Straight"])
    try:
        text = musicxml.project_to_musicxml(song)
    finally:
        musicxml.set_swing_changes(None)
    assert "Swing" in text and "Straight" not in text
    assert "Straight" in musicxml.project_to_musicxml(song)
    # le versioni gia' pubblicate sostituiscono il nome vecchio
    monkeypatch.setattr(musicxml, "_swing_changes", lambda items: [])
    assert "Swing" not in musicxml.project_to_musicxml(song)
