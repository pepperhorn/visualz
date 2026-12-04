# Handoff: 0027-t7 — Recording pre-roll (codex → lead)

- **Date:** 2026-12-03
- **Type:** return
- **Ledger:** 0027 · **Spec:** [0027 AC5](../specs/0027-tiny-live-feed.md) · **Plan:** [T7](../plans/0027-tiny-live-feed.md)
- **Branch:** orch/0027-t7-recording-preroll
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-e8051cb3-8deac7ebb1d597c4
- **PR:** https://github.com/pepperhorn/visualz/pull/51
- **Base commit:** 25e34d344113e41b363d97b0fd5f25e5955e5e07
- **Port:** 5477 (unused)
- **Status:** open

## Goal
Start a video take from the preceding keyframe with camera mic audio intact, and expose the take's offset within that file. [Dispatch and acknowledgement](2026-12-03-0027-t7-recording-preroll--lead-to-codex.md).

## Context you need
Read the dispatch, revised spec AC5, plan T7 and [T1 shared-lock state table](2026-12-03-0027-t1-capture-service--codex-to-lead.md). T3 can consume `start_recording(take_id=None, start_at=None, *, take_timestamp=None)`. `start_at` uses `time.monotonic()` and defaults to request time; future/nonfinite values are rejected. Existing take timestamp naming remains available.

GBrain search consulted **Visualz recorder installer merged**, **Visualz recorder first X32 hardware test**, and **Visualz five additional modes in Live and Auto-cycle**. No pre-roll keyword matches; repository documents govern this implementation.

## Scope
- **In / files owned:** `visualz/capture/**`, new `tests/capture/test_capture_preroll.py`, existing capture tests where start behavior changes, and own 0027-t7 handoffs.
- **Changed:** capture service, the new pre-roll tests, `test_capture_container.py`, `test_capture_service.py`, and own handoffs.
- **Out / do not touch:** HTTP/API wiring, audio take linking, UI, renderer, hardware qualification, ledger and other docs.

## Acceptance criteria
- [x] AC-a: real 4 s GOP fixture starts without pending; a take stopped after 200 ms decodes. The first recorded video packet's hash matches the source's preceding keyframe. Camera AAC reference audio remains in the file.
- [x] AC-b: controlled-clock/fake-relay test verifies a 500 ms offset, paired wall times, all sidecar fields and matching start/status metadata.
- [x] AC-c: byte/time limits, cold start, recovery on a new keyframe, idle history expiry and failure invalidation tested. A start earlier than retained history reports `start_before_buffer`.
- [x] AC-d: capture race tests retained; slow setup across a new GOP preserves history and continuity. Sidecar creation is tested with the state lock available.
- [x] AC-e: Ruff and full pytest suite pass; output below.

## Verify with
```bash
python3.11 -m venv .venv && .venv/bin/pip install -e '.[dev]'
mkdir -p .venv/task-tmp
TMPDIR="$PWD/.venv/task-tmp" .venv/bin/ruff check . && TMPDIR="$PWD/.venv/task-tmp" .venv/bin/pytest
git diff --stat main...HEAD
```

## Known gotchas / decisions made
- Defaults: `preroll_max_bytes=8*1024*1024`, `preroll_max_seconds=6.0`. History includes the header in its byte budget. A prepared start keeps a separate bounded reference list across slow disk/muxer setup; both lists reference immutable cluster bytes. New keyframes replace normal history; a prepared take retains its requested GOP until commit or cap failure.
- Timing uses ffmpeg's default Matroska 1 ms TimestampScale, cluster timecode plus signed SimpleBlock relative PTS. Track 1 is video. Anchor the final video PTS in the first complete video cluster to that cluster's monotonic arrival, then retain that media-to-monotonic offset for the capture generation. Wall time uses a paired wall-minus-monotonic sample. This compensates for the duration of the completed cluster and avoids mapping every frame to a burst's arrival time. It cannot measure camera/ffmpeg pipeline latency; videopc accuracy qualification remains T6.
- JSON sidecar `<video-file>.json` is exclusively created through the same guarded RecordingDrive, synced before the first media cluster is written, outside Service._lock. Fields: `take_id`, `start_at`, `start_at_wall_time`, `first_video_frame_monotonic`, `first_video_frame_wall_time`, `take_offset_ms`, `clock_mapping_method`. Wall times are Unix seconds. Start/status expose the same names.
- Pending fallback initially returns null first-frame/offset fields. When a keyframe arrives, status and sidecar gain the actual mapping. An uncovered start yields a negative offset rather than claiming coverage. `preroll_fallback` retains the reason; global `preroll_available`, `preroll_bytes`, `preroll_reason` describe current history. T3 must inspect pending/fallback when linking takes.
- Existing tests changed only for start semantics: container tests now expect immediate pre-roll and decodable short takes; the zero-video service test clears buffered history and suppresses relay keyframe detection to preserve its no-video validation case. Other lifecycle/race tests are unchanged.

## Open questions
None. Physical pipeline latency and the spec's 100 ms accuracy target require T6 on videopc.

## Receiver ack
Lead acknowledges through the ledger.

## Return
- **Outcome:** done.
- **Commits:** acknowledgement d9e0cf9, implementation c5a830c, return 0c62ec0; PR link committed separately.
- **Verification output:**

```text
All checks passed!
================= 817 passed, 278 skipped in 132.13s (0:02:12) =================
```

All 64 capture tests ran. The remaining skips are environment-dependent tests; no hardware qualification was attempted.
- **orch-deslop:** reviewed the owned code diff, tests and return prose. Removed a redundant fixture alias and kept the bounded setup reservation needed for the GOP race. Final verification rerun passed after cleanup.
- **Out-of-scope issues found:** none.
- **Follow-ups:** T3 consumes the metadata and fallback state; T6 measures clock-mapping error on videopc.
- **For GBrain (lead to promote):** retain the requested GOP during slow recording setup; selecting only the latest GOP at commit can lose take coverage across a keyframe boundary.

## Fix round 1
- **Reviewed head:** c5ef60f3bec5bb99d08eae1559faf42c2f7ffaed; review r1 requested changes because a keyframe after a delta frame inside a cluster was ignored.
- **Root cause:** keyframe detection inspected only the first video block. The real H.264/AAC fixture puts later GOP boundaries mid-cluster, so history could expire despite a usable preceding keyframe; pending takes also missed that boundary.
- **Change:** scan all track-1 SimpleBlocks and BlockGroups. A SimpleBlock's keyframe flag or a BlockGroup with no ReferenceBlock identifies an independent video block. A cluster containing one resets pre-roll history and releases pending takes. First-frame metadata uses that keyframe's cluster-plus-block PTS.
- **Boundary choice:** construct a trimmed leading cluster rather than depend on decoder recovery from missing references. Drop video blocks that precede the keyframe in decode order and drop audio blocks in that cluster whose PTS precedes the keyframe. Keep retained block payloads and relative timestamps unchanged, keep the original cluster timecode, regenerate its EBML size, and omit the now-invalid cluster checksum/position/previous-size elements. Retained audio stays on the same timeline. Already-active recordings and takes preparing from an earlier GOP receive the full original cluster so their continuity is preserved.
- **Regressions:** SimpleBlock and BlockGroup tests cover a leading delta frame, a mid-cluster keyframe, signed relative timestamps and interleaved audio; they verify trimmed contents, keyframe-based offsets and pending-path delivery. The unchanged real four-second H.264/AAC source now runs across several GOPs: short takes start at frame counts 210, 330 and 450 after the original GOP would have expired, return without pending, and decode after a 200 ms take. Their first video packet hashes match the preceding relay keyframe, and AAC decodes too. A cap-forced pending take exercises the later keyframe path. The test also confirms multiple real mid-cluster keyframes were observed.
- **orch-deslop:** reviewed the fix diff, regression tests, return notes and updated PR body. No redundant abstractions or comments needed removal. Full verification rerun passed after review.
- **Verification:**

```text
All checks passed!
================= 820 passed, 278 skipped in 156.55s (0:02:36) =================
```

All 67 capture tests ran, including existing lifecycle races. Implementation commit: `56217c4`.
- **Decisions / follow-ups:** no hardware accuracy claim changed; T6 still qualifies the fixed per-generation clock mapping on videopc. Only previously owned capture code/tests and this return handoff changed.

## Fix round 2
- **Reviewed head:** 13b3b42b6c85904e7feea695dc3ec9b80ed8ff62; review r2 found a setup-to-live hand-off gap and first-keyframe selection in multi-keyframe clusters.
- **Setup hand-off:** every Start now registers a bounded preparation buffer under `Service._lock`, including when history is cold, expired or lacks a covering keyframe. Relay arrivals update this buffer throughout drive/file/muxer setup. If a covering keyframe arrives, select it; otherwise retain the first available decodable fallback boundary and its subsequent clusters. Commit snapshots that buffer, detaches preparation and publishes the recording in the same critical section. Later arrivals go to the recording queue. Slow operations remain outside the lock. Caps still invalidate preparation rather than allow unbounded storage.
- **Fallback metadata:** a fallback keyframe newer than the request produces a negative offset and preserves the original fallback reason, such as `time_limit`, even when Start returns with playable media already prepared and `pending=False`. A fallback with no retained keyframe still returns pending. New eligible boundaries may improve the selected start during setup without discarding necessary continuation after the selected boundary.
- **Latest eligible keyframe:** retained boundary clusters keep every independent video block. Start chooses the maximum mapped keyframe PTS at or before `start_at` and passes that exact block to the cluster trimmer. Metadata uses the same selected PTS. The pending path uses the same selector, choosing the first later boundary only when no eligible boundary exists. Retained audio timestamps and block payloads stay unchanged.
- **Tests:** deterministic keyframe injection during drive setup and prepared muxer creation covers cold and expired history, preserves continuation across publication without gaps or duplicates, verifies negative offset/reason persistence and decodable packet validation. A real four-second H.264/AAC fixture gates expired-history setup until the next boundary, then stops after 200 ms and decodes with `-xerror`. Synthetic all-keyframe MJPEG and multi-keyframe H.264 clusters verify the 43 ms offset instead of 243 ms, exact-boundary selection, exclusion of future keys and audio trimming. The earlier BlockGroup regression now also checks timestamp-aware selection of its retained boundary.
- **orch-deslop:** reviewed the fix diff, tests, return notes and updated PR body. No further cleanup was needed. Full verification rerun passed after review.
- **Verification:**

```text
All checks passed!
================= 829 passed, 278 skipped in 164.00s (0:02:43) =================
```

All 76 capture tests ran. Implementation commit: `acb8787`.
- **Follow-ups:** T3 should treat `preroll_fallback` and negative offsets as missing take coverage even when pending is already false; T6 still qualifies physical clock accuracy. Only owned capture files and this return handoff changed.

## Fix round 3
- **Reviewed head:** 5f373688d31b8bc4d132a6014a7a27061635c549; [review r3](https://github.com/pepperhorn/visualz/pull/51#pullrequestreview-6179277202) found that appending a new keyframe during setup could cross the byte cap and discard that usable boundary with the older GOP.
- **Fix:** byte and time enforcement now share one decodable-suffix selector. Before clearing history, examine every retained keyframe, including the incoming keyframe and later keys inside the same cluster. A candidate must fit the byte cap together with the header and all continuation clusters and must satisfy the time cap. Keep the latest eligible covering keyframe, or the first later fitting keyframe as a fallback. Trim only the prefix before the selected boundary; retain every following cluster. The search keeps at most one eligible and one future candidate, rather than accumulating rewritten cluster copies.
- **Metadata:** a future fallback retains the negative offset calculated from its actual first frame, plus `byte_limit` or `time_limit` on the setup reservation. A usable buffered boundary after an explicitly older request is now used immediately with `start_before_buffer`, rather than waiting for another GOP. If no boundary plus its continuation fits, history is invalidated and recording remains pending until another usable keyframe. A single oversized boundary is covered by the explicit pending regression.

### Cap/trim audit

| Entry point | Result |
|---|---|
| Relay replaces normal history at a new keyframe | Earlier GOP is dropped; all keys within the new boundary cluster remain available for timestamp selection. |
| Normal history byte cap / time cap | Shared suffix selector retains a fitting newer keyframe instead of clearing usable data. Later keys in the same cluster are reconsidered too. |
| Setup append / replacement exceeds byte or time cap | The same selector considers the just-appended boundary and all continuation before deciding to remain pending. |
| Status expiry | Both normal and setup histories use the same selection and cap checks. |
| Start decision / commit expiry | The same checks run before reserving and publishing; commit can retain a newer fallback already inside the setup reservation. |
| Active recording after history eviction | Its writer queue still receives full continuation clusters; history eviction does not truncate the active take. Queue overflow remains an explicit recording error. |
| Owner failure / retirement and setup rollback | Generation invalidation and explicit setup failures still discard unusable history; no media from a retired owner is reused. |

- **Tests:** one eight-row table replays real Matroska clusters remuxed from the existing four-second H.264/AAC fixture through setup byte/time caps, status/commit expiry, normal-history byte/time caps and status expiry, plus an in-bounds control. Each row records for 200 ms, verifies the exact offset and its sign in start/status/sidecar, and decodes video and AAC with `-xerror`. Negative fallback cases preserve their reason; the in-bounds control has a positive offset. The byte-cap reproduction uses an initially full reservation and a new boundary that fits on its own. Unit regressions cover the 32-byte fitting replacement, a 21-byte oversized boundary, and later fitting keys within a byte-limited or time-expired cluster. The original idle-expiry unit test now advances the clock instead of corrupting its cached timestamp. The older-request fallback test now expects immediate decodable media when a newer boundary is already buffered.
- **orch-deslop:** reviewed the code, tests, cap audit and updated PR body. Replaced the nested cap-reason expression with direct branches. Full verification rerun passed after cleanup.
- **Verification:**

```text
All checks passed!
================= 841 passed, 278 skipped in 183.88s (0:03:03) =================
```

All 88 capture tests ran. Implementation commit: `a203020`.
- **Follow-ups:** T3 must retain the negative fallback offsets; physical clock accuracy remains T6. Only owned capture files and this return handoff changed.

## Fix round 4 — single-buffer redesign
- **Reviewed head:** 46e5c0b940b6309e277750ee11a4440efd956554; [review r4](https://github.com/pepperhorn/visualz/pull/51#pullrequestreview-6179529776). Human approved replacing the buffer design.
- **Design:** `PreRollBuffer` owns the header, a plain sequence of immutable `PreRollEntry` objects, and the active `Reservation`. Each entry holds one keyframe's media PTS, mapped monotonic time and complete Matroska segments through the next keyframe. Cluster splitting preserves retained video/audio packet timestamps and lacing bytes. Continuation updates replace the last immutable entry, so snapshots cannot observe a partial mutation.
- **Trimming invariant:** `trim()` is the only cap/expiry implementation. It drops whole oldest entries until header plus retained bytes and oldest-frame age satisfy both caps. The earliest fitting suffix survives; no request-independent path skips forward to the latest keyframe. If even the newest entry cannot fit, history is empty and a take can remain pending. The old suffix search, setup append buffer and ad-hoc expiry paths are removed.
- **Selection invariant:** the pure `select_start(entries, start_at)` chooses the maximum keyframe time at or before the request, otherwise the minimum later time, otherwise no entry. The returned offset is always `(start_at - entry.monotonic) * 1000`, including negative fallback offsets. It performs no I/O or locking and is used for reservation snapshots and pending-to-live starts.
- **Reservation invariant:** `resolve()` is the sole reservation updater/resolver. Trimming refreshes its immutable snapshot from the same buffer; commit detaches it under the lock before publication. Owner failure resolves it as cancelled before clearing the header or clock mapping. Later cleanup cannot revive a cancelled reservation. All buffer/reservation transitions remain under `Service._lock`; disk work, spawning and joins remain outside it.
- **Tests:** the original eight-case real H.264/AAC matrix remains. New gated watchdog/setup-expiry reproduction checks repeated status calls and synchronous Start rejection with file cleanup. Three real seven-keyframe MJPEG/AAC cases exercise live byte trimming, Status expiry and Start expiry, retaining the second keyframe with a +10 ms offset and decoding with `-xerror`. Pure selection tests include exact boundaries, future fallback and empty history. A stdlib-only, fixed-seed (`270047`) 4,000-iteration state-machine test interleaves arrivals with random key positions, both caps, expiry, owner stalls/failures, starts, stops and status calls; each operation category occurs over 300 times. It checks cap bounds, latest-eligible/earliest-future selection, exact signed offsets, cancellation and status safety. Fake drive/writer assertions verify I/O and constructor work run with the state lock available.
- **Existing test adaptations:** private buffer/reservation inspections now use the new class. The old “replace previous GOP” check now requires both in-cap keyframe entries to survive; zero-video validation suppresses buffer ingestion while preserving the final validation assertion. No lifecycle race assertions were weakened.
- **orch-deslop:** reviewed the redesigned buffer, resolver, tests and PR prose. Removed an unused keyframe binding, specified immutable snapshot types and renamed the obsolete GOP-replacement test. Full verification rerun passed after cleanup.
- **Verification:**

```text
All checks passed!
================= 851 passed, 278 skipped in 189.63s (0:03:09) =================
```

All 98 capture tests ran. Implementation commit: `01b367a`.
- **Follow-ups:** physical timestamp accuracy remains T6; T3 must preserve negative fallback offsets. Only owned capture files and this return handoff changed.

## Fix round 5 — queue hand-off and pre-roll space check (Opus)
- **Reviewed head:** 084e93e1f10f89c9ec1082604d0045a2d7b30a2e; review r5 on #51. Implementer for this round: Claude Opus 5.5 (`claude-opus-5-5`), at the human's request.
- **Queue overflow (r5 #1):** a pending take released by one arrival queued one item per keyframe entry, so a real MJPEG cluster with 18 keyframes filled the 16-slot queue. `_relay_cluster_locked` now joins the selected suffix into one item. Every relay arrival is now exactly one queue item, pending or live. Pre-roll goes through `recording.preroll`, never the queue, so the buffer caps cannot fill it. The 16 slots now only limit how many arrivals the writer can fall behind, as in T1. Selection and the enqueue stay under the same `Service._lock` hold.
- **Space before pre-roll (r5 #2):** after creating the file and spawning the muxer, Start reads `Reservation.size` (header plus reserved entries) under the lock, then calls `drive.check_space(minimum_free_bytes + preroll_bytes)` off the lock. A failure raises `OSError` through the existing rejected-start cleanup: muxer aborted, file discarded, drive closed, reservation cancelled, nothing published. The writer now runs the same reserve and muxer check (`_check_writer`) before the header and before every pre-roll chunk, as it did for live media. If space drops after Start's check, the writer stops before writing any media.
- **Remaining window:** the reservation can grow between Start's check and publication, because arrivals during that gap stay in the reservation. Those extra bytes are covered only by the writer's per-chunk reserve check, as live media is. This is bounded by `preroll_max_bytes`.
- **Tests:**
  - `test_real_mjpeg_cluster_with_more_keys_than_queue_slots_releases_pending_take`: real FFmpeg 32×32 120 fps MJPEG, relay mux settings, no mic. It picks a cluster with more than 16 keyframes, starts a cold pending take, relays the cluster after the request, and asserts one queue item, every keyframe recorded, no error and an `-xerror` decode.
  - `test_low_space_rejects_take_before_any_preroll_is_written[setup|writer]`: real H.264/AAC GOP replayed into history (over 10 KB of pre-roll). `setup` drops space after the first check: Start raises, no file remains, capture stays streaming with history intact and no reservation. `writer` drops space after Start's checks: the take errors with the reserve message, zero video packets and a 0-byte file.
  - Seeded state machine (seed 270047, now 8,000 iterations): arrivals include 17–20-keyframe clusters, more often when a take is pending. Half of Starts expire history first, and a pending Start is followed by an arrival. The fake writer drains before each arrival, and the test asserts at most one queued item and no overflow error. A new `low_space` setup action leaves exactly the reserve at file creation. The test asserts Start raises the reserve error, leaves no file and publishes no live recording. Each new case runs more than 15 times (low space 40, large releases 19).
  - All three new real-media tests and the seeded test fail on 084e93e (`16 == 1` queue items, `DID NOT RAISE OSError`, `117 == 0` video packets).
- **orch-deslop:** reviewed the diff and this prose; no code changes needed.
- **Verification:**

```text
$ .venv/bin/ruff check . && .venv/bin/pytest
All checks passed!
854 passed, 278 skipped in 195.12s (0:03:15)
```

Only owned capture files and this return handoff changed.
