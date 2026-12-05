"""The script library: every script you can pick in the teleprompter (key L), one .txt file each.

scripts/<name>.txt -> name = file name without .txt. Files dropped into scripts/ show up in the list
at once; a script saved in the editor (E) is added here too, so switching never loses pasted text.
Only plain file names inside the folder are accepted (no paths), the list shows the newest first.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .align import tokenize

DIR = Path(__file__).resolve().parent.parent / "scripts"
MAX_BYTES = 1_000_000  # same cap as a POSTed script


@dataclass(frozen=True)
class Entry:
    file: str      # "ai-95-procent-v17.txt"
    name: str      # "ai-95-procent-v17"
    words: int
    modified: str  # ISO 8601 local time


def entries(directory: Path = DIR) -> list[Entry]:
    out = []
    root = directory.resolve()
    for p in directory.glob("*.txt"):
        try:
            st = p.stat()
            if st.st_size > MAX_BYTES or not p.is_file() or p.resolve().parent != root:  # same rule as path_of()
                continue
            words = len(tokenize(p.read_text(encoding="utf-8", errors="replace")))
        except OSError:  # removed or unreadable between glob and read: just not listed
            continue
        when = datetime.fromtimestamp(st.st_mtime).astimezone().isoformat(timespec="seconds")
        out.append((st.st_mtime, Entry(p.name, p.stem, words, when)))
    return [e for _, e in sorted(out, key=lambda x: x[0], reverse=True)]


def path_of(file: object, directory: Path = DIR) -> Path:
    """The library file for a name from the UI; ValueError for anything that is not a plain .txt name in it."""
    if not isinstance(file, str) or not file.endswith(".txt") or os.sep in file or file.startswith(".") or "\0" in file:
        raise ValueError("zła nazwa pliku skryptu")
    p = directory / file
    if p.resolve().parent != directory.resolve() or not p.is_file():
        raise ValueError(f"nie ma skryptu {file!r}")
    return p


def read(file: object, directory: Path = DIR) -> tuple[str, str]:
    """(text, name) of a library script."""
    p = path_of(file, directory)
    if p.stat().st_size > MAX_BYTES:
        raise ValueError("skrypt za duży")
    return p.read_text(encoding="utf-8", errors="replace"), p.stem


def file_name(name: str) -> str:
    """A safe file name for a script name (keeps Polish letters, spaces, -, _, ., brackets)."""
    base = re.sub(r"[^\w\- .()]", "_", name).strip(" .")[:100]
    return (base or "skrypt") + ".txt"


def add(text: str, name: str, directory: Path = DIR) -> str:
    """Keep a script saved in the editor; another text under an existing name gets " (2)", " (3)"... File name."""
    directory.mkdir(parents=True, exist_ok=True)
    first = file_name(name)
    stem = first[:-4]
    for n in range(1, 1000):
        f = first if n == 1 else f"{stem} ({n}).txt"
        p = directory / f
        try:
            with p.open("x", encoding="utf-8") as fh:  # exclusive: two saves at once never share a file
                fh.write(text)
            return f
        except FileExistsError:
            pass
        try:
            if p.read_text(encoding="utf-8", errors="replace") == text:
                return f  # the same text is already there (e.g. picked from the list, then saved unchanged)
        except OSError:  # e.g. a folder with that name: try the next number
            pass
    raise ValueError("za dużo wersji tej nazwy")
