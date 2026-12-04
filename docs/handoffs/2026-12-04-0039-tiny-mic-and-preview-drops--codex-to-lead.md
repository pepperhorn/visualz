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
