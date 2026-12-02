# Handoff: 0015-t1 — System backup archive (lead → Codex)

- **Date:** 2026-12-02
- **Type:** dispatch
- **Ledger:** 0015 · **Spec:** [0015-system-backup](../specs/0015-system-backup.md) · **Plan:** [0015-system-backup](../plans/0015-system-backup.md) (T1)
- **Branch:** `orch/0015-t1-system-backup` · **Worktree:** created by T3
- **PR:** pending
- **Base commit:** `98e80bf`
- **Port:** 5351
- **Status:** closed

## Goal

Build and test the complete archive download. T2 adds the System button.

## Context you need

Leave the single-overlay ZIP export and import untouched. `Store.get()` captures current committed state without waiting for disk flush. Original and converted asset paths are separate fields. Follow animation manifests for frames. Camera JPEGs are saved beneath `camera/<picture-set-id>/`.

## Scope

- **In:** archive building and internal `GET /control/backup.zip` handler. Document success and failure for T2.
- **Out:** UI, arbitrary data-directory dumps, upload/restore code, new dependencies, Pi access or deployment.
- **Files you own:** `visualz/server/backup.py`, `visualz/server/__init__.py`, `tests/server/test_backup.py` and this task's handoffs.
- **Do not touch:** `web/index.html`, other task files or main.

## Acceptance criteria

- [ ] AC1–AC4 in the spec, including a fresh Store round trip from the extracted ZIP.
- [ ] Missing required files and unsafe paths do not produce a valid-looking partial backup. Test unrelated-file exclusions, escape/symlink attempts and cancellation cleanup.

## Verify with

```bash
.venv/bin/ruff check .
PYTHONPATH=/tmp/visualz-t6-playwright xvfb-run -a .venv/bin/python -m pytest
```

## Known gotchas / decisions already made

GBrain read: “Visualz web controls merged”, “Visualz stage engine merged” and “Visualz overlay integration merged”. Use the spec and current Store/asset code as the source of truth. Do not block the live renderer or recompress media.

## Open questions

None.

---
## Review round 1 (lead addendum)

[Review on PR #15](https://github.com/pepperhorn/visualz/pull/15#pullrequestreview-6145896960) identified four blockers. This addendum expands ownership only to the camera writer and one camera test file listed in the plan. Keep the same PR.

1. Derive file references from declared schema fields: registered paths and originals, source assets, overlay logo and font assets, and picture-set items. Keep free text such as `assets/live intro` as configuration text.
2. Use an explicit spool location on Visualz data storage, not the system temp default. Enforce a free-space reserve across all writes, including ZIP metadata, and report low temporary space before returning attachment headers. Test a near-full or changing-space condition without filling a real volume.
3. Publish saved JPEGs by rename from a sibling non-JPEG temporary path once fully written. Clean up on failure. Test that the published path does not exist during a write and the backup never includes a partial JPEG.
4. Preserve chronological order when restoring saved photos. Store mtime with enough precision for captures close together, document a timestamp-preserving extraction method, and verify restore with filenames deliberately out of chronological order.

The T2 success contract still uses a native ZIP download. Document any changed error status/body so the System UI can present it. No live Pi access or deployment.

---
## Receiver ack

Codex: implement AC1–AC4 from local main bdacbeb in the assigned branch/worktree. Own only backup.py, server/__init__.py, test_backup.py and task handoffs. Capture one Store.get snapshot, archive registered media and current camera photos safely, serve a bounded internal download, and record the T2 contract. No UI, Pi, restore, or dependency changes. No open questions. GBrain read: Visualz web controls merged; Visualz stage engine merged; Visualz overlay integration merged.

Fix-round ack: address all four review blockers within the expanded camera writer/test ownership. Preserve the original acknowledgement. No new child, UI, Pi, merge of the PR or watch.
