"""
Prova SoundText con la libreria appena costruita, prima di pubblicarla.

    python soundtext_check.py CARTELLA_DI_SOUNDTEXT PACCHETTO.whl [-n PROCESSI]

Installa la wheel ed esegue i test di SoundText. Se qualcuno fallisce lo
riprova con la versione della libreria che quella versione di SoundText fissa
in constraints.txt: chi fallisce anche li' non dipende da questa modifica.
Esce con 1 se la libreria nuova rompe almeno un test.
"""

import argparse
import glob
import json
import os
import re
import subprocess
import sys

# I file piu' lenti (generatori di brani, audio, plugin): il resto della suite
# passa dalle stesse funzioni della libreria. Un file di test nuovo si esegue.
SLOW = {
    "test_audio_tracks_gui", "test_generator_quality", "test_harmony_check", "test_melody_generate",
    "test_mobile_engine", "test_mobile_orchestra", "test_plugins", "test_quick_song_gui", "test_quicksong",
    "test_reggae_hiphop", "test_riprese", "test_rocknroll_corale_riprese", "test_second_voice_and_returns",
    "test_terzine",
}
LAST_FAILED = os.path.join(".pytest_cache", "v", "cache", "lastfailed")


def install(what: str) -> None:
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--no-deps", "--force-reinstall", what],
                   check=True)


def run_tests(folder: str, tests: list, processes: str) -> set:
    """I test falliti."""
    path = os.path.join(folder, LAST_FAILED)
    if os.path.exists(path):
        os.remove(path)
    arguments = os.path.join(folder, ".st_language_tests")
    with open(arguments, "w", encoding="utf-8") as f:
        f.write("\n".join(tests) + "\n")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    code = subprocess.run([sys.executable, "-m", "pytest", "-q", "-n", processes, "--dist", "loadfile",
                           "@" + os.path.basename(arguments)], cwd=folder, env=env).returncode
    failed = set()
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            failed = set(json.load(f))
    if code and not failed:
        sys.exit(f"pytest si e' fermato (codice {code}) senza dire quali test falliscono")
    return failed


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("folder")
    parser.add_argument("wheel")
    parser.add_argument("-n", default="auto")
    args = parser.parse_args()
    wheel = os.path.abspath(args.wheel)
    files = sorted(os.path.relpath(f, args.folder).replace(os.sep, "/")
                   for f in glob.glob(os.path.join(args.folder, "tests", "test_*.py")))
    tests = [f for f in files if os.path.basename(f)[:-3] not in SLOW]
    print(f"{len(tests)} file di test su {len(files)}, libreria {os.path.basename(wheel)}", flush=True)
    install(wheel)
    failed = run_tests(args.folder, tests, args.n)
    if not failed:
        print("SoundText funziona con questa libreria")
        return 0
    with open(os.path.join(args.folder, "constraints.txt"), encoding="utf-8") as f:
        pinned = re.search(r"^st-language==\S+", f.read(), re.M)
    if not pinned:
        sys.exit("constraints.txt non fissa la versione di st-language: niente confronto")
    print(f"{len(failed)} test falliti: li riprovo con {pinned.group()}", flush=True)
    install(pinned.group())
    try:
        before = run_tests(args.folder, sorted(failed), args.n)
    finally:
        install(wheel)
    for name in sorted(failed & before):
        print(f"fallisce anche con {pinned.group()}: {name}")
    broken = sorted(failed - before)
    for name in broken:
        print(f"::error::ROTTO dalla libreria nuova: {name}")
    print(f"rotti dalla libreria nuova: {len(broken)}, gia' falliti prima: {len(failed & before)}")
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
