# 0015 — Download a full Visualz backup

- **Status:** approved
- **Ledger:** 0015 · **Plan:** [0015-system-backup](../plans/0015-system-backup.md)
- **Author:** lead · **Date:** 2026-12-02

## Goal

Add **Download backup ZIP** to System. The existing single-overlay export cannot preserve a complete show and its media.

## User-visible behaviour

The browser saves a timestamped `visualz-backup-*.zip`. It contains current committed Visualz state (settings, scenes, overlays, picture sets, and asset references), all registered assets even if unused, originals when kept, converted media, animation frames, uploaded fonts, and camera photos explicitly saved to disk for current picture sets.

The archive paths are relative to the Visualz data directory. A small manifest identifies the format, version and capture time. Document copying the state and media into an empty data directory on a compatible Visualz install while the service is stopped. No in-app restore, OS files, environment files, logs, or gig recordings.

## Acceptance criteria

- [ ] AC1 — State comes from one current Store snapshot, including a recent committed edit that has not flushed to disk.
- [ ] AC2 — Originals, derivatives and manifest-referenced animation frames survive. A fresh Store pointed at the extracted data directory loads the same config and resolves its media.
- [ ] AC3 — Archive only known Visualz state and regular media files within the data root, not arbitrary paths, symlinks or scratch files. Failure to read a required asset must not yield a seemingly complete ZIP.
- [ ] AC4 — I/O stays off the control event loop. Large media is not buffered in RAM or recompressed. Any temporary output is cleaned up on success, failure or cancellation, and overlapping downloads cannot exhaust the Pi.
- [ ] AC5 — System offers a clearly labeled download that works on mobile without disturbing live controls. Download failure is visible.

## Open questions

None. A restore button is out of scope.
