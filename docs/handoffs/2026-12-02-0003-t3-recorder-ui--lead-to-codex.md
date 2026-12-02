# Handoff: 0003-t3 — Recorder phone page (lead → Codex)

- **Date:** 2026-12-02
- **Type:** dispatch
- **Ledger:** 0003 · **Spec:** [USB recording](../specs/0003-usb-recording.md) · **Plan:** [USB recording](../plans/0003-usb-recording.md) (T3)
- **Branch:** `orch/0003-t3-recorder-ui` · **Worktree:** created by T3
- **PR:** pending
- **Base commit:** `f8e41d3` plus this brief
- **Port:** 5233 for development; 5212 on test Pi
- **Status:** open

## Goal

Build the phone-friendly multitrack page for the first videopi test. It runs on the recorder service's own origin, independent of the Visualz controls.

## Context you need

[T1 HTTP/frontend contract at b802219](https://github.com/pepperhorn/visualz/blob/b802219b566c27002b49c05b7bc75876eb735757/docs/handoffs/2026-12-02-0003-t1-recorder-service--codex-to-lead.md#httpfrontend-contract-for-t3). That backend PR is in review, so read the pinned handoff with `git show` and test against a local same-origin fake service. The lead verifies integration when both are merged. The app serves the new `web/recorder/index.html` at `/` on its own port and assets at `/recorder/`. Report any installer or wheel changes needed without editing those files.

## Scope

- **In:** separate recorder UI, styles, and representative Chromium tests at phone width and two clients.
- **Out:** edits to `web/index.html`, drive management, input gain/faders/mute, playback, markers, backend/packaging/deploy changes, or live Pi access. The first test needs no Live-page link.
- **Files you own:** `web/recorder/**`, `tests/web/recorder/**`, and your handoffs.

## Acceptance criteria

- [ ] Sticky Record, Pause/Resume and Stop, clear status and recorded elapsed time. The timer comes from shared state, freezes on Pause, and never counts paused time. Stop asks for confirmation.
- [ ] One row per actual USB slot numbered from 1, with a live labelled meter, clip state and a checkbox. Default all channels, allow easy All/None, preserve gaps. Do not add gain, fader or mute.
- [ ] 16/24-bit choice and optional gig name before Record. The selected bit depth and channels are fixed while a take is active. Display take name, dropout count and backend errors, including unavailable USB; never imply fallback exists.
- [ ] Applicable controls stay safe during connect/disconnect, in-flight transitions and state changes from another client. Render text safely. No external assets. Test a real mobile Chromium interaction through the simulated HTTP/WS contract and make errors visible.

## Verify with

```bash
.venv/bin/ruff check .
PYTHONPATH=/tmp/visualz-t6-playwright xvfb-run -a .venv/bin/python -m pytest
```

## Known gotchas

GBrain read: “Visualz web controls merged”, “Visualz stage engine merged”, “Visualz Pi installer merged”. Match the recorder API, not the visualizer gain/meter feed. Keep traffic low and avoid rebuilding the channel controls on every 100 ms meter packet.

## Open questions

None. Report any API ambiguity before improvising.

---
## Receiver ack

I will build a separate static recorder page against the pinned T1 HTTP/WS contract, with shared-state transport/time, sparse USB selection, meters, depth/name setup and visible failures. I own only web/recorder, tests/web/recorder and my task handoffs. I will test phone Chromium and two-client transitions against a same-origin fake, run full verification and orch-deslop, then open a draft PR. Packaging and physical integration remain with the lead. No open API questions. GBrain read: “Visualz web controls merged”, “Visualz stage engine merged”, “Visualz Pi installer merged”.

### Fix-round acknowledgement

I read the exact-head PR #18 review and the shared transport/recovery addendum at `fa88b5e`. T3 will add sequence ordering per connection generation, expected_take on Pause/Resume/Stop, a take-bound nonblocking Stop dialog, sticky errors with stable announcements, and a unique phone test filename. T1 implements the matching backend in parallel; T3 changes remain within the original owned files and fake service tests. No open contract questions.

### Stable ID acknowledgement

I read the stable-take-ID addendum at `e91f9f1`. I will use only the opaque snapshot take_id for guarded Pause/Resume/Stop and confirmation identity, keep take as display text, refuse guarded actions without a usable ID, and test same-name replacement and the final HTTP 409 race. Original ownership and verification remain unchanged.
