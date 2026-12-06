# ADR-0002: One settings file (studio.conf) read through studio_config.py for all three parts

Date: 2026-12-06 | Status: accepted | Doors: two-way | Review: when a fourth part or a GUI for settings is added

**Context:** the camera device (`/dev/v4l/by-id/usb-Razer_Inc_Razer_Kiyo_Pro_Ultra-video-index0`), capture size, fps,
VAAPI device and the checkout path (`~/laptop-setup`) were hardcoded in six files across `camera/`, `recorder/` and
`voice-prompter/`, in Python and in shell. Any other camera or folder meant editing code in several places.
Context of the decision: public tool for strangers with other hardware; one maintainer; shell and Python must agree.

**Criteria:**
1. A stranger adapts it to their hardware without editing code (camera, size, fps, encoder).
2. Python and shell read the same values with the same validation: a typo is an error, never a silent default.
3. One maintainer: the decision "where does a setting live" is hidden in one module (Parnas).

| Criterion (weight) | A: unchanged (hardcoded) | B: environment variables only | C: `studio.conf` + `studio_config.py` (env overrides) | comment / risk |
|---|---|---|---|---|
| No code edits for other hardware (40 %) | 1: edit six files | 3: works, but must be exported in every launcher, desktop entry and shell | 5: `studio_config.py set camera NAME` once | |
| Same validation in shell and Python (30 %) | 3: nothing to validate | 2: each reader parses on its own | 5: shell calls `studio_config.py get`, one parser | |
| One place to change (30 %) | 1: six places | 3: names spread across files | 5: `DEFAULTS` + `_VALID` in one module | |
| **Weighted sum (max 5)** | 1.6 | 2.7 | **5.0** | |
| Cost | 0 | 0 | 0 | |

**Decision:** C. `~/.config/recording-studio/studio.conf` (`key = value`, XDG aware), environment `STUDIO_<KEY>`
overrides it for one run. Unknown keys and invalid values raise with the line number. Shell scripts read values via
`studio_config.py get KEY`. The teleprompter finds the other parts relative to its checkout (`STUDIO_ROOT` overrides)
and reads settings through `voice_prompter/studio.py`, which falls back to safe defaults (`read_aloud = off`) when the
file is broken. `doctor.py` reports a broken file instead of guessing.

**Rejected alternatives:**
- A: every stranger would patch code; updates would conflict with their patches.
- B: no file to inspect, values lost between the desktop entry and a terminal; validation duplicated in each reader.
- TOML/INI via a library: adds a parser dependency for six flat keys; `tomllib` is read-only, so `set` would still need
  a writer.

**Consequences:**
- A user upgrading from the hardcoded version must run `./studio_config.py set camera NAME` once (the recorder, panel and
  `doctor.py` say so).
- New settings = add to `DEFAULTS` and `_VALID`, document in README's settings table, test in `test_studio_config.py`.
- `camera/mic.conf` and `camera/profile.conf` stay as the author's examples; per-user microphone choice remains in the
  camera panel.
