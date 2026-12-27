"""
ST-language: la notazione musicale testuale di SoundText come libreria
Python autonoma (nessuna dipendenza esterna, Python 3.8+).

    import st_language as st

    events = st.parse("4: c d e f | 2g 2g")          # eventi con tempi in quarti
    ok, error = st.validate("4: C Am | F G")
    warnings = st.check("4: c d e | f")               # controlli di battuta, testo cantato

    song = st.load_song("brano.st")                    # o st.read_song(testo)
    st.to_midi(song, "brano.mid")
    st.to_musicxml(song, "brano.musicxml")
    st.to_abc(song, "brano.abc")
    song = st.from_musicxml("brano.musicxml")          # anche .mxl; st.from_abc("brano.abc")
    st.to_mtxt(song, "brano.mtxt")                    # MTXT 1.0, un evento per riga
    st.mtxt_to_midi(open("take.mtxt").read(), "take.mid")

La specifica del linguaggio e del formato .st e' in docs/spec/ del
repository di SoundText; i comandi da terminale sono 'st-language'
(check, midi, musicxml, abc, mtxt, events, upgrade, import), 'stcheck', 'st2mid', 'st2musicxml',
'st2abc', 'st2mtxt'.
"""

import os
from typing import Dict, List, Optional, Tuple

from ._i18n import language, set_language, set_translator  # noqa: F401
from .notation import (  # noqa: F401
    BarIssue, Event, Meter, NotationError, Pattern, check_bar_lines, notation_warnings, parse_track_text,
    tokenize, transpose_tokens, validate_track_text,
)
from .song import (  # noqa: F401
    Clip, Part, Song, load_song, read_song, song_from_notation, text_to_song, upgrade_song_text,
)
from .notation import find_references  # noqa: F401
from .accidentals import (  # noqa: F401
    declare_language_version, language_version, normalize_accidentals, normalize_track_text,
)
from .scoretext import ScoreImportError  # noqa: F401
from .instruments import PERCUSSION_ALIASES, percussion_name, percussion_short_name  # noqa: F401

__version__ = "2.14.2"

__all__ = [
    "BarIssue", "Clip", "Event", "Meter", "NotationError", "Part", "Pattern", "Song", "check", "check_bar_lines",
    "language", "load_song", "notation_warnings", "parse", "parse_track_text", "read_song",
    "mtxt_to_midi", "set_language", "set_translator", "song_from_notation", "text_to_song", "to_abc",
    "to_midi", "to_musicxml", "to_mtxt", "tokenize", "transpose_tokens", "upgrade_song_text", "validate",
    "expand_to_text", "events_to_text", "find_references",
    "validate_track_text", "normalize_accidentals", "normalize_track_text", "language_version",
    "declare_language_version", "ScoreImportError", "abc_to_text", "from_abc", "from_musicxml", "musicxml_to_text",
    "PERCUSSION_ALIASES", "percussion_name", "percussion_short_name",
]


def parse(text: str, patterns: Optional[Dict[str, Pattern]] = None, default_octave: int = 4) -> List[Event]:
    """Gli eventi di un testo in notazione (una traccia)."""
    return parse_track_text(text, patterns or {}, default_octave=default_octave)


def validate(text: str, patterns: Optional[Dict[str, Pattern]] = None) -> Tuple[bool, str]:
    """(True, '') se il testo e' valido, altrimenti (False, messaggio)."""
    return validate_track_text(text, patterns or {})


def check(text: str, patterns: Optional[Dict[str, Pattern]] = None, time_sig: str = "4/4",
          metrica_changes=(), pickup=0) -> List[BarIssue]:
    """Gli avvisi che non impediscono di suonare: controlli di battuta e
    testo cantato con troppe sillabe. 'pickup': quarti del levare."""
    return notation_warnings(text, patterns or {}, time_sig, metrica_changes, pickup=pickup)


def expand_to_text(*args, **kwargs) -> str:
    """Vedi st_language.totext.expand_to_text."""
    from .totext import expand_to_text as expand
    return expand(*args, **kwargs)


def events_to_text(*args, **kwargs) -> str:
    """Vedi st_language.totext.events_to_text."""
    from .totext import events_to_text as write
    return write(*args, **kwargs)


def to_midi(song: Song, path: str, only_audible: bool = True) -> str:
    from .midi import song_to_midi
    return song_to_midi(song, path, only_audible=only_audible)


def to_musicxml(song: Song, path: str, only_audible: bool = True) -> str:
    from .musicxml import export_project_to_musicxml
    return export_project_to_musicxml(song, path, only_audible=only_audible)


def _imported(path: str, text: str, messages: list) -> Song:
    song = text_to_song(text, os.path.splitext(os.path.basename(path))[0])
    song.file_warnings += [(1, message) for message in messages]
    return song


def from_musicxml(path: str, chord_track: bool = False) -> Song:
    """Il brano di un file MusicXML (.musicxml, .xml o .mxl compresso). Quello
    che ST-language non sa scrivere e' in song.file_warnings; ScoreImportError
    (un ValueError) se il file non e' valido. Con chord_track le sigle degli
    accordi suonano, nella traccia "Accordi" (muta se la partitura ha gia'
    piu' parti)."""
    from .musicxml_import import musicxml_to_text
    with open(path, "rb") as f:
        return _imported(path, *musicxml_to_text(f.read(), chord_track))


def from_abc(path: str, tune=None, chord_track: bool = False) -> Song:
    """Il brano ABC col numero X: 'tune' (il primo, se manca) di un file.
    Avvisi, errori e chord_track come from_musicxml."""
    from .abc_import import abc_to_text
    with open(path, "rb") as f:
        return _imported(path, *abc_to_text(f.read(), tune, chord_track))


def musicxml_to_text(data, chord_track: bool = False) -> tuple:
    """(testo .st, avvisi) dal contenuto di un file MusicXML, byte o testo."""
    from .musicxml_import import musicxml_to_text as convert
    return convert(data, chord_track)


def abc_to_text(data, tune=None, chord_track: bool = False) -> tuple:
    """(testo .st, avvisi) dal contenuto di un file ABC, byte o testo."""
    from .abc_import import abc_to_text as convert
    return convert(data, tune, chord_track)


def to_abc(song: Song, path: str, only_audible: bool = True) -> str:
    from .abc import export_project_to_abc
    return export_project_to_abc(song, path, only_audible=only_audible)


def to_mtxt(song: Song, path: str, only_audible: bool = True) -> str:
    """Il brano come file MTXT 1.0 (vedi st_language.mtxt); ritorna path."""
    from .mtxt import song_to_mtxt
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(song_to_mtxt(song, only_audible=only_audible))
    return path


def mtxt_to_midi(text: str, path: str) -> str:
    """Un testo MTXT come file MIDI; ritorna path. Solleva
    st_language.mtxt.MtxtError (un ValueError) se il testo non e' valido."""
    from .mtxt import mtxt_to_midi as convert
    return convert(text, path)
