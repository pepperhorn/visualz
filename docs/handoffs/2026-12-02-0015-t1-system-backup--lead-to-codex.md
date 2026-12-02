# Handoff: 0015-t1 — System backup archive (lead → Codex)

- **Date:** 2026-12-02
- **Type:** dispatch
- **Ledger:** 0015 · **Spec:** [0015-system-backup](../specs/0015-system-backup.md) · **Plan:** [0015-system-backup](../plans/0015-system-backup.md) (T1)
- **Branch:** `orch/0015-t1-system-backup` · **Worktree:** created by T3
- **PR:** pending
- **Base commit:** `98e80bf`
- **Port:** 5351
- **Status:** open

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
## Receiver ack

Codex: implement AC1–AC4 from local main bdacbeb in the assigned branch/worktree. Own only backup.py, server/__init__.py, test_backup.py and task handoffs. Capture one Store.get snapshot, archive registered media and current camera photos safely, serve a bounded internal download, and record the T2 contract. No UI, Pi, restore, or dependency changes. No open questions. GBrain read: Visualz web controls merged; Visualz stage engine merged; Visualz overlay integration merged.
