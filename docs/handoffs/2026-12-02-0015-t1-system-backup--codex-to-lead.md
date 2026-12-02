# Handoff: 0015-t1 — System backup archive (Codex → lead)

- **Date:** 2026-12-02
- **Type:** return
- **Ledger:** 0015 · **Spec:** [0015-system-backup](../specs/0015-system-backup.md) · **Plan:** [0015-system-backup](../plans/0015-system-backup.md) (T1)
- **Branch:** `orch/0015-t1-system-backup`
- **Worktree:** `/home/t3box/.t3/worktrees/visualz/t3-a3a85ab8-02b328ba47b02b47`
- **PR:** https://github.com/pepperhorn/visualz/pull/15 (draft)
- **Base:** `bdacbeb` initially; fetched and merged `origin/main` for the lead's review addendum and expanded ownership. Preserved receiver ack `6094ab3` when resolving the dispatch-doc conflict.
- **Port:** 5351; no server left running
- **Status:** closed

## Goal and context

AC1–AC4: download a complete show from one committed Store snapshot, including unflushed edits, without blocking control or renderer I/O. [Dispatch, receiver ack and fix-round addendum](2026-12-02-0015-t1-system-backup--lead-to-codex.md). T2 owns the System button; the lead owns restore documentation, review and merge.

## Scope

- **In:** archive builder, internal download, backend regressions, atomic camera photo publication and photo restore ordering.
- **Out:** web UI, in-app restore/upload, dependencies, deployment, Pi access and unrelated camera changes.
- **Files owned:** `visualz/server/backup.py`, `visualz/server/__init__.py`, `tests/server/test_backup.py`, `visualz/camera/__init__.py`, `tests/camera/test_camera_review.py`, task handoffs.
- **Do not touch:** ledger, other task files, web UI or main. Other docs incorporated only by merging main.

## Acceptance criteria

- [x] AC1: exactly one Store.get snapshot, including an edit absent from on-disk state.json.
- [x] AC2: registered unused media, originals, converted files, fonts, validated animation frames and current picture-set saved JPEGs. A fresh Store loads identical extracted state. The documented extraction command restores exact camera mtimes and the camera worker selects the correct newest photos.
- [x] AC3: schema-declared media fields only; safe relative paths, no symlinks, escapes, FIFOs or scratch files. Missing required media fails before attachment headers. Camera writes become visible as JPEGs only after writing, flushing, fsync and rename.
- [x] AC4: worker-thread I/O, ZIP_STORED/ZIP64, 256 KiB copies and response reads, one download until cleanup completes. Explicit data-storage spool with preflight space estimate and a 64 MiB reserve checked before every ZIP write, including metadata. Output closes on success, failure, cancellation and disconnect.

## Review round 1 fixes

[Review](https://github.com/pepperhorn/visualz/pull/15#pullrequestreview-6145896960), reviewed head `97b4d9e`:

1. Replaced recursive string scanning with registered path/original, settings/scene source_asset, overlay logo.asset and texts[].font_asset, and picture-set items[].asset. Regression preserves `assets/` song titles, overlay text, variables, font family and names; unregistered declared references are included and required.
2. Spool is `<data_dir>/.backup-spool`, opened without following symlinks; the temporary file is created through its directory descriptor via Linux `/proc/self/fd`. No system-default temporary mount is used. Preflight estimates media plus state and ZIP/manifest overhead. Unbuffered writes recheck available filesystem blocks, round the proposed write to filesystem blocks and leave 64 MiB. Short writes also fail. Simulated low/changing space covers preflight, media chunks and central-directory metadata, cleanup and slot reuse without filling a volume.
3. Camera writer uses a sibling `.tmp`, closes the completed write and atomically renames to `.jpg`. Failure removes the temporary path. A paused real partial write proves backups exclude the unpublished photo; a subsequent archive contains a full, decodable JPEG. Separate write and rename failures verify cleanup.
4. Each media ZIP entry has its source DOS date and NTFS mtime extra field (100 ns). Manifest `camera_mtime_ns` records exact source nanoseconds from the opened file. Camera restore sorts by `st_mtime_ns`. Regression uses reversed filenames and three captures 100 ns apart, runs the archive's extraction command and verifies the worker keeps the correct latest two photos.

## T2 HTTP and error contract

- `GET /control/backup.zip`; no body or parameters. HEAD returns 405; there is no preflight/status endpoint.
- Success: HTTP 200, `Content-Type: application/zip`, `Content-Disposition: attachment; filename="visualz-backup-YYYYMMDDTHHMMSSffffffZ.zip"`, exact `Content-Length`, `Cache-Control: no-store`. Build completes before headers, then streams from disk with backpressure. Use a native browser download, without a JavaScript ZIP buffer.
- Overlap: HTTP 409 JSON `{"error":"A backup download is already in progress"}`, no attachment header, `Cache-Control: no-store`. Retry when the first download and cleanup finish.
- Low spool space: HTTP 507 JSON `{"error":"Backup needs more free data storage (64 MiB reserve required)"}`, no attachment header, `Cache-Control: no-store`. Applies both to preflight and space lost during building. Free data storage before retrying.
- Other build failure: HTTP 500 JSON `{"error":"Backup failed: media is missing, unsafe, unreadable, or temporary storage is unavailable"}`, no attachment header, `Cache-Control: no-store`.
- No runtime status event is published. T2 should expose JSON errors from the native download navigation, including 409, 500 and 507. The review demonstrated a same-origin named iframe: success downloads natively, while an error frame document is readable for visible UI feedback. A hidden frame alone conceals errors. No UI code was changed here; mobile Safari remains unqualified.
- Cancellation/disconnect aborts and cleans up. After attachment headers, network/read failure cannot switch to JSON or another status; the browser's download UI handles incomplete transfers using Content-Length.

## Archive and restore contract

Archive root: canonical `state.json`, `backup-manifest.json`, `RESTORE.txt`, selected `assets/` and `camera/` files. Manifest fields: `format: visualz-backup`, `version: 1`, UTC ISO `captured_at`, `schema_version`, and `camera_mtime_ns` mapping relative JPEG paths to integer nanoseconds.

Stop Visualz and use an empty data directory on a compatible installation. Run the Python extraction command in `RESTORE.txt`: it extracts the archive and applies `os.utime(..., ns=(ns, ns))` from `camera_mtime_ns`. The regression executes this exact script. Python extractall alone loses mtimes; ordinary ZIP timestamps alone cannot preserve close captures. Preserve timestamps if moving the extracted tree, for example with `cp -a`. Start Visualz against that directory and retain the backup. No in-app restore was added.

Separate on-disk JSON projections are omitted so stale disk edits cannot override the canonical committed collections on restore. Saved JPEGs for current picture sets are included even if saving has since been disabled; missing camera directories are normal. Unsafe directories or unreadable listed photos fail the build. Unpublished `.tmp` camera files are excluded. Manifest reads are capped at 1 MiB; changed media size/mtime during copying fails the build.

## Verify with

```bash
.venv/bin/ruff check .
PYTHONPATH=/tmp/visualz-t6-playwright xvfb-run -a .venv/bin/python -m pytest
```

Verification after orch-deslop:

```text
All checks passed!
304 passed, 1 warning in 50.37s
```

Focused backup/camera suite: 33 passed. The existing warning is pygame's pkg_resources deprecation. Deslop removed repeated local test imports; the diff and prose were reviewed. Final verification after merging current fetched main `09ef6dd`:

```text
All checks passed!
304 passed, 1 warning in 51.90s
```

`git diff --check` and `git diff --cached --check` passed; no unresolved merge entries. Merge conflict resolution keeps the full lead addendum before Receiver ack and the original acknowledgement below it.

## Decisions / known gotchas

The fixed reserve is 64 MiB on the app's data filesystem. The single-download limit also covers slow clients holding a completed archive. Filesystem free space is checked before writes; unrelated writers still share that filesystem. ZIP NTFS timestamps plus exact manifest nanoseconds support close captures without relying on a particular unzip tool.

GBrain pages read earlier in this task: “Visualz web controls merged”, “Visualz stage engine merged”, “Visualz overlay integration merged”. Repo spec, updated plan and Store/media code govern the implementation. No GBrain writes.

## Open questions

None.

## Return

- **Outcome:** done; all four review findings addressed, awaiting independent re-review.
- **Verification output:** see above.
- **Out-of-scope issues found:** none.
- **Follow-ups:** lead re-review; T2 native System download with visible 409/500/507 errors; lead restore guide. No Pi, PR merge, watch or new child.
- **For GBrain (lead to promote):** saved camera photos must be published atomically, and restoration must reapply manifest nanoseconds to preserve photo chronology.

## Review round 2 fix

Spool directory creation, temporary file creation, and actual writes now report capacity errors as HTTP 507 even when the free-space check passed. Other I/O errors still return HTTP 500. Endpoint regressions cover disk full, quota exhaustion and generic I/O during temporary file creation and writes, including cleanup and retry.

## Review round 3 fix

The spool writer retries the unwritten tail after a positive short write and rechecks the reserve and cancellation before each attempt. A later ENOSPC still returns HTTP 507. Zero progress remains HTTP 500. Endpoint regressions cover recovery to a CRC-valid ZIP, disk exhaustion after a partial write, no progress, cleanup and retry.
