# 0014 — Preview picker plan

Spec: [0014-preview-picker](../specs/0014-preview-picker.md). Single task, key `0014`.

## T1 — Shared preview picker (key 0014)
- Depends on: main at the base commit. 0024-T1 is in flight but doesn't touch the web UI or the server routes this task changes. 0024-T3 and 0017-T2 build on this picker, so merge it first.
- Owns: `web/index.html`; the bundled font route in `visualz/server/__init__.py` (route plus handler only); new tests under `tests/web/` and `tests/server/` for this feature; the 0014 handoffs.
- Acceptance: spec AC1–AC8.
- Verify: `.venv/bin/ruff check . && .venv/bin/pytest` (Chromium/Xvfb browser tests included). Also take screenshots of the palette, font and asset pickers at 360 px and 1280 px and attach them to the PR.
