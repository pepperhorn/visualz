# Handoff: 0015-t2 — System backup control (Codex → lead)

- **Date:** 2026-12-02
- **Type:** return
- **Ledger:** 0015 · **Spec:** [0015](../specs/0015-system-backup.md) · **Plan:** [T2](../plans/0015-system-backup.md)
- **Branch:** `orch/0015-t2-system-backup-control`
- **Worktree:** `/home/t3box/.t3/worktrees/visualz/t3-74bf341d-93fd6ad6647f6bea`
- **Base:** main including `14a46f0`
- **PR:** https://github.com/pepperhorn/visualz/pull/21 (draft)
- **Port:** 5352 reserved; no server left running
- **Status:** open

## Goal and scope

Complete AC5 with a native System backup download that leaves live controls usable and makes failures visible. [Dispatch and receiver ack](2026-12-02-0015-t2-system-backup-control--lead-to-codex.md), [HTTP contract](2026-12-02-0015-t1-system-backup--codex-to-lead.md#t2-http-and-error-contract), [restore guide](../guides/backup.md).

Owned files: `web/index.html`, `tests/web/test_system_backup.py`, item handoffs. No backend changes, restore controls, Pi access, deployment, merge, watch or child work.

## Acceptance and implementation

- System has **Download backup ZIP**, concise included-content copy, and a pointer to the included `RESTORE.txt` for restoration while Visualz is stopped on a compatible install.
- Each click navigates one persistent hidden same-origin iframe to the download endpoint. ZIP bytes stay in the browser's native downloader; the server-provided timestamped filename is preserved. No preflight, fetch, Blob, completion claim or permanent busy state.
- Frame load inspects only the error document. JSON error text uses `textContent`, with a generic fallback for unreadable/invalid navigation responses. Messages persist across section changes; an error arriving off-System also uses the existing notice. The iframe stays outside reconciled controls so broadcasts and section changes cannot remove the download target.
- Retry remains available. The request message directs the user to browser download progress/errors and to wait if another backup is running. Network failures after attachment headers remain the browser's responsibility, as specified by T1.

## Verification

```bash
.venv/bin/ruff check .
PYTHONPATH=/tmp/visualz-t6-playwright xvfb-run -a .venv/bin/pytest
```

Focused Chromium suite: **5 passed**. Tests run at 390 × 844 with actual download events against the real backend, filename matching, CRC-valid ZIPs, canonical state and included restore instructions. Tests verify one native document GET per click, no backup fetch, stable main URL, preserved focus, repeated success, and usable blackout, overlay selection, band settings and overlay editor controls.

The 409/500/507 tests intercept the iframe navigation with contract-shaped JSON responses and hostile markup to verify safe visible errors, retained messages, no download event, and retry to a real backend ZIP. A held real archive build verifies controls work while the request is pending. Existing server tests cover backend failure generation.

Initial full verification: **425 passed, 1 warning in 107.93s**. After orch-deslop:

```text
All checks passed!
425 passed, 1 warning in 101.99s (0:01:41)
```

The warning is the existing pygame `pkg_resources` deprecation. `git diff --check` passes. Orch-deslop removed a redundant test comment and formatted the new HTML/JS to match the file; behavior is unchanged. Code diff, handoff, commit messages and PR prose were reviewed.

## Decisions and limitations

The persistent iframe implements the previously verified T1 Chromium approach. Native downloads have no reliable page completion event, so the button stays enabled and the UI reports only a request. No new dependencies.

Chromium was tested; Safari/mobile Safari was not run and remains unqualified. Shared T3 preview reported unavailable; tests used local Playwright Chromium. No Pi or hardware claim.

GBrain page read: “Visualz full show backup backend merged” (`projects/visualz-backup-backend-pr-15`). No GBrain writes. The repository contract remains authoritative.

## Return

- **Outcome:** done; full verification passed, ready for independent review.
- **Open questions:** none.
- **Out-of-scope issues found:** none.
- **Follow-ups:** independent review and lead merge decision; hardware/deployment remains with the lead.
- **For GBrain:** preserve the download target outside rerendered controls; native attachment success does not fire a dependable page load/completion event.

## Review round 1 fix

Retry clears a shared notice only while the current notice belongs to the backup request. A newer warning from another control remains visible. Handset Chromium coverage reproduces navigating away, receiving a delayed 500, and then retrying via a real ZIP download, with and without a newer conversion error.
