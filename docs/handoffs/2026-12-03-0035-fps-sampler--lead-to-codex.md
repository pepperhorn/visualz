# Handoff: 0035 — Stage fps sampler off-by-one (S24) (lead → codex)

- **Date:** 2026-12-03
- **Type:** quick
- **Ledger:** 0035 (suggestion S24) · **Spec:** docs/specs/0025-x86-show-host.md (AC3)
- **Branch:** orch/0035-fps-sampler · **Worktree:** created by T3
- **Base commit:** bd72054
- **Status:** open

## Goal
The stage fps reported in `/api/stage/status` must count only completed swaps over the exact interval measured. In `visualz/__main__.py` (the main loop after `server.start()`), `now` is taken before draw and swap, but `count` includes the swap that follows. The first sample at a 60 Hz cap therefore reads 60.98 fps (reproduced in the review of PR #39). Fix it by taking the timestamp after `context.swap()` and computing the rate from the swaps between two post-swap timestamps.

## Files you own
- `visualz/__main__.py`: the sampler lines only
- a new test, `tests/test_fps_sampler.py`. If the loop is hard to test, extract a tiny pure helper (for example `FpsSampler`) into `visualz/__main__.py` or a new `visualz/fps.py`, and test that.
- your 0035 handoff files

## Acceptance criteria
- [ ] With a deterministic clock and swaps every 1/60 s, every published sample is 60.0 ± 0.1, including the first.
- [ ] No behaviour change apart from the fps value.
- [ ] `.venv/bin/ruff check . && .venv/bin/pytest` pass.

## Verify with
```bash
.venv/bin/ruff check . && .venv/bin/pytest
```

## Receiver ack
I will measure completed swaps between post-swap timestamps, using the first swap
as the baseline. I will add deterministic coverage for the first and subsequent
60 Hz samples, preserve rendering and status behavior, and run the required verify
and orch-deslop checks. Scope is the sampler, a small pure helper if needed, the
new regression test, and the 0035 handoffs. No open questions.
