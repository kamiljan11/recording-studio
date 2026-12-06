@AGENTS.md

When changing code here: settings belong in `studio_config.py` (one parser for all parts), each part talks to the
others only through their CLI (`recorder.py status --json|toggle|preview`, `active_profile.py --json`, `pick_mic.py`),
and every change keeps `./doctor.py` and the tests listed in README.md passing.
