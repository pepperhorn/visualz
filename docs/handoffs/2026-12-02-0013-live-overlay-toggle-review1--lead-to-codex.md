# Handoff: 0013 — Bind Off to the overlay that was live (lead → Codex)

- **Type:** dispatch addendum · **Date:** 2026-12-02 · **Ledger:** 0013
- **Branch:** `orch/0013-live-overlay-toggle` · [PR #19](https://github.com/pepperhorn/visualz/pull/19)
- **Reviewed head:** `683cc750c58bfbae3e52ee8cfc953c9ac759310e`

[Review](https://github.com/pepperhorn/visualz/pull/19#pullrequestreview-6146163502) confirmed the ordinary flow and found two real races. Amend the original [brief](2026-12-02-0013-live-overlay-toggle--lead-to-codex.md) only as follows:

1. Allow an optional JSON `{"expected_overlay":"<id>"}` on the existing `POST /api/overlays/clear` route. Compare inside the Store transaction, not before it. If identity differs at commit, leave stage state unchanged and return the current snapshot. Validate a supplied ID and keep the footer's no-body clear unconditional. No new endpoint or persisted field. Delaying operator A's Title card Off request until operator B takes Lower third live must leave Lower third On.
2. Serialize or visibly gate pending tile commands so rapid taps are not silently classified from stale stage state and cannot arrive out of order from the same browser. Keep keyboard focus and establish the next action from authoritative acknowledged/shared state. If you intentionally ignore clicks during a pending command, show that state until the command and current stage selection are reconciled. Test delayed delivery, rapid same-tile clicks and switching. Preserve other footer controls and the outgoing overlay's Leave fade.

**Scope expansion:** only `slides()` in `visualz/server/__init__.py` and focused server tests in a new `tests/server/test_overlay_toggle.py`, in addition to original owned files. The backup change under review touches a separate route in that module, not `slides()`; do not edit the backup route. Keep the same PR. Re-run Chromium/GL verification and orch-deslop, update return handoff and report exact head. No live Pi access, merge, or new child work.

## Receiver ack

I will bind tile Off to the overlay identity with a transaction-local comparison, validate optional IDs, preserve unconditional footer clear, and visibly gate tile actions until the request and a current state refresh complete. Native button focus must survive the gate. I will add delayed two-client and rapid-action regressions, run full Chromium/GL verification and orch-deslop, update the return handoff and push the same PR. No open questions.
