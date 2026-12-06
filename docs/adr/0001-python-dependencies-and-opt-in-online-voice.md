# ADR-0001: Python dependencies in pinned requirement files; the online voice (edge-tts) is opt-in

Date: 2026-12-06 | Status: accepted | Doors: two-way | Review: when Vosk or edge-tts changes major version

**Context:** before this change the teleprompter's Python dependencies existed only as a `pip install vosk==0.3.45`
line in a README, and the read-aloud mode imported `edge-tts` whenever the button was pressed. The author's machine
had both installed by hand. A stranger installing from a fresh clone had no list to install from, and the read-aloud
button sent the script text to Microsoft's online speech service without saying so.
Context of the decision: public hobby/creator tool, one maintainer, no server, goal "anyone installs it locally, nobody
pays, nothing leaves the machine unless the user chooses it".

**Criteria:**
1. A stranger installs from a fresh clone with one command and gets the same versions the author tested.
2. Nothing leaves the machine by default (privacy promise in README).
3. One maintainer keeps it working: no extra tooling to learn or update.

**Veto (step 0):** any option that sends script text to a third party without an explicit user step is out (criterion 2).
That rules out "edge-tts installed and enabled by default".

| Criterion (weight) | A: unchanged (README line, edge-tts on demand) | B: requirements*.txt, top-level pins, edge-tts opt-in | C: lock file with hashes (pip-tools / uv) | comment / risk |
|---|---|---|---|---|
| Fresh-clone install (40 %) | 2: README line only, edge-tts undocumented | 5: `install.sh` installs `requirements.txt`, tested from a fresh clone | 5: same, plus exact transitive versions | |
| Privacy by default (30 %) | 1: veto-level, text sent on first click with no warning | 5: off unless `--with-read-aloud` / `read_aloud = edge` | 5: same switch possible | |
| Maintenance by one person (30 %) | 4: nothing to keep | 4: two short files | 2: lock tooling and re-locking on every bump | |
| **Weighted sum (max 5)** | 2.3 (and vetoed) | **4.7** | 4.1 | |
| Cost | 0 | 0 | 0 money, more upkeep time | |

**Decision:** B. `voice-prompter/requirements.txt` pins `vosk==0.3.45`; `voice-prompter/requirements-read-aloud.txt`
pins `edge-tts==7.3.1` (the versions running on the author's machine). `install.sh` installs the first always and the
second only with `--with-read-aloud`, which also sets `read_aloud = edge`. The server creates the reader only when that
setting is `edge`; otherwise `POST /read` answers 409 with the privacy reason. The speech model is downloaded with a
fixed SHA-256 check.

**Rejected alternatives:**
- A (unchanged): fails criterion 1 and is vetoed by criterion 2.
- C (hash-locked transitive dependencies): stronger supply-chain guarantee, but the tool has two direct dependencies and
  one maintainer; re-locking on every bump costs more than it protects here. Revisit if a dependency is compromised or
  the dependency list grows.
- Replacing edge-tts with an offline voice (e.g. Piper): no internet and no third party, but a new model download and
  a different timing API for word-by-word movement; out of scope for making the tool installable.

**Consequences:**
- Transitive dependencies (aiohttp, requests, ...) float within what the pinned packages allow: a broken upstream
  release can break a fresh install until the pin is bumped.
- Users who want read-aloud take one extra, explicit step and see the Microsoft warning in README, `install.sh` and the 409
  message.
- Changing a pinned version = edit the requirements file, run the tests in README, and re-run the fresh-clone install.
