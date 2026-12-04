# Handoff: 0038 — Camera API follow-ups from #50 review r6 (lead → codex)

- **Date:** 2026-12-04
- **Type:** quick
- **Ledger:** 0038 (follow-up to 0027-t3, PR #50, merged as f6e69e0 by human decision before r6 findings were fixed)
- **Branch:** orch/0038-camera-r6-followups · **Worktree:** created by T3
- **Base commit:** current main (includes #50)
- **Port (if running a server):** 5780
- **Status:** open

## Goal
Fix the two findings from review r6 on PR #50: https://github.com/pepperhorn/visualz/pull/50#pullrequestreview-6183411642. Read the full review with `gh api repos/pepperhorn/visualz/pulls/50/reviews`; it includes the reproductions.

1. **[P2] A hold can still move the camera after its WebSocket closes** (`visualz/camera/service.py:301–319, 367–373`). The motion thread checks the connection token, releases the connection lock, and only then submits the speed to the PTZ worker. A disconnect in that gap lets a stale non-zero speed write through (pan `0 → 70 → 0`).
   - Carry cancellation through to PTZ dispatch, so that an uncommitted hold from a disconnected connection can never write a speed.
   - Keep zero writes off the event loop, and keep the r6 guarantee that status and new WebSockets stay responsive during a slow ioctl.
   - Regression test: disconnect between validation and submission, using a real aiohttp WebSocket and fake V4L2.
2. **[P3] Overflow markers bypass the event cap and replay stale open states** (`visualz/camera/service.py:229–245, 479–491`). Each overflowed snapshot adds a gap, plus an `open` marker if that snapshot is recording, and neither counts against a limit. The reviewer's flood reached 34,098 inbox entries and started 10,000 captures for takes that had already completed.
   - Keep the loss count in one bounded overflow summary.
   - Reconcile from the latest open state only for the overflowed interval.
   - Preserve the order of retained events and EOF.
   - Regression test: the reviewer's flood (cap filled, 10,000 alternating snapshots, EOF). It must show a bounded inbox, the correct `video.lost_events`, and no captures for completed takes.

## Context
- The T3 return handoff on main: `docs/handoffs/2026-12-03-0027-t3-camera-api--codex-to-lead.md`, sections "Fix round 4" and "Fix round 6". Keep its design: one ordered inbox, per-take and manual state machines, no I/O under locks, and manual Stop is manual-only.
- The randomised test in `tests/camera/` must keep passing. Extend its reference model if the overflow summary changes the expected outcomes.

## Files you own
`visualz/camera/service.py`, `visualz/server/__init__.py` (the PTZ WebSocket path only), `visualz/camera/ptz.py` (added 2026-12-04 at the implementer's request: only a small additive, cancellable hold guard checked at dispatch under the controller's condition; keep the existing 20 Hz limit and don't hold the condition across new I/O), tests under `tests/camera/` and `tests/server/` for these cases, and your own 0038 handoff files.

## Acceptance criteria
- [ ] Both reproductions from the r6 review fail on f6e69e0 and pass after the fix.
- [ ] No regressions to the r5 fixes: slow-stop responsiveness, the final snapshot under a full manual queue, camera exit before EOF, and manual `starting`.
- [ ] `ruff check . && pytest` pass.

## Verify with
```bash
python3.11 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/ruff check . && .venv/bin/pytest
```
Keep scratch files in the worktree, not /tmp (small quota).

---
## Receiver ack

I will reproduce both r6 findings, carry hold cancellation to PTZ dispatch, and bound overflow accounting with latest-state reconciliation. Keep retained events and EOF ordered and all r5 regressions passing. Lead approved additive cancellable hold dispatch in `visualz/camera/ptz.py`, including pending-speed coverage. GBrain consulted: `projects/visualz-camera-api-0027-t3`. No open questions.

---
## Return (implementer → lead; write as …--codex-to-lead.md)
