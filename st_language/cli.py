"""
Comandi da terminale della libreria ST-language.

    st-language check brano.st          controlla la sintassi e gli avvisi
    st-language midi brano.st -o x.mid  esporta in MIDI
    st-language musicxml brano.st       esporta la partitura MusicXML
    st-language abc brano.st            esporta in notazione ABC
    st-language mtxt brano.st           esporta in MTXT (formato di esecuzione)
    st-language mtxt brano.mtxt         converte un file MTXT in MIDI
    st-language events brano.st         gli eventi (JSON), per verifiche
    st-language upgrade brano.st        converte un file di prima della 2.12
    st-language accidentals brano.st    riscrive bemolli e diesis (--style symbols|ascii)
    st-language import brano.musicxml   converte in .st un file MusicXML (.musicxml, .xml, .mxl) o ABC

Un file senza tracce (solo notazione, anche '-' = standard input) e' un
brano di una traccia: --instrument ne sceglie lo strumento, --tempo e
--time il tempo e la metrica. Scorciatoie installate col pacchetto:
stcheck, st2mid, st2musicxml, st2abc, st2mtxt.
"""

import argparse
import json
import math
import os
import re
import sys
from dataclasses import asdict
from typing import List, Optional

from . import __version__
from ._i18n import set_language, tr
from .notation import NotationError, notation_warnings, validate_track_text
from .song import Song, load_song, text_to_song, unused_pattern_errors, upgrade_song_text
from .stfile import parse_bpm


def _read(source: str, instrument: str, tempo: Optional[float], time_sig: Optional[str]) -> Song:
    song = text_to_song(sys.stdin.read(), "stdin", instrument) if source == "-" else load_song(source, instrument)
    if tempo:
        song.tempo_bpm = tempo
        song.tempo_changes = []
    if time_sig:
        song.time_sig = time_sig
        song.metrica_changes = []
    return song


def tempo(raw: str):
    """--tempo: intero o coi decimali, come Tempo: nel file (argparse ne usa
    il nome nel messaggio d'errore: "invalid tempo value")."""
    bpm = parse_bpm(raw)
    if not (math.isfinite(bpm) and bpm > 0):
        raise ValueError(raw)
    return bpm


def meter(raw: str) -> str:
    """--time: una metrica N/D senza zeri ("invalid meter value" altrimenti)."""
    m = re.match(r"^\s*(\d+)\s*/\s*(\d+)\s*$", raw)
    if not m or not int(m.group(1)) or not int(m.group(2)):
        raise ValueError(raw)
    return f"{int(m.group(1))}/{int(m.group(2))}"


def _line_col(text: str, offset: int):
    line = text.count("\n", 0, offset) + 1
    col = offset - (text.rfind("\n", 0, offset) + 1) + 1
    return line, col


def check(song: Song, source: Optional[str] = None) -> int:
    """Stampa errori e avvisi; ritorna il numero di errori."""
    errors = 0
    for line, message in song.file_warnings:
        print(f"{source or song.name}:{line}: {tr('avviso')}: {message}")
    for name, message in unused_pattern_errors(song):
        print(f"Pattern %{name}: {tr('avviso')}: {message}")
    for part in song.tracks:
        if part.is_audio:
            continue
        ok, msg = validate_track_text(part.text, song.patterns, default_octave=part.instrument.default_octave)
        if not ok:
            errors += 1
            print(f"{part.name}: {tr('errore')}: {msg}")
            continue
        for w in notation_warnings(part.text, song.patterns, song.time_sig, song.metrica_changes,
                                   default_octave=part.instrument.default_octave, pickup=song.pickup,
                                   key=song.key, key_changes=song.key_changes):
            line, col = _line_col(part.text, w.char_start)
            print(f"{part.name}:{line}:{col}: {tr('avviso')}: {w.message}")
    if not errors:
        print(tr("{n} tracce, nessun errore", n=len([t for t in song.tracks if not t.is_audio])))
    return errors


def events_json(song: Song) -> List[dict]:
    """Gli eventi di ogni traccia; NotationError (o ValueError) se una
    traccia ha un errore di sintassi."""
    out = []
    for part in song.tracks:
        if part.is_audio:
            continue
        events = []
        for ev in part.parsed_events(song.patterns, meter=song.meter()):
            d = {k: v for k, v in asdict(ev).items() if v is not None and not (k == "voice" and v == 1)}
            events.append(d)
        out.append({"track": part.name, "instrument": part.instrument.name, "events": events})
    return out


def _output(source: str, out: Optional[str], ext: str) -> str:
    if out:
        return out
    base = "stdin" if source == "-" else os.path.splitext(source)[0]
    return base + ext


def main(argv: Optional[List[str]] = None, command: Optional[str] = None) -> int:
    set_language()
    parser = argparse.ArgumentParser(prog="st-language" if command is None else None,
                                     description="ST-language " + __version__)
    if command is None:
        parser.add_argument("command", choices=["check", "midi", "musicxml", "abc", "mtxt", "events", "upgrade", "accidentals", "import"])
    parser.add_argument("files", nargs="+", help=tr("file .st o di sola notazione ('-' = standard input)"))
    parser.add_argument("-o", "--output", help=tr("file di uscita (con un solo file in ingresso)"))
    parser.add_argument("--instrument", default="Piano", help=tr("strumento per i file di sola notazione"))
    parser.add_argument("--tempo", type=tempo, help=tr("tempo in BPM (sostituisce quello del file)"))
    parser.add_argument("--time", dest="time_sig", type=meter, help=tr("metrica, es. 3/4 (sostituisce quella del file)"))
    parser.add_argument("--lang", help=tr("lingua dei messaggi: it, en, fr, es"))
    parser.add_argument("--style", choices=["symbols", "ascii"], default="symbols",
                        help=tr("per 'accidentals': ♭ ♯ (symbols) o b # (ascii)"))
    parser.add_argument("--tune", help=tr("per 'import' da ABC: il numero X: del brano (altrimenti tutti)"))
    parser.add_argument("--chords", action="store_true",
                        help=tr("per 'import': una traccia che suona le sigle degli accordi"))
    parser.add_argument("--all-tracks", action="store_true", help=tr("esporta anche le tracce in Mute"))
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)
    command = command or args.command
    set_language(args.lang)
    if args.output and len(args.files) > 1:
        parser.error(tr("-o vale con un solo file"))
    status = 0
    for source in args.files:
        if command == "mtxt" and source.lower().endswith(".mtxt"):
            status = max(status, _mtxt_to_midi(source, _output(source, args.output, ".mid")))
            continue
        if command == "upgrade":
            status = max(status, _upgrade(source, args.output))
            continue
        if command == "import":
            status = max(status, _import(source, args.output, args.tune, args.chords))
            continue
        if command == "accidentals":
            status = max(status, _accidentals(source, args.output, args.style))
            continue
        try:
            song = _read(source, args.instrument, args.tempo, args.time_sig)
        except (OSError, UnicodeDecodeError) as e:
            print(f"{source}: {e}", file=sys.stderr)
            status = 2
            continue
        if command == "check":
            if len(args.files) > 1:
                print(f"== {source}")
            status = max(status, 1 if check(song, source) else 0)
        elif command == "events":
            try:
                events = events_json(song)
            except (NotationError, ValueError) as e:
                print(f"{source}: {tr('errore')}: {e}", file=sys.stderr)
                status = 1
                continue
            json.dump(events, sys.stdout, ensure_ascii=False, indent=1)
            print()
        else:
            if check_quiet(song):
                print(tr("{source}: errori di sintassi, niente esportazione (vedi st-language check)",
                         source=source), file=sys.stderr)
                status = 1
                continue
            try:
                path = _export(song, command, source, args.output, not args.all_tracks)
            except OSError as e:
                print(f"{source}: {e}", file=sys.stderr)
                status = 2
                continue
            print(path)
    return status


def _export(song: Song, command: str, source: str, out: Optional[str], only_audible: bool) -> str:
    """Scrive il brano nel formato del comando; ritorna il file scritto."""
    if command == "midi":
        from .midi import song_to_midi
        return song_to_midi(song, _output(source, out, ".mid"), only_audible=only_audible)
    if command == "mtxt":
        from .mtxt import song_to_mtxt
        path = _output(source, out, ".mtxt")
        text = song_to_mtxt(song, only_audible=only_audible)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        return path
    if command == "abc":
        from .abc import export_project_to_abc
        return export_project_to_abc(song, _output(source, out, ".abc"), only_audible=only_audible)
    from .musicxml import export_project_to_musicxml
    return export_project_to_musicxml(song, _output(source, out, ".musicxml"), only_audible=only_audible)


def _read_text(source: str) -> str:
    """Il testo da riscrivere, con le sue fini di riga."""
    if source == "-":
        return sys.stdin.read()
    with open(source, encoding="utf-8", newline="") as f:
        return f.read()


def _backup_path(source: str) -> str:
    """Dove tenere l'originale: .bak, o .bak2, .bak3... se c'e' gia', per non
    perdere una copia precedente."""
    path, number = source + ".bak", 1
    while os.path.lexists(path):
        number += 1
        path = f"{source}.bak{number}"
    return path


def _upgrade(source: str, out: Optional[str]) -> int:
    """st-language upgrade file.st: il file per la regola dei pattern della
    2.12, stesso suono. Senza -o lo riscrive, tenendo l'originale in .bak (.bak2...
    se c'e' gia')."""
    try:
        text = _read_text(source)
        upgraded = upgrade_song_text(text)
        if source == "-" and not out:
            sys.stdout.write(upgraded)
            return 0
        if upgraded == text and not out:
            print(tr("{source}: gia' aggiornato", source=source))
            return 0
        if not out:
            os.replace(source, _backup_path(source))
        path = out or source
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(upgraded)
    except (OSError, UnicodeDecodeError) as e:
        print(f"{source}: {e}", file=sys.stderr)
        return 2
    except NotationError as e:
        print(f"{source}: {tr('errore')}: {e}", file=sys.stderr)
        return 1
    print(path)
    return 0


def _accidentals(source: str, out: Optional[str], style: str) -> int:
    """st-language accidentals file.st: bemolli e diesis scritti con i simboli
    (♭ ♯) o con le lettere (b #), stesso suono. Senza -o riscrive il file,
    tenendo l'originale in .bak (.bak2... se c'e' gia'); con i simboli la riga 'ST:' va a 2.13."""
    from .accidentals import declare_language_version, normalize_accidentals
    try:
        text = _read_text(source)
        result = normalize_accidentals(text, style)
        if style == "symbols":
            result = declare_language_version(result)
        if source == "-" and not out:
            sys.stdout.write(result)
            return 0
        if result == text and not out:
            print(tr("{source}: gia' scritto cosi'", source=source))
            return 0
        if not out:
            os.replace(source, _backup_path(source))
        path = out or source
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(result)
    except (OSError, UnicodeDecodeError) as e:
        print(f"{source}: {e}", file=sys.stderr)
        return 2
    except NotationError as e:
        print(f"{source}: {tr('errore')}: {e}", file=sys.stderr)
        return 1
    print(path)
    return 0


def _import(source: str, out: Optional[str], tune: Optional[str], chords: bool = False) -> int:
    """st-language import file: una partitura MusicXML o ABC come .st, con gli
    avvisi su cio' che non si puo' scrivere. Un file ABC con piu' brani da' un .st
    per ciascuno (nome-NUMERO.st). Senza -o non riscrive un file che c'e' gia'."""
    from .abc_import import read_tunes, tune_to_text
    from .musicxml_import import musicxml_to_text
    from .scoretext import ScoreImportError

    status = 0
    try:
        if source == "-":
            data = sys.stdin.buffer.read()
        else:
            with open(source, "rb") as f:
                data = f.read()
        # si riconosce dal contenuto: un archivio, un documento XML (anche UTF-16), o testo ABC
        is_xml = data.startswith((b"PK\x03\x04", b"\xff\xfe", b"\xfe\xff")) or data[:300].lstrip(b"\xef\xbb\xbf \t\r\n")[:1] == b"<"
        if is_xml:
            jobs = [("", lambda: musicxml_to_text(data, chords))]
        else:
            tunes = [(number, lines) for number, lines in read_tunes(data) if tune is None or number == tune]
            if not tunes:
                raise ScoreImportError(tr("Il file non ha il brano X:{number}", number=tune))
            if out and len(tunes) > 1:
                raise ScoreImportError(tr("Il file ha {n} brani: con -o serve --tune", n=len(tunes)))
            suffixes: List[str] = []
            for number, _lines in tunes:
                suffix = "-" + (re.sub(r"[^\w-]+", "_", number) or "1") if len(tunes) > 1 else ""
                suffixes.append(suffix if suffix not in suffixes else f"{suffix}-{len(suffixes) + 1}")
            jobs = [(suffix, lambda lines=lines: tune_to_text(lines, chords)) for suffix, (_n, lines) in zip(suffixes, tunes)]
    except OSError as e:
        print(f"{source}: {e}", file=sys.stderr)
        return 2
    except ScoreImportError as e:
        print(f"{source}: {tr('errore')}: {e}", file=sys.stderr)
        return 1
    for suffix, convert in jobs:
        name = source + (f" (X:{suffix[1:]})" if suffix else "")
        try:
            text, messages = convert()
            for message in messages:
                print(f"{name}: {tr('avviso')}: {message}", file=sys.stderr)
            if source == "-" and not out:
                sys.stdout.write(text)
                continue
            path = _output(source, out, suffix + ".st")
            if not out and os.path.lexists(path):
                message = tr("{path} esiste gia': scegli il file di uscita con -o", path=path)
                print(f"{name}: {message}", file=sys.stderr)
                status = max(status, 2)
                continue
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        except OSError as e:
            print(f"{name}: {e}", file=sys.stderr)
            status = max(status, 2)
            continue
        except ScoreImportError as e:
            print(f"{name}: {tr('errore')}: {e}", file=sys.stderr)
            status = max(status, 1)
            continue
        print(path)
    return status


def _mtxt_to_midi(source: str, path: str) -> int:
    """st-language mtxt file.mtxt: il file MTXT come MIDI."""
    from .mtxt import MtxtError, mtxt_to_midi
    try:
        with open(source, encoding="utf-8") as f:
            text = f.read()
        mtxt_to_midi(text, path)
    except (OSError, UnicodeDecodeError) as e:
        print(f"{source}: {e}", file=sys.stderr)
        return 2
    except MtxtError as e:
        print(f"{source}: {e}", file=sys.stderr)
        return 1
    print(path)
    return 0


def check_quiet(song: Song) -> int:
    return sum(1 for part in song.tracks if not part.is_audio and not validate_track_text(
        part.text, song.patterns, default_octave=part.instrument.default_octave)[0])


def check_main(argv=None) -> int:
    return main(argv, command="check")


def midi_main(argv=None) -> int:
    return main(argv, command="midi")


def musicxml_main(argv=None) -> int:
    return main(argv, command="musicxml")


def abc_main(argv=None) -> int:
    return main(argv, command="abc")


def mtxt_main(argv=None) -> int:
    return main(argv, command="mtxt")


if __name__ == "__main__":
    sys.exit(main())
