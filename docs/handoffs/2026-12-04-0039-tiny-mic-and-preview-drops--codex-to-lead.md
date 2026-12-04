# Handoff: 0039 — Tiny mic and preview drops (codex → lead)

- **Date:** 2026-12-04
- **Type:** return
- **Ledger:** 0039 (quick lane; no separate spec or plan)
- **Branch:** orch/0039-tiny-mic-and-preview-drops
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-1733b750-e2673df0361bc7d2
- **Base commit:** 3ae3432af7796063b53b3cc8dbc5ae0b06e84049
- **Port:** 5590 (no server started)
- **PR:** https://github.com/pepperhorn/visualz/pull/56 (draft)
- **Commits:** c335c03 (ack), 04ef6bc (implementation and return)
- **Status:** closed

## Goal and context
Fix the Tiny mono mic capture failure, expose ffmpeg failure diagnostics, and stop counting unused preview frames as drops. [Dispatch and acceptance criteria](2026-12-04-0039-tiny-mic-and-preview-drops--lead-to-codex.md).

## Scope
- **In / files owned:** visualz/capture/__init__.py; visualz/__main__.py camera argument defaults/help only; .gitignore; tests/capture/test_capture_service.py; the two 0039 handoffs.
- **Out:** renderer, camera API, recording format, deployment, ledger, other documentation.

## Acceptance criteria
- [x] Default mic command uses plughw; command tests cover default and explicit hw devices.
- [x] Failed capture logs a bounded stderr tail; fake ffmpeg emits 100 KB and exits 251.
- [x] No preview reader means zero drops; recent reads enable overwrite counting; idle readers expire.
- [x] .cloudflare/ is ignored (`git check-ignore .cloudflare/test-cache`).
- [x] Ruff and full pytest pass; post-deslop verification repeats the full suite.

## Verify with
```bash
python3.11 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/ruff check . && .venv/bin/pytest --basetemp=.venv/full-test-tmp
```
Scratch files and pytest output are under .venv in this worktree.

## Known gotchas
GBrain page read: projects/visualz-camera-api-0027-t3. Capture owns its device and preview generation; process I/O and warning logging remain outside Service._lock.

## Open questions
None. Lead must re-check the physical mono mic on videopc after merge.

## Return
- **Outcome:** done
- **What changed:** ALSA plughw defaults and explicit hw adaptation; stderr drain thread retaining the last 4096 bytes, logged after failed process cleanup; drop counting gated by a successful preview read within the last second; Cloudflare cache ignore.
- **Verification output:**
  ```text
  All checks passed!
  104 passed in 115.77s (targeted capture suite)
  924 passed, 309 skipped in 227.04s (full suite)
  ```
  Post-deslop full rerun: `All checks passed!`; `924 passed, 309 skipped in 211.52s`. Optional browser/display coverage is skipped in this environment. Orch-deslop reviewed the code diff and authored prose; no cleanup was needed.
- **Decisions made:** Convert explicit hw: devices to plughw: in the generated command so existing launch settings also work with mono mics. Keep the dropped_frames status field and count only preview overwrites while a reader is active within one second; this avoids a status/API change. Snapshot reads do not activate the preview consumer. Reset reader activity when capture loses its generation. Keep stderr diagnostics in warning logs, preserving the existing capture_error format and recording error propagation.
- **Out-of-scope issues found:** none.
- **Follow-ups:** physical videopc test by the lead; preview dropped_frames remains a count of overwrites for an active consumer, not H.264 packet loss.
- **For GBrain (lead to promote):** ALSA hw input may reject a mono Tiny mic because ffmpeg requests stereo; plughw adapts channels/rate.

## Review r1 fix
- **Review:** https://github.com/pepperhorn/visualz/pull/56#pullrequestreview-6184528107 (P3, inherited stderr prevents EOF).
- **Root cause:** the stderr reader used blocking reads and cleanup joined it until EOF. A helper inheriting stderr could outlive ffmpeg indefinitely.
- **Fix:** make stderr nonblocking and poll readability at 50 ms intervals. After ffmpeg is reaped, signal the collector to perform one nonblocking read of at most 64 KiB and exit. Retain only the final 4096 bytes. Cleanup joins that finite collector and closes the stream; all pipe I/O and logging remain outside Service._lock.
- **Regression coverage:** wrappers spawn a helper that keeps stderr open for 60 seconds. The exit-251 case must restart within two seconds; close must also finish within two seconds. Both pass. Restoring the blocking reader made both regressions fail in 4.23 seconds; the fixed reader was restored before verification.
- **Verification:** focused stderr tests: `3 passed, 37 deselected in 1.05s`. Ruff: `All checks passed!`. Full pytest: `926 passed, 309 skipped in 212.34s`. Orch-deslop found no cleanup needed; full verification rerun passed: `All checks passed!`; `926 passed, 309 skipped in 213.16s`. Optional browser/display skips remain unchanged.

## Review r2 fix
- **Review:** https://github.com/pepperhorn/visualz/pull/56#pullrequestreview-6184684415 (round 1 resolved; stderr descriptor limit remains).
- **Root cause:** select() cannot monitor descriptor numbers at or above FD_SETSIZE (1024), even if capture stdout is below that limit. The stderr reader crashed, leaving ffmpeg blocked writing diagnostics until capture timed out.
- **Fix:** use select.poll() for stderr readiness with the same 50 ms timeout. Keep nonblocking reads, the bounded final drain, and the 4096-byte retained excerpt.
- **Regression coverage:** parameterize the exit-251 / 100 KB stderr test to duplicate stderr to a free fd >= 1024 with F_DUPFD_CLOEXEC, while asserting stdout remains below 1024. Check both exit code and exact excerpt length/final diagnostic. Keep both inherited-stderr timeout tests from r1. Focused result: `4 passed, 37 deselected in 1.11s`.
- **Verification:** Ruff passed. Full pytest: `927 passed, 309 skipped in 224.09s`. Orch-deslop found no cleanup needed. Post-deslop rerun: `All checks passed!`; `927 passed, 309 skipped in 223.91s`. The flaky lock test passed both runs; optional browser/display skips remain unchanged.
- **Follow-ups:** pre-existing flaky `tests/server/test_camera_video_span.py::test_linked_stop_waits_for_delayed_covering_pts_outside_capture_lock`, line 122: `assert service._lock.acquire(blocking=False)` can return False while another thread briefly owns the lock. Review r2 reproduced this 3/40 runs with unchanged capture from merge base 3ae3432 and 1/40 at b111e47. Leave it unchanged in this PR; a separate test synchronization fix is needed.
