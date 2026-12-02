# Plan 0015 — Download a full Visualz backup

- **Spec:** [0015-system-backup](../specs/0015-system-backup.md)
- **Base:** main @ `98e80bf`
- **Verification:** `.venv/bin/ruff check . && xvfb-run -a .venv/bin/pytest` with Chromium installed.

## Approach

Use the current Store snapshot as canonical `state.json`. Derive media entries from registered asset paths, their originals, validated animation manifests and saved JPEGs for current camera picture sets. Don't zip the entire data directory.

Use the standard-library ZIP writer with ZIP64 support. Store compressed media without recompression, copy in bounded chunks and keep I/O off the event loop. Use a single in-flight download and clean up on client disconnect. No new dependencies. Use an internal control download at `GET /control/backup.zip` with attachment and no-store headers.

### T1 — Archive builder and download

- **Depends on:** none.
- **Route:** implement (default).
- **Owns:** `visualz/server/backup.py`, `visualz/server/__init__.py`, `tests/server/test_backup.py`, `visualz/camera/__init__.py`, `tests/camera/test_camera_review.py`, task handoffs.
- **Acceptance:** AC1–AC4. Verify a fresh Store round trip, asset and camera media, exclusions, concurrency and cleanup. Publish saved camera photos atomically and preserve their restore order. Document exact download and failure behaviour for T2.
- **Verify:** `.venv/bin/ruff check . && xvfb-run -a .venv/bin/pytest`.

### T2 — System download control and help

- **Depends on:** T1 and 0013 merged. Run before the not-yet-dispatched font picker (0014) and phone layout (0017), which edit the same `web/index.html`.
- **Route:** implement (default).
- **Owns:** `web/index.html`, `tests/web/test_system_backup.py`, task handoffs. Lead owns restore docs.
- **Acceptance:** AC5. Use a native browser download, not a JavaScript ZIP buffer. Test download and failure in Chromium at mobile width.
- **Verify:** `.venv/bin/ruff check . && xvfb-run -a .venv/bin/pytest`.

## Merge order

T1 → T2. Deploy after both are green and merged. Smoke-test a small archive without logging its contents.

## Risks

- If an asset disappears between snapshot and read, fail cleanly. Never lock the renderer for a download.
- If temporary disk space is used, report insufficient space and release it when the request ends. Don't retain server-side backup history.
