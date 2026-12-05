"""Load a script file into the teleprompter under its name (file name without .txt by default).

Run:  python -m voice_prompter.load scripts/ai-95-procent-v17.txt [--name "..."] [--port 8765]
Running server -> it switches to the script at once; server off -> saved for its next start.
"""
from __future__ import annotations

import argparse
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

from . import library, store


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Load a script file into the teleprompter")
    p.add_argument("file", type=Path)
    p.add_argument("--name", help="name shown in the teleprompter bar (default: file name)")
    p.add_argument("--port", type=int, default=8765)
    args = p.parse_args(argv)
    text = args.file.read_text(encoding="utf-8")
    name = args.name or args.file.stem
    req = urllib.request.Request(f"http://127.0.0.1:{args.port}/script?name={quote(name)}",
                                 data=text.encode("utf-8"), method="POST",
                                 headers={"Content-Type": "text/plain; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            r.read()
        print(f"loaded into the running teleprompter: {name}")
    except urllib.error.HTTPError as e:
        print(f"teleprompter refused the script: HTTP {e.code} {e.read().decode(errors='replace')[:200]}",
              file=sys.stderr)
        return 1
    except (urllib.error.URLError, OSError):
        store.save(text, library.add(text, name)[:-4])  # as the server would: also in the list (L)
        print(f"teleprompter not running; saved for its next start: {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
