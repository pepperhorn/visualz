# Handoff: 0013 — Keep overlay selection authoritative on reconnect and refresh (lead → Codex)

- **Type:** dispatch addendum · **Date:** 2026-12-02 · **Ledger:** 0013
- **Branch:** `orch/0013-live-overlay-toggle` · [PR #19](https://github.com/pepperhorn/visualz/pull/19)
- **Reviewed head:** `602ea2ea6a768997499645a3ebb9b79a865455e6`

## Goal

Fix both [round-two findings](https://github.com/pepperhorn/visualz/pull/19#pullrequestreview-6146341531) without changing the conditional clear contract or the renderer. The [initial dispatch](2026-12-02-0013-live-overlay-toggle--lead-to-codex.md) and [round-one addendum](2026-12-02-0013-live-overlay-toggle-review1--lead-to-codex.md) still apply.

## Acceptance

1. Use one authoritative source for the tiles' active selection. Once a current GET reconciles it, a delayed, unversioned WebSocket payload cannot overwrite it. Treat such payloads as refresh signals for that field, or reuse the existing protected-state reconciliation where practical. Keep other fields on their existing synchronization paths. Do not apply an entire ad hoc GET response via the general WebSocket receiver.
2. A committed POST followed by failed GET keeps the tiles visibly non-actionable while selection is unknown. Surface the failure and retry with bounded backoff without requiring another WS update. Restore normal pointer and keyboard actions after a fresh successful read. Disconnect, reconnect, and page visibility should neither install a stale response nor leave the control permanently blocked. Footer controls remain usable as before.
3. Add Chromium regressions for both reported orders. In one, replay the old Lower third frame after Title card's successful GET (preserve WS stream order): it cannot flip the tiles or cause another take-live POST to Title card. In the other, commit Title card and hold its WS frame, return 503 on the first reconciliation GET, then press Space: it must not send another /live. After recovery, the next deliberate press must send conditional Clear. Keep prior r1, normal remote switching, and fade coverage.

Keep changes in `web/index.html`, `tests/web/test_live_overlay_toggle.py`, and your return handoff. No new API/schema or edits to the backup route. Rerun Ruff, full Xvfb/Chromium/GL tests and orch-deslop. Update the same PR with exact head and tests. No Pi deployment, merge, watch or child work.
