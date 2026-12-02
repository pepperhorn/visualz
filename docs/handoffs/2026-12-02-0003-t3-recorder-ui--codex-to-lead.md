# Handoff: 0003-t3 — Recorder phone page (Codex → lead)

- **Date:** 2026-12-02
- **Type:** return
- **Ledger:** 0003 · **Spec:** [USB recording](../specs/0003-usb-recording.md) · **Plan:** [T3](../plans/0003-usb-recording.md)
- **Dispatch:** [acknowledgement](2026-12-02-0003-t3-recorder-ui--lead-to-codex.md)
- **Branch:** `orch/0003-t3-recorder-ui`
- **Worktree:** `/home/t3box/.t3/worktrees/visualz/t3-52b819d9-b547fc814f702da2`
- **Base commit:** `a5efe6c`
- **Implementation commit:** `cd697d1706f399c3350cb1d5e5f3c8ff3e13676d`; subsequent commit records the PR URL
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
276 passed, 1 warning
```

All three new Chromium tests executed, with mobile/touch emulation at 390 × 844. The warning is the existing pygame/pkg_resources deprecation. orch-deslop reviewed the staged code and prose, replaced the fake's deprecated bare route handler and formatted its tests; whole-suite verification was repeated.

## Decisions made

- Local idle selections are drafts, retained through meter updates; active take settings come from shared snapshots. Error permits a new draft/Record retry, matching T1's error-to-record transition.
- Every command uses same-origin HTTP; the read-only socket supplies shared state. An HTTP snapshot is applied only if no newer WS snapshot or connection generation has arrived since the request began, preventing delayed replies from rewinding the UI.
- The timer uses recorded elapsed directly, so pause excludes time by construction and disconnect never invents progress. Clip is the latest block indicator, matching T1, without a latch.
- Request errors remain visible until the next command. Backend errors use their own alert and persist exactly as provided by the recorder.

## Known gotchas and packaging follow-up

GBrain read: “Visualz web controls merged”, “Visualz stage engine merged”, “Visualz Pi installer merged”. No open API questions.

The lead must verify the combined T1/T3 service serves `/` from `web/recorder/index.html` and the CSS/JS under `/recorder/`. The recorder web directory must exist before service startup. The installer must copy the complete recorder directory to the location T1 resolves; wheel data currently only lists the existing `web/index.html`, so packaging also needs these three new files and a matching installed lookup path. Those files were outside T3 ownership and were not edited.

Physical X32/XR18 capture, USB removal, shared capture and audio integrity remain backend/hardware integration checks. Live-page navigation, markers, saved arm sets, drive controls, playback and mixer controls remain outside the first-test UI scope.

## For GBrain (lead to promote)

The recorder UI uses a separate origin and transport contract from the visualizer controls. Its elapsed timer must use shared pause-excluded recorded time; delayed HTTP responses must not replace newer WebSocket snapshots.
