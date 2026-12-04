# Handoff: 0037 — On Air panel on very short viewports, plus a flaky test (lead → codex)

- **Date:** 2026-12-04
- **Type:** quick
- **Ledger:** 0037 (follow-up to 0034-t2, PR #53, merged as a0ba01d)
- **Branch:** orch/0037-onair-short-viewport · **Worktree:** created by T3
- **Base commit:** current main
- **Port (if running a server):** 5570
- **Status:** open

## Goal
Fix the two findings from review r2 on PR #53 (https://github.com/pepperhorn/visualz/pull/53#pullrequestreview-6182890159), which was merged before the review finished:
1. **P2, `web/index.html:4738`.** At 568×320 with More open, the On Air panel renders a 0×0 preview, keeps polling, and pushes the bottom of a nav button behind the fixed footer.
   - The panel must never collapse to 0×0 while polling.
   - When there's no usable room, show a compact "no room" state (or collapse to the header toggle) and stop polling until there is room again.
   - The nav and footer must always stay fully reachable.
   - Use measured heights and CSS only. **No programmatic scrolling** (0033 rule).
2. **P3, `tests/web/test_stage_thumbnail.py:155`.** The corrupt-JPEG test can fail when a valid response arrives during the route swap. Make the test deterministic: serve the corrupt response under a fixed sequence, and wait on a specific request rather than on timing.

## Files you own
`web/index.html` (On Air panel CSS and JS only), `tests/web/test_stage_thumbnail.py`, and your own 0037 handoff files.

## Acceptance criteria
- [ ] At 568×320, 667×375 and 375×667, with More open and closed and the panel open, the nav is fully reachable above the footer.
- [ ] There is no 0×0 preview while polling. With no room, polling pauses and resumes when room returns.
- [ ] The corrupt-JPEG test passes 50 runs in a row (`pytest --count` isn't installed, so use a loop).
- [ ] No programmatic scrolling. The Scenes sticky-preview tests still pass.
- [ ] `ruff check . && pytest` pass, with the Playwright tests actually running (playwright 1.65.3 matches the cached Chromium; use DISPLAY=:99 if needed).

## Verify with
```bash
.venv/bin/ruff check . && .venv/bin/pytest
for i in $(seq 50); do .venv/bin/pytest -q -x tests/web/test_stage_thumbnail.py -k corrupt || break; done
```

---
## Receiver ack

I will pause the On Air preview when measured viewport room is too small, preserve navigation above the footer without programmatic scrolling, and resume polling when room returns. I will replace the corrupt-JPEG route swap with a fixed response sequence and request-specific synchronization, verify all requested viewport states and 50 corrupt-test runs, then open a draft PR. Scope is limited to the owned files; no open questions.

---
## Return (implementer → lead; write as …--codex-to-lead.md)
