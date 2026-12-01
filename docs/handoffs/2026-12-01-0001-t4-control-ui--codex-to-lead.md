# Handoff: 0001-t4 — control UI (codex → lead)

- **Date:** 2026-12-01
- **Type:** return
- **Ledger:** 0001
- **Spec:** [0001](../specs/0001-audio-reactive-visuals.md)
- **Plan:** [0001 T4](../plans/0001-audio-reactive-visuals.md)
- **Dispatch:** [acknowledged handoff](2026-12-01-0001-t4-control-ui--lead-to-codex.md)
- **ADR:** [native renderer](../decisions/0002-native-renderer.md)
- **Branch:** orch/0001-t4-control-ui
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-bc037c47-b6b9e50cba85092a
- **Base commit:** dd408077f32a910a9935c6ff7cd2c61138c79b23
- **PR:** https://github.com/pepperhorn/visualz/pull/9 (draft)
- **Port:** 5214 (no persistent server left running)
- **Status:** closed

## Goal

Replace the placeholder with a phone-friendly static control UI using the merged T1 contracts, verified off-device against its neutral workers.

## Context you need

The spec, plan, dispatch and ADR above are the source of scope. Read the [T1 return](2026-11-14-0001-t1-scaffold--codex-to-lead.md) for server and worker contracts. The show Pi was not accessed. GBrain search found no matching Visualz project page; no GBrain pages were used or written.

## Scope

- **In:** web/**, tests/web/**, dispatch acknowledgement and this return.
- **Out:** Other tasks, server/schema changes, mixer/recording, hardware access and deployment.
- **Files owned/changed:** web/index.html, tests/web/test_control.py, tests/web/test_browser.py and the two task handoffs.

## Acceptance criteria

- [x] Control-side controls for AC1, AC3–AC13 and AC20–AC24 are implemented against T1 contracts.
- [x] Phone portrait layout, persistent blackout and slide controls, level meter, automatic reconnect, two-client synchronization.
- [x] Off-device tests exercise schema drafts, HTTP/WebSocket protocols and phone interactions.
- [x] Draft PR prepared with verification and committed handoff.
- [ ] Actual rendering, uploaded-font appearance, theme-resolved previews, hardware timing and physical-device behavior need T2/T3 integration and the Pi smoke gate.

## What changed

`web/index.html` is self-contained: CSS and vanilla module JavaScript, no CDN, dependency or build step. Existing packaging installs only this file, so no packaging changes are needed.

Sections are Live, Look, Audio, Overlays, Scenes, Assets and System. The UI provides all eight modes, auto-cycle, live variables, server-rendered overlay previews, overlay creation/editing/order/live/clear/import/export, scene saving and recall, picture-set editing and ordering, image/logo/clip/font uploads, per-clip playback settings, kaleido source selection, palette and theme editing, audio device and channel selection, camera settings/snap/delete/latest-photo display, output/profile controls and stage restart. Camera controls hide when no camera is reported. Rejected hand edits show file/error/kind/resolved and total counts, with the existing dismiss command.

Forms derive fields, choices, bounds and nested editors from `/api/schemas`. Optional text styles can be added individually. Colours support hex with alpha, theme tokens and a colour picker. Uploaded font assets are selectable separately from bundled font names. Unstructured mode parameter objects use JSON fields because T1 publishes no parameter schemas.

## Verify with

```bash
python3.11 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/ruff check . && .venv/bin/pytest
xvfb-run -a .venv/bin/pytest -q
```

Optional browser coverage needs `.venv/bin/pip install playwright` and `.venv/bin/playwright install chromium`; protocol-module coverage needs Node. Both were installed/available here. They are test tools only, not runtime requirements. Tests skip those optional portions when unavailable.

## Verification output

```text
$ .venv/bin/ruff check . && .venv/bin/pytest
All checks passed!
159 passed, 3 skipped

$ xvfb-run -a .venv/bin/pytest -q
162 passed, 1 warning
```

The three headless skips are the existing GL/smoke/process tests; all pass under Xvfb. The warning is pygame's upstream pkg_resources deprecation.

Chromium at 390×844 verified no horizontal overflow, mode/blackout/now-playing changes, full colour-depth selection, custom palette creation/use, overlay text editing, scene saving, real image upload and picture-set insertion, camera visibility from telemetry, two-client sync and reconnect. Node exercises unique command IDs, pending-versus-complete handling, readable errors, disconnect uncertainty, no command replay, exponential reconnect and HTTP patches. Server tests exercise the installed HTML route, schema retrieval, preview, scene recall and two clients using a camera command double.

Orch-deslop: removed an unused connection flag and a redundant browser test operation; formatted the code and tests and replaced fixed browser waits with response waits. Re-read the diff and prose, then re-ran verification.

## Decisions made

- HTTP mutations provide validation errors and authoritative responses. WebSocket state broadcasts synchronize clients; telemetry drives meters and camera status; worker commands use WebSocket with UUID/random IDs. Reconnect fetches fresh state, and uncertain commands are not replayed.
- Settings apply on control change/blur and persist through the existing server. Collection edits auto-save full validated documents through PUT. No offline mutation queue is kept.
- Keep the page self-contained to preserve current installed-package behavior. Browser/node testing adds no package or deployment dependency.
- Existing schema names drive fields; bundled font choices follow the design mockup list. Actual font availability/rendering remains T3's responsibility.

## Open questions and out-of-scope issues

- T1's `render_preview(template, variables, size)` call in `visualz/server/__init__.py` supplies no theme or data directory. T3/lead should check how preview rendering resolves custom theme colours and uploaded image/font paths. This UI uses the existing endpoint and does not duplicate renderer layout. Current T1 previews are transparent placeholders.
- No physical Pi, HDMI/projector, USB audio/multichannel interface, webcam, actual shader transitions or real font/logo rendering was tested. No sub-100-ms stage latency claim is made from off-device tests.
- Settings dictionaries can be created/edited, but the existing recursive PATCH merge offers no key-deletion operation. The UI does not offer a misleading remove button for settings dictionary entries.

## Return

- **Outcome:** control-side implementation complete; ready for independent review and worker integration.
- **Commits:** dispatch acknowledgement 63c8d74; implementation and return 2ce0e08; subsequent documentation commit records the PR URL.
- **Follow-ups:** review the draft PR; integrate with T2/T3 and verify preview context and real hardware criteria before deployment.
- **For GBrain (lead to promote):** packaged web assets currently include only index.html; keep static assets inline or update packaging when splitting files. The preview seam needs a source for theme and uploaded-asset context.
