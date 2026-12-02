# Handoff: 0003-t4 — Recorder throughput (Codex → lead)

- **Date:** 2026-12-02
- **Type:** return · **Ledger:** 0003
- **Spec:** [USB recording](../specs/0003-usb-recording.md)
- **Plan:** [T4](../plans/0003-usb-recording.md)
- **Dispatch:** [Pi throughput](2026-12-02-0003-t4-recorder-pi-throughput--lead-to-codex.md)
- **Branch:** `orch/0003-t4-recorder-pi-throughput`
- **Worktree:** `/home/t3box/.t3/worktrees/visualz/t3-789046c5-a3d55cae887a41b8`
- **Base:** `1cd2fc4` · **Receiver ack:** `7f91a4a` · **Implementation:** `6e2f550`
- **Status:** closed · **Outcome:** done, off-device implementation; hardware qualification remains open
- **PR:** [#20](https://github.com/pepperhorn/visualz/pull/20) (draft)

## Goal and scope

Reduce fragmented capture's writer overhead enough to keep a sparse take moving and Stop responsive, while retaining USB authorization, bounded buffering, exact sample alignment, real dropout reporting and recovery. Own recorder code, recorder tests and task handoffs. Audio/renderer, UI, installer, dependencies, HTTP contract and the ledger are outside scope. No Pi access, deployment, merge, watchers or children were used.

## What changed

`Recorder` gathers adjacent queued audio for at most 50 ms and 4,096 frames. A buffer too small for a complete batch plus the source's maximum read drains only already queued data. Unknown source bounds disable timed gathering. Gaps and commands end a batch. A deferred queue item retains its original order and task accounting. Capture continues independently; queued frames remain charged to the existing capacity while gathering. The temporary concatenation is limited to one 4,096-frame full-width block, about 512 KiB at 32 channels/S32. Existing overflow, backlog abort and take-ID guards remain in effect.

`TakeWriter` limits each write iteration to 4,096 frames and checks identity/free space for that block's complete selected-channel byte count. The redundant initial check is removed on ordinary iterations. Segment rotation retains its space check before checkpointing and creating new files. Descriptor validation, UUID/mount checks, pinned FDs, periodic durable checkpoints and recovery are unchanged.

## Evidence and acceptance

- [x] Deterministic full-width 32-channel/44.1 kHz capture-thread test, selected channels 1 and 3, both 16 and 24 bits. After an initial 4,096-frame read, 908 fragments include single-frame reads; every ten patterned reads total 441 frames. Input is delivered as a controlled burst, not wall-clock-paced hardware capture.
- [x] The first disk write is held while capture drains the source, exercising a disk latency outlier without blocking capture or exceeding the frame budget. Paused input is excluded. Resume includes a deliberate 13-frame gap. WAV samples and the checkpoint contain exactly the expected 44,150 frames and one reported dropout.
- [x] Space-check latency is simulated as `1/234` seconds from the Pi probe. The baseline recorder at `1cd2fc4` failed the precursor regression's two-second Stop timeout; pytest completed after 8.65 seconds. The final test uses the capture thread for the same fragment pattern. Fixed runs require 13 space checks after arming and Stop takes about 0.08 seconds at each depth (0.078/0.084 seconds in the recorded focused run). The baseline performs over 1,800 checks for this input.
- [x] Direct large writes stop at a simulated mount removal between bounded blocks; the prior checkpoint survives. Low space at a segment boundary prevents creation of the next files.
- [x] Existing sustained-overload, sparse PCM/splitting, mount replacement, stale IDs, capture errors, arming races, short/no-progress header writes, crash recovery and alias rejection tests pass.
- [x] Ruff, recorder tests with actual Bookworm ALSA 0.8.4, and full Xvfb/Chromium verification pass. Final totals are recorded below.

## Verification

The extracted Bookworm binding used here is `/tmp/visualz-bookworm-review.nkbmUI/usr/lib/python3/dist-packages/alsaaudio.cpython-311-x86_64-linux-gnu.so`. `PYTHONPATH` loads it for the suite itself; the dedicated subprocess test uses `VISUALZ_BOOKWORM_ALSA_DIR` too.

```bash
.venv/bin/ruff check .
PYTHONPATH=/tmp/visualz-bookworm-review.nkbmUI/usr/lib/python3/dist-packages \
VISUALZ_BOOKWORM_ALSA_DIR=/tmp/visualz-bookworm-review.nkbmUI/usr/lib/python3/dist-packages \
.venv/bin/pytest tests/recorder -q -s
PYTHONPATH=/tmp/visualz-bookworm-review.nkbmUI/usr/lib/python3/dist-packages \
VISUALZ_BOOKWORM_ALSA_DIR=/tmp/visualz-bookworm-review.nkbmUI/usr/lib/python3/dist-packages \
xvfb-run -a .venv/bin/pytest -q
```

Final verification output:

```text
All checks passed!
fragments=908, checks=13, stop=0.066s
fragments=908, checks=13, stop=0.068s
77 passed in 2.06s
405 passed, 1 warning in 82.34s (0:01:22)
```

The full-suite warning is the existing pygame `pkg_resources` deprecation. No tests were skipped. `git diff --check` passed.

Orch-deslop: reviewed the complete owned diff and return prose; kept the change focused, with no unrelated cleanup. Re-ran full verification after retaining the segment-boundary check and adding its regression.

## Decisions made and limitations

Batch in the writer so existing capture publication, meters, pause semantics and frame-capacity accounting remain intact. No new capture blocking, USB-check caching or debounce was introduced. At 44.1 kHz, the time bound normally ends a live batch before the frame ceiling; gathering adds at most 50 ms to write latency. The frame ceiling also bounds direct large writes and abort checkpoints.

The simulated workload proves that repeated identity/free-space checks can dominate fragmented writer throughput even for two tracks. It does not establish the hardware failure's exact split between ALSA XRUNs, queue overflow, conversion CPU and flash latency. The test models space-check latency; descriptor/checkpoint checks and actual FAT32 writes are ordinary host operations. Stop cannot preempt a genuinely stalled kernel I/O operation. No loss counter was suppressed or relabelled.

## Open questions and next step

No implementation scope questions remain. Independently review the draft, then have the lead repeat the short X32/Pi/FAT32 sparse take with known signal, pause/resume and timed Stop before increasing track count. AC10 remains open; a 60-minute XR18/visuals/webcam qualification still requires hardware.

GBrain read: `projects/visualz-recorder-installer-pr-16`. For lead promotion: partial ALSA reads multiplied per-buffer USB validation overhead; batch adjacent audio while retaining per-bounded-write authorization and segment-creation checks. Only the lead writes to GBrain.

## R1 receiver ack

Read `3530f26:docs/handoffs/2026-12-02-0003-t4-recorder-throughput-review1--lead-to-codex.md`. Fix allocation failure ownership/accounting with prefetched Stop, and small-buffer paced-read dropouts. Retain default-buffer performance and safety guards. Scope remains recorder, recorder tests and this return; no hardware, deployment, merge, watches or children.


## R1 return

Both findings from [review R1](https://github.com/pepperhorn/visualz/pull/20#pullrequestreview-6146610526) are fixed. The original reviewed head is `dd7162dcc3d3800e0de41680a98e61adbdb8ffcd`; the R1 receiver acknowledgement is `4f30fb3`.

The gather helper returns the block list, task count and prefetched command before allocating the concatenated array. The writer owns all three and releases the consumed frame charge before concatenation. An injected `MemoryError` now enters normal take failure handling while the deferred Stop remains available to the next writer iteration. The regression injects exactly one failure after gathering two 64-frame blocks and prefetching Stop. Stop returns with the allocation error, both queued frames and unfinished tasks reach zero, the writer remains alive, and a later take records and stops successfully.

The gather ceiling now reserves half the configured buffer. With 1,500 frames of capacity, a 1,024-frame block skips timed gathering and goes straight to the writer, leaving room for the next read. The default five-second buffer still allows 4,096-frame batches. The new paced test submits 24 full-width 1,024-frame blocks at 44.1 kHz, selects channels 1 and 3, checks every output sample at 24-bit, requires zero dropouts, and requires Stop in under one second.

Reproduction against the reviewed head: both new tests fail. Stop remains alive after two seconds in the allocation test, and the paced test reports 16 dropouts. Fixed results: both pass; the paced take writes exactly 24,576 frames. The existing fragmented-input regressions still use 13 checks and Stop takes 0.083/0.084 seconds at 16/24 bits in the focused run. These remain host simulations.

R1 verification (same commands and actual Bookworm binding as above):

```text
ruff: All checks passed!
recorder: 79 passed in 2.77s
full Xvfb/Chromium: 407 passed, 1 warning in 84.80s (0:01:24)
```

Orch-deslop: reviewed the R1 diff, test cleanup and handoff prose. No unrelated cleanup was needed. Re-ran Ruff, the actual Bookworm recorder suite and full Xvfb/Chromium verification after that review. Scope and hardware limitations remain unchanged. Next action is independent re-review of the updated PR, then the lead-operated hardware retest.

## R2 receiver ack

Read `2094a1c:docs/handoffs/2026-12-02-0003-t4-recorder-throughput-review2--lead-to-codex.md` and R2 review. Replace hidden gather ownership with writer-loop ownership, cover append/completion faults as well as assembly failure, and remove timed waiting for small-buffer mixed partial/full reads. Preserve default throughput, storage gates and hardware boundaries. No changes outside recorder code/tests and this return.


## R2 return

Addressed [R2](https://github.com/pepperhorn/visualz/pull/20#pullrequestreview-6146750593) from reviewed head `565634d63c9eac43decf4707907130b906552e95`. R2 acknowledgement: `fa0a69f`. This section supersedes the R1 helper and half-capacity design above.

Gathering now runs inside the writer loop. No helper owns dequeued audio or commands or must return ownership through an allocation. The loop retains `pending` immediately after each dequeue and through append. Only successful append and accounting commit that item to the batch. If append fails, the prefetched audio remains pending for the next iteration. Consumed frame charges and unfinished tasks are released in `finally` on any gather or assembly exception. A prefetched Stop remains available to the loop. Request events are signalled after task accounting completes.

Three allocation regressions queue three 64-frame blocks and Stop. They inject a one-shot failure at list append after multiple dequeues, at batch completion with prefetched Stop (before array assembly), or inside NumPy concatenation. The gather-time faults use a writer-thread line trace with a barrier, so the queue ordering and fault location are deterministic. Each requires Stop to finish with the injected error, zero charged frames/unfinished tasks, a live writer and a successful later take. The obsolete helper-return allocation no longer exists.

Timed gathering requires enough capacity for a complete 4,096-frame batch plus the source's maximum read. `NativeCapture.period` exposes the actual negotiated PCM read bound, matching the simulator's existing period attribute. An unknown source bound disables timed gathering. Smaller buffers use nonblocking queue draining, so a partial read never waits while occupying room needed for a full read. Default-buffer batching and all storage gates remain intact.

The paced suite now covers 24 uniform 1,024-frame reads and 12 repetitions of 476/1,024, 477/1,024, 512/1,024 and 750/1,024 at 44.1 kHz, all with 1,500-frame capacity, both immediate and measured-class `1/234`-second checks. All ten cases require zero dropouts, exact selected-channel PCM and Stop under one second. Re-running the 512/1,024 cases against `565634d` reproduced 12 dropouts with both timings; the fix writes all 18,432 frames exactly.

R2 final verification with the actual Bookworm binding (same commands above):

```text
ruff: All checks passed!
fragmented 16-bit: 908 fragments, 13 checks, Stop 0.069s
fragmented 24-bit: 908 fragments, 13 checks, Stop 0.074s
recorder: 90 passed in 6.83s
full Xvfb/Chromium: 418 passed, 1 warning in 88.33s (0:01:28)
```

No tests skipped. The warning remains the existing pygame `pkg_resources` deprecation. `git diff --check` passed.

Orch-deslop: reviewed the owned code/test diff and return prose; removed the gather helper and its allocation-based ownership transfer, retained the two comments explaining pending ownership and read headroom, and added no unrelated cleanup. Re-ran Ruff, real Bookworm recorder tests and full Xvfb/Chromium after reviewing the final source-bound change. No hardware access or qualification. Next action remains independent review, then lead-operated hardware retest.
