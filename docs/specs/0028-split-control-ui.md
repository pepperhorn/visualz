# 0028 — Split the control UI into ES modules

- **Status:** approved (human accepted suggestion S19, 2026-12-02)
- **Ledger:** 0028 · **Plan:** ../plans/0028-split-control-ui.md
- **Author:** lead · **Date:** 2026-12-02

## Problem
`web/index.html` holds the whole control UI in one 2,819-line file: HTML, CSS (before line 772) and one inline `<script type="module">`. Every UI task has to own that file, so UI work runs one task at a time and reviews are large. That applies to 0014, 0017-T2, 0024-T3, and next the 0026 Lights UI. The recorder UI already uses separate files (`web/recorder/recorder.js`, `recorder.css`), and the server serves `/web` statically (`visualz/server/__init__.py:581`).

## Goals
- G1. Move the CSS into `web/control.css` and the script into a few ES modules under `web/js/`, loaded natively with no build step. Split along existing UI sections: core (state, websocket, API helpers), live, scenes/overlays, assets, palettes and pickers, system, audio, and a module for future sections such as Lights.
- G2. `index.html` keeps the markup and loads `control.css` and `js/main.js`.
- G3. No behaviour change. The existing web tests pass unchanged except for import paths. The page works offline, with no CDN.
- G4. New sections are added as new modules, so tasks can own disjoint files.
- G5. Installed wheels include the new files (package data / `share/visualz/web` data-files).

## Non-goals
- Any visual or behaviour change, a framework, a bundler, TypeScript, or recorder UI changes.

## Constraints
- **A pure move:** each moved line is byte-identical apart from module import/export boilerplate. A reviewer must be able to check that with a move-aware diff (`git diff --color-moved`).
- **Browser support:** the browsers the tests already use (Chromium), plus mobile Safari. Plain ES modules work in both.
- **Caching:** if the server sets cache headers for `/web`, keep `index.html` and modules consistent (for example a version query string). Don't ship a page with a stale mix of old and new modules after an upgrade.

## Acceptance criteria
- [ ] AC1 — `web/index.html` holds markup only, under 800 lines. CSS and JS live in separate files under `web/`.
- [ ] AC2 — No module is over about 600 lines, and each UI section is its own module.
- [ ] AC3 — `ruff check . && pytest` pass, including every `tests/web/**` browser test, with no test behaviour changed.
- [ ] AC4 — An installed wheel serves every new file (test).
- [ ] AC5 — A move-aware diff shows no logic changes.

## Open questions
None.

## Scheduling
This task must start only after the open PRs that edit `web/index.html` merge or close: #31 (0014) and #36 (0024-T3). Otherwise they all conflict. The 0026 T5 Lights UI then builds on the split.
