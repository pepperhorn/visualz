# Handoff: 0015-t1 — System backup archive (Codex → lead)

- **Date:** 2026-12-02
- **Type:** return
- **Ledger:** 0015 · **Spec:** [0015-system-backup](../specs/0015-system-backup.md) · **Plan:** [0015-system-backup](../plans/0015-system-backup.md) (T1)
- **Branch:** `orch/0015-t1-system-backup`
- **Worktree:** `/home/t3box/.t3/worktrees/visualz/t3-a3a85ab8-02b328ba47b02b47`
- **PR:** https://github.com/pepperhorn/visualz/pull/15
- **Base commit:** `bdacbeb` (local main at task start)
- **Port:** 5351; no server left running
- **Status:** closed

## Goal

AC1–AC4: download a complete show backup from committed state, including unflushed edits, without blocking control or renderer I/O.

## Context you need

[Dispatch and receiver acknowledgement](2026-12-02-0015-t1-system-backup--lead-to-codex.md). T2 owns the System button; the lead owns restore documentation. Review and merge remain with the lead.

## Scope

- **In:** archive builder, internal download, backend tests and task handoffs.
- **Out:** web UI, restore/upload code, dependencies, deployment and Pi access.
- **Files owned:** `visualz/server/backup.py`, `visualz/server/__init__.py`, `tests/server/test_backup.py`, task handoffs.
- **Do not touch:** ledger, other docs, `web/index.html`, other task files or main.

## Acceptance criteria

- [x] AC1: exactly one Store.get snapshot, including an edit absent from state.json on disk.
- [x] AC2: registered unused media, originals, converted files, fonts, validated animation frames and current picture-set saved JPEGs. Extracted data loads into a fresh Store with identical config and media paths.
- [x] AC3: allowlisted paths; dir-fd traversal refuses symlinks at every media path component, escapes, FIFOs and other nonregular files. Missing originals or frames and invalid manifests fail before ZIP response headers. Unrelated assets, removed-set photos, recordings and scratch files stay out.
- [x] AC4: worker-thread I/O, ZIP_STORED with ZIP64, 256 KiB media copies and response reads, one download per app until streaming and cleanup finish. Temporary files close on success, build failure, storage failure, handler cancellation, stream cancellation and disconnect during build.

## Verify with

```bash
.venv/bin/ruff check .
PYTHONPATH=/tmp/visualz-t6-playwright xvfb-run -a .venv/bin/python -m pytest
```

Final verification after orch-deslop:

```text
All checks passed!
294 passed, 1 warning in 48.08s
```

Focused backup suite: 21 passed. Warning: pygame pkg_resources deprecation.

## Decisions made / T2 contract

- `GET /control/backup.zip` is the download. HEAD is disabled (405); there is no preflight/status route. The endpoint accepts no body or parameters.
- Success: HTTP 200, `Content-Type: application/zip`, `Content-Disposition: attachment; filename="visualz-backup-YYYYMMDDTHHMMSSffffffZ.zip"`, exact `Content-Length`, `Cache-Control: no-store`. The complete ZIP is built before headers, then streamed from a temporary file with backpressure. Use a native browser download; do not buffer the ZIP in JavaScript.
- Overlap: HTTP 409 JSON `{"error":"A backup download is already in progress"}`, `Cache-Control: no-store`, no attachment header. The slot stays occupied through cleanup; retry after the first download ends.
- Build failure: HTTP 500 JSON `{"error":"Backup failed: media is missing, unsafe, unreadable, or temporary storage is unavailable"}`, `Cache-Control: no-store`, no attachment header. Do not treat this response as a ZIP. T2 must expose the error from the download navigation/request; the backend does not publish a runtime status event.
- Disconnect/cancellation aborts work and cleans up. A network/read failure after success headers cannot change HTTP status or return JSON; Content-Length lets the browser detect a truncated transfer.
- Archive root contains canonical `state.json`, `backup-manifest.json` (`format: visualz-backup`, `version: 1`, UTC ISO `captured_at`, `schema_version`), `RESTORE.txt`, selected `assets/` and `camera/` files. Separate on-disk JSON projections are deliberately omitted: state.json contains the same committed collections without stale disk edits overriding them on restore.
- Include saved `camera/<current-picture-set-id>/*.jpg` even if camera saving is now disabled, since those files remain part of that current set. Missing camera directories are normal; unsafe camera directories or listed unreadable photos fail the backup.
- Manifest JSON reads are capped at 1 MiB; the schema allows at most 300 frames. Cached validated bytes and their referenced frames are archived together. Changing media size/mtime during copying fails the build.
- orch-deslop: consolidated repeated thread-wait code into file_io and formatted the new modules. No unrelated cleanup.

## Known gotchas

GBrain pages read: “Visualz web controls merged”, “Visualz stage engine merged”, “Visualz overlay integration merged”. Repo spec and Store/media code governed implementation. No GBrain writes.

## Open questions

None.

## Return

- **Outcome:** done
- **Implementation commit:** `eb9337b`; receiver acknowledgement: `6094ab3`. The following docs-only commit records the PR URL.
- **What changed:** complete archive builder and internal download route; 21 backend tests.
- **Verification output:** see above.
- **Out-of-scope issues found:** none.
- **Follow-ups:** T2 System download and visible error handling; lead restore guide; independent PR review. No merge or watch by this implementer.
- **For GBrain (lead to promote):** the download contract and canonical state-only restore avoid stale JSON projections; no hardware qualification performed.
