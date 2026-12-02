# Handoff: 0003-t3 — Recorder phone page (Codex → lead)

- **Date:** 2026-12-02
- **Type:** return
- **Ledger:** 0003 · **Spec:** [USB recording](../specs/0003-usb-recording.md) · **Plan:** [T3](../plans/0003-usb-recording.md)
- **Dispatch:** [acknowledgement](2026-12-02-0003-t3-recorder-ui--lead-to-codex.md)
- **Branch:** `orch/0003-t3-recorder-ui`
- **Worktree:** `/home/t3box/.t3/worktrees/visualz/t3-52b819d9-b547fc814f702da2`
- **Base commit:** `a5efe6c`
- **Initial implementation commit:** `cd697d1706f399c3350cb1d5e5f3c8ff3e13676d`; later commits record the PR and fix-round changes
- **PR:** https://github.com/pepperhorn/visualz/pull/18 (draft against main)
- **Port:** development 5233; recorder deployment 5212; test fixtures use ephemeral ports
- **Status:** closed
- **Outcome:** first-test page complete against the pinned fake contract; integration and hardware qualification remain

## Goal and scope

Provide the separate, phone-friendly USB multitrack recorder page. Owned files are `web/recorder/**`, `tests/web/recorder/**` and the two T3 handoffs. No existing Live page, backend, deployment, packaging, ledger or Pi changes.

Contract: [T1 return at b802219](https://github.com/pepperhorn/visualz/blob/b802219b566c27002b49c05b7bc75876eb735757/docs/handoffs/2026-12-02-0003-t1-recorder-service--codex-to-lead.md#httpfrontend-contract-for-t3). That branch was read with git show, without merging it.

## Acceptance and result

- Sticky Record, Pause/Resume and confirmed Stop; recorded time displays backend elapsed seconds without local extrapolation. The test scrolls to USB 32 and checks the Stop button remains in the viewport.
- One checkbox and accessible meter per actual channel_count, numbered from 1; all initially selected, All/None, sparse selection retained. The test records USB 1, 3 and 32 at 16-bit. Meter packets preserve focused DOM nodes and draft settings.
- 16/24-bit and optional gig name; take channel selection and depth follow shared state and lock during recording, pause and stop. Take, dropouts, format and errors are visible as text.
- Controls lock during requests, disconnected state and transitions. A four-second status watchdog closes stalled sockets. Reconnect fetches status and waits for the new socket snapshot before enabling controls.
- Two mobile Chromium clients test Record/Pause/Resume/Stop, conflict after another client starts, disconnect/reconnect into Pause, stopping state, backend USB error, HTTP rejection and delayed HTTP success after a newer WS Pause. No external assets or browser errors.

## Verification

```bash
node --check web/recorder/recorder.js
.venv/bin/ruff check .
PYTHONPATH=/tmp/visualz-t6-playwright xvfb-run -a .venv/bin/python -m pytest
```

```text
All checks passed!
282 passed, 1 warning
```

All nine recorder Chromium tests executed, with mobile/touch emulation at 390 × 844. The warning is the existing pygame/pkg_resources deprecation. orch-deslop reviewed the staged code and prose, replaced the fake's deprecated bare route handler and formatted its tests; whole-suite verification was repeated.

## Decisions made

- Local idle selections are drafts, retained through meter updates; active take settings come from shared snapshots. Error permits a new draft/Record retry, matching T1's error-to-record transition.
- Every command uses same-origin HTTP; the read-only socket supplies shared state. HTTP and WS snapshots are compared by their server sequence within the current connection generation. Lower or equal sequences and responses from old generations are ignored; reconnect resets the sequence baseline.
- The timer uses recorded elapsed directly, so pause excludes time by construction and disconnect never invents progress. Clip is the latest block indicator, matching T1, without a latch.
- Request errors remain visible until the next command. Backend errors use their own sticky alert and persist exactly as provided by the recorder. Alert and status text changes only when its value changes; elapsed/dropout telemetry has no live announcement role.

## Known gotchas and packaging follow-up

GBrain read: “Visualz web controls merged”, “Visualz stage engine merged”, “Visualz Pi installer merged”. No open API questions.

The lead must verify the combined T1/T3 service serves `/` from `web/recorder/index.html` and the CSS/JS under `/recorder/`. The recorder web directory must exist before service startup. The installer must copy the complete recorder directory to the location T1 resolves; wheel data currently only lists the existing `web/index.html`, so packaging also needs these three new files and a matching installed lookup path. Those files were outside T3 ownership and were not edited.

Physical X32/XR18 capture, USB removal, shared capture and audio integrity remain backend/hardware integration checks. Live-page navigation, markers, saved arm sets, drive controls, playback and mixer controls remain outside the first-test UI scope.

## For GBrain (lead to promote)

The recorder UI uses a separate origin and transport contract from the visualizer controls. Its elapsed timer must use shared pause-excluded recorded time; delayed HTTP responses must not replace newer WebSocket snapshots.

## Review fix round

Read the review at `aa42e17` and the lead addendum at [fa88b5e](https://github.com/pepperhorn/visualz/blob/fa88b5ea243983044fe1e808042297fd2e5bb2d5/docs/handoffs/2026-12-02-0003-t1-t3-transport-and-recovery--lead-to-codex.md). All three UI findings are addressed:

1. Stop now opens a native HTML dialog without blocking status processing. It captures the opaque take_id and connection generation, cancels on ID replacement, invalid state, disconnect or stale feed, and rechecks freshness before sending. Pause, Resume and Stop send the opaque take_id as expected_take; the fake checks it before transitioning and returns a visible HTTP 409 on mismatch. Tests cover replacement during confirmation, stale-feed cancellation, a replacement after confirmation but before the request reaches the server, and normal confirmed Stop.
2. Snapshot sequence replaces arrival-count ordering. Tests cover an idle tick after Record begins, a successful HTTP Record while new WS frames are deferred, an old idle frame arriving after HTTP success, delayed HTTP after WS Pause, and reconnect to a lower sequence baseline.
3. Both error alerts are in the sticky transport. A phone scrolled to USB 32 sees the USB-removal reason. A MutationObserver verifies repeated snapshots and changing telemetry do not reinsert unchanged status or alert text. The timer and dropout counters are outside live regions.

The phone test module is now `tests/web/recorder/test_recorder_phone.py`, avoiding default pytest import-name collisions with T1. Only the original T3-owned files changed. The UI now requires the sequence/expected_take backend additions from the shared addendum; combined real-service verification belongs to the lead. No T1, installer, main UI or Pi edits occurred. orch-deslop reviewed the final diff and prose and removed redundant alert visibility writes. Full Ruff/Xvfb/Chromium verification was repeated.

## Stable ID contract update

Read the lead's [stable-ID addendum at e91f9f1](https://github.com/pepperhorn/visualz/blob/e91f9f19493bba9564b02d165b95ee44e0846dc6/docs/handoffs/2026-12-02-0003-t1-t3-stable-take-id--lead-to-codex.md). The UI now uses only snapshot take_id for expected_take and Stop confirmation identity. The friendly take basename remains display text. IDs are opaque nonblank strings, compared exactly without changing their value. Missing, null, blank or nonstring IDs disable Pause/Resume/Stop and cannot pass the handlers' command guard. Record can still create a new take without a previous ID.

The fake gives every published take a fresh UUID while deliberately reusing the display basename. Two-client tests verify an open Stop confirmation cancels when only the ID changes, and a delayed stale Stop gets HTTP 409 without stopping the replacement with the identical basename. Normal Pause/Resume/Stop payloads assert the ID. Tests also remove the ID field and inject null, empty/whitespace strings, numbers, booleans, arrays and objects in recording/paused/error snapshots; disabled controls and direct handler calls emit no guarded request. Existing sequence, focus, reconnect and sticky-error tests remain.

Only T3-owned JS, tests and handoffs changed. The UI requires the matching T1 take_id backend update before combined testing. No backend, deployment, main UI or Pi changes. orch-deslop reviewed the focused diff and prose, then original full verification was repeated.
