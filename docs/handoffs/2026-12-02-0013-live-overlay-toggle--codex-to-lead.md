# Handoff: 0013 — Live overlay toggle and fade clarity (Codex → lead)

- **Date:** 2026-12-02
- **Type:** return
- **Ledger:** 0013
- **Branch:** `orch/0013-live-overlay-toggle`
- **Worktree:** `/home/t3box/.t3/worktrees/visualz/t3-482307a6-8bb5cfc87ecd5895`
- **PR:** https://github.com/pepperhorn/visualz/pull/19
- **Base commit:** `56ab4fc`
- **Port:** 5330 (no server left running)
- **Status:** closed
- **Outcome:** done

## Goal and context

Live overlay thumbnails toggle on/off using the existing endpoints. Existing template animation settings identify Fade in and Fade out and explain their shared duration. Scope and acceptance criteria come from [dispatch](2026-12-02-0013-live-overlay-toggle--lead-to-codex.md); this quick item has no spec or plan.

## Scope

- **Owned and changed:** `web/index.html`, `tests/web/test_live_overlay_toggle.py`, `slides()` in `visualz/server/__init__.py`, `tests/server/test_overlay_toggle.py`, the dispatch acknowledgments and this return handoff.
- **Out:** other UI work, other server routes, schema, stage implementation, font picker, Pi access and deployment. No ledger changes.
- **Scope approval:** [review addendum](2026-12-02-0013-live-overlay-toggle-review1--lead-to-codex.md) permits an optional expected_overlay on the existing clear route and focused server tests.

## Acceptance criteria and changes

- [x] Each thumbnail and its caption form one native button. Clicking an inactive overlay calls its take-live endpoint; clicking the current one calls clear; selecting another switches.
- [x] Visible On/Off text and `aria-pressed` reflect shared state. Two Chromium clients verify clicks, Enter/Space, switches, Previous/Next/Clear, Blackout/Restore, mode changes and Now playing edits.
- [x] Chromium-driven state changes reach the real GL Overlay renderer. Tests check active identity and rendered RGB pixels, including clear and switching. No stage code changed.
- [x] Existing Enter/Leave selects show Fade in/Fade out for their existing `fade` value. Duration help explains seconds, both directions, and the outgoing template's Leave behavior.
- [x] Editor tests save Cut, Slide, MTV and Fade in each direction, save duration, check a second client, and reload to confirm values. Other animation values remain intact.
- [x] Installed fractional sliders remain unchanged; their existing Chromium regressions pass in the full suite.

## Verification

```bash
.venv/bin/ruff check .
PYTHONPATH=/tmp/visualz-t6-playwright xvfb-run -a .venv/bin/python -m pytest
```

```text
All checks passed!
334 passed, 1 warning in 70.03s (0:01:10)
```

The warning is pygame's existing pkg_resources deprecation. All tests ran, including Chromium and GL tests; no skips. Orch-deslop replaced a dynamic test import with a normal import; final code and prose review required no further cleanup. Full verification passed before and after review; the output above is the final run.

## Decisions made

- Keep overlay names as stable accessible button names; show On/Off in the caption and expose state through `aria-pressed`.
- Test the production Overlay renderer against browser-driven Store state under Xvfb, with no stage changes or Pi access.
- Preserve schema values and existing Enter/Leave field names; only option labels and help text change.

## Known gotchas / GBrain

Consulted GBrain pages: **Visualz overlay renderer merged**, **Visualz overlay integration merged**, **Visualz web controls merged**, **Visualz stage engine merged**. No GBrain writes.

Default overlay order is Logo bug, Lower third, Title card. Logo bug starts empty. The display buffer's alpha remains opaque when cleared; stage pixel assertions compare RGB.

## Open questions and follow-ups

None. Lead should review the exact PR head and route it through the normal review/merge process. No PR merge, watch, deployment or new child was started.

## Review round 1 fixes

Both findings in [review 6146163502](https://github.com/pepperhorn/visualz/pull/19#pullrequestreview-6146163502) are addressed:

- Tile Off sends `expected_overlay`. The existing clear route validates it against the overlay ID schema and compares it inside the Store transaction. A mismatch returns the current snapshot without clearing the other operator's overlay. Footer Clear still sends no body and remains unconditional.
- Tiles show Updating… with `aria-busy` and `aria-disabled` while a tile command is pending. Further tile activations are ignored. Native buttons retain focus. The gate stays closed until the command completes and a GET of current state reconciles; a GET overtaken by a shared-state broadcast is discarded and retried.
- Focused server tests cover a stage change immediately before transaction commit, matching and stale IDs, no-body clear and invalid input. Chromium tests hold the first operator's Off request until the second operator takes Lower third live, then confirm it remains visible in the real GL renderer.
- Rapid pointer and Enter/Space activations issue only one pending tile command. Another delayed GET is overtaken by the second operator's selection; that newer selection survives reconciliation. Once the gate opens, keyboard toggles and switching work from the reconciled state.
- The GL regression checks Title card's own 1.25-second Leave on switch to a Cut template and checks decreasing RGB output through its Leave fade after footer Clear.

No new endpoint, persisted field or dependency. Only slides() changed in the server; other routes are untouched. The validator import is local to slides() to honor the approved server edit scope.

Verification note: the first full revision run passed 294 tests in 67.85 seconds. One post-cleanup rerun had 293 passes and an existing renderer regression failed with `OpenGL.error.Error: Attempt to retrieve context when no valid context` at `glVertexAttribPointer`, alongside EGL device permission warnings. The unchanged `test_queued_skip_keeps_clip_if_same_decode_request_recovers` passed alone on immediate rerun (0.47 seconds). No renderer changes were made. The full suite was then rerun; see final verification above.

## Main integration

PR #19 reported a conflict after main advanced during verification. Merged main commit `8ed20932b35ccdc08bcc4bbf3d1657aefc9beed0` into the task branch. The only conflict was add/add in the review addendum: the brief was identical, and this branch also had the receiver acknowledgment. Kept the brief and acknowledgment. Source merged cleanly, including the independent backup route; no lockfiles or manifests changed. Verification was rerun against the integrated branch.

## Review round 2 receiver ack

Read scope and acceptance via `git show 0a8b0827a0d114aed8eef1c0e2384740435eddee:docs/handoffs/2026-12-02-0013-live-overlay-toggle-review2--lead-to-codex.md`. I will use HTTP reads as the sole tile-selection source, treat unversioned frames as invalidations for that field, retain the gate after failed reconciliation, and retry with bounded backoff and lifecycle cancellation. I own only web/index.html, tests/web/test_live_overlay_toggle.py and this return handoff for R2. Server conditional clear and footer behavior stay intact. I will reproduce both arrival orders in Chromium, verify reconnect/visibility and prior regressions, run full verification and orch-deslop, and push this branch without Pi access, merge, watch or child work. No open questions.
