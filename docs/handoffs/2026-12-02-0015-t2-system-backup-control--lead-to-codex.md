# Handoff: 0015-t2 — System backup download (lead → Codex)

- **Type:** dispatch · **Date:** 2026-12-02 · **Ledger:** 0015
- **Branch:** `orch/0015-t2-system-backup-control` · Base: merged main including `8d2cd2e`
- **Worktree:** isolated T3 worktree · **Dev port:** 5352
- **Spec/plan:** [Spec](../specs/0015-system-backup.md), [plan](../plans/0015-system-backup.md)
- **Status:** acked

## Goal

Finish AC5. Add a clearly labelled **Download backup ZIP** control in System. T1 is merged at `723fb50`; the overlay toggle merged at `8d2cd2e`. No overlapping font or phone redesign work is dispatched.

## Scope and acceptance

Own `web/index.html`, `tests/web/test_system_backup.py`, and these handoffs. No server/protocol edits, Pi access, or restore controls. Read the [exact T1 HTTP contract](2026-12-02-0015-t1-system-backup--codex-to-lead.md#t2-http-and-error-contract) and [restore guide](../guides/backup.md). GBrain context: `projects/visualz-backup-backend-pr-15`.

- On a handset, an intentional click initiates one native same-origin download. Do not fetch the ZIP into a JS Blob or memory. Preserve browser-provided timestamped filename and leave the live page, focus and settings usable. A named iframe is a previously verified option in Chromium; inspect only error text and render it safely.
- Show user-readable 409, 500 and 507 errors without navigating the main controls; retry should work. Do not show success or completed progress without a browser signal, or gate future attempts on an impossible native-download success event. Do not add a separate preflight request.
- Add concise copy about what is included and how to restore via the included instructions. Do not imply recordings, logs or arbitrary OS files are included.
- Test handset-width Chromium with actual download events, filename, ZIP integrity, failed navigation with error rendering then retry, and no regression to overlay or editor controls. Explicitly state browser limitations if Safari is not run.

## Verify

Ruff, full Xvfb/Chromium suite, diff check and orch-deslop. Open a draft PR on the specified branch and report exact head and evidence. No merge, watch, Pi or child work. No open scope questions.

## Receiver ack

I will implement AC5 in System using one same-origin native download per click, preserving the timestamped filename and keeping controls usable. I will expose error text safely for 409/500/507 and allow retry without waiting for a native completion event. I own only `web/index.html`, `tests/web/test_system_backup.py` and item handoffs. No backend, Pi, restore control, merge, watch or child work. Base includes `14a46f0`; no open questions.

GBrain context read: “Visualz full show backup backend merged” (`projects/visualz-backup-backend-pr-15`). The linked HTTP contract and restore guide govern this task.
