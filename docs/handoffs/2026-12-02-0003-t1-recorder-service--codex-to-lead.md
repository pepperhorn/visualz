# Handoff: 0003-t1 — Recorder service (Codex → lead)

- **Date:** 2026-12-02
- **Type:** return
- **Ledger:** 0003 · **Spec:** [USB recording](../specs/0003-usb-recording.md) · **Plan:** [T1](../plans/0003-usb-recording.md)
- **Dispatch:** [receiver acknowledgement](2026-12-02-0003-t1-recorder-service--lead-to-codex.md)
- **Branch:** `orch/0003-t1-recorder-service`
- **Worktree:** `/home/t3box/.t3/worktrees/visualz/t3-bccda80b-6c63efb18ea3849e`
- **Base commit:** `c042b91`
- **PR:** https://github.com/pepperhorn/visualz/pull/17 (draft against main)
- **Port:** service default 5212; development 5231
- **Status:** closed
- **Outcome:** first-test backend milestone complete; physical qualification pending

**Code commit:** `5c9f58fc613d42bab99677b3ad4d0938bbb9613d`; later commits update this return.

## Goal and scope

Implement a separate recorder process for native USB capture and simulated, sample-accurate multitrack tests. Owned files: `visualz/recorder/**`, `tests/recorder/**`, and this task's dispatch/return handoffs. No audio-package, web, deploy, ledger or Pi changes.

## Acceptance and result

- Sparse channels retain original one-based names at 16/24-bit. Tests compare signed samples against integer references at both widths, including extrema.
- Pause excludes the paused interval. Injected missing frames and queue overflow become silence; all selected tracks split at the same frame. Tests concatenate segments and verify bytes and lengths.
- Audio queue capacity defaults to five seconds plus the writer's current block. Capture never waits for disk writes. A blocked-writer test proves bounded buffering and aligned overflow silence.
- Record requires an existing directory on a mounted USB-backed vfat, exfat, ext4 or xfs filesystem. Mount ID and directory identity are checked before each block and every 200 ms while idle/paused with an open take. All artifacts use pinned directory descriptors, avoiding path fallback after unmount. Below 16 MiB free, writing stops with an error. No directory or drive selection is implicit.
- WAV headers and take metadata are fsynced at roughly one-second write intervals, segment boundaries and Stop. A killed-process test reopens checkpointed files. USB removal preserves the last checkpoint; files can contain audio beyond the last declared header length.
- Native capture uses the existing libasound adapter, reads applied properties on the same handle, and never constructs a default stereo PCM. S32_LE is preferred, with S16_LE fallback. No resampling or gain processing.
- Recorder owns independent capture/writer threads and an aiohttp process. A capture failure finalizes the take and requires service restart. Visuals are never imported or contacted.

## HTTP/frontend contract for T3

Base URL is the separate recorder origin, normally port **5212**. No CORS configuration is needed for a same-origin recorder page. The service serves `web/recorder/index.html` at `/` and static assets under `/recorder/` when that source directory exists at process startup. Use absolute API URLs from that origin. No frontend files are included in T1.

- `GET /api/status` returns a full snapshot.
- `POST /api/record` accepts JSON `{"channels":[1,3,18],"bit_depth":24,"gig_name":"Rehearsal"}`. Omitted channels means all available channels; depth defaults to 24 and name to blank. Channels must be a nonempty, unique list of integers in `1..channel_count`. Selection/depth remain fixed for the take; include checkboxes should be editable before Record. Blank name omits the gig prefix. Slashes and unsafe name characters become underscores; collisions receive numeric suffixes.
- `POST /api/pause`, `/api/resume`, `/api/stop` accept empty bodies, `{}`, or `{"expected_take":"OPAQUE-TAKE-UUID"}`. When supplied, the value must match `take_id` under the transition lock; mismatches return HTTP 409 `{"error":"The take changed; refresh status before controlling it"}` without a transition. Pause is valid while recording, Resume while paused, Stop while recording/paused/error. Stop drains queued audio and completes the headers before responding. The frontend owns Stop confirmation.
- Successful POSTs return HTTP 200 with the complete status snapshot. Validation, invalid transitions and Record/Stop filesystem failures return HTTP 400 `{"error":"reason"}`. Background failures appear as `state:"error"` and a non-null `error` in snapshots. Unknown action URLs return 404.
- `GET /ws` upgrades to a read-only WebSocket. It sends full snapshots about every 100 ms with an added `"type":"status"`. Commands use HTTP. Every client receives the same service state. Reconnect by fetching status/opening another socket; snapshots carry a shared, strictly increasing `sequence` generated when each snapshot is built under the recorder state lock. The frontend compares HTTP and WS sequences within its current connection generation and resets its ordering baseline on reconnect.

Snapshot fields:

| Field | Meaning |
|---|---|
| `sequence` | positive integer, strictly increasing across all GET/POST/WS snapshots for the service lifetime |
| `state` | `idle`, `recording`, `paused`, `stopping`, `error` |
| `error` | null or human-readable failure; persists after failed take until successful Record |
| `take` | most recent published take folder basename for display, initially null |
| `take_id` | opaque UUID for that published take, initially null; use this value in `expected_take`, never the display basename |
| `rate`, `channel_count` | actual capture sample rate and full USB width |
| `channels`, `bit_depth` | selected original one-based channels and selected WAV depth; initial selection is all |
| `frames`, `elapsed` | recorded timeline including silence gaps, excluding pause; elapsed is frames/rate in seconds |
| `written_frames`, `bytes_written` | completed writer frames and audio payload bytes across selected tracks; excludes headers/metadata and is not a durability receipt |
| `dropouts` | missing-source reports plus discarded capture blocks; metadata groups contiguous unwritten gaps |
| `meters` | one object per USB slot: `{"channel":1,"peak":0.5,"clip":false}`; peak is linear full scale, clip means near full scale in the latest block, not a latched indicator |

Meters continue during pause/idle. Stop freezes the take's counters. A new successful Record resets counters. Record after capture failure is refused until service restart. Drive failures can be retried after selecting/restoring the configured mount; the CLI path is fixed for the process lifetime.

## CLI contract for T2

```bash
python -m visualz.recorder --host 0.0.0.0 --port 5212 \
  --device visualz_capture --channels 32 --rate 44100 \
  --record-dir /existing/usb/takes
```

`--record-dir` is mandatory and must already exist. `--device` defaults to `visualz_capture`. Prefer explicit full-width `--channels` and native `--rate` supplied by T2. Without channels, use the bounded probed device maximum; unbounded plugins require an explicit count. Rate probing tries 44100 then 48000 if omitted; explicitly requested rates must match applied rates. `--simulate` substitutes paced deterministic capture but retains USB enforcement. No credentials, root operations or ALSA configuration changes are performed.

## Take contract and decisions made

- One mono WAV per selected USB channel: `ch-01.wav`, `ch-03.wav`, then `ch-01-part-0002.wav`, etc. Every segment has at most 1,000,000,000 payload bytes per channel, below FAT32 and RIFF limits. Join by segment order; no samples overlap or disappear at boundaries.
- `take.json` is the text track list/event record: timezone-bearing local start time, channels, rate, bit depth, recorded frames, dropout `{frame,frames}` entries and segment `{segment,start_frame}` entries. Starts and lengths use the pause-excluded recorded timeline. Gig folder timestamp uses local time at Record.
- S32-to-24/16 conversion discards low bits by arithmetic shift; S16 capture is first represented as left-aligned S32. No dither or other processing.
- ALSA EPIPE does not expose an exact missing-frame count through this adapter. The native path estimates the gap from monotonic time since its previous read, with a minimum period. Injected known gaps and queue-overflow gaps are exact; real overrun lengths require hardware qualification. This limitation must remain visible in hardware results.
- USB tests use a test-only injected drive adapter for temporary directories. No production flag bypasses USB enforcement. The native null-device tests exercise real libasound and a subprocess runs with Debian Bookworm's extracted 0.8.4 binding.

## Verification

```bash
.venv/bin/ruff check .
PYTHONPATH=/tmp/visualz-t6-playwright xvfb-run -a .venv/bin/python -m pytest
VISUALZ_BOOKWORM_ALSA_DIR=/tmp/visualz-bookworm-review.nkbmUI/usr/lib/python3/dist-packages \
  .venv/bin/pytest tests/recorder tests/audio/test_bookworm_compatibility.py -q
.venv/bin/python -m visualz.recorder --help
```

Final verification output:

```text
All checks passed!
289 passed, 1 warning in 49.01s
20 passed in 0.70s (Bookworm binding; recorder plus native audio compatibility)
```

The warning is the existing pygame/pkg_resources deprecation. CLI help also passed. `orch-deslop` removed a redundant exception clause and formatted the owned files; shutdown cleanup was tightened before the final whole-suite rerun.

## Known gotchas, open questions and follow-ups

GBrain read: “Visualz stage engine merged” and “Visualz Pi installer merged”. No new cross-project recorder decision found. No open implementation question for this milestone.

Hardware tests are still required: X32 first with a few channels, then increased channel count and XR18; real shared capture, filesystem behaviour and throughput under visuals/webcam load. No Pi access or deployment occurred. Stereo, markers, saved arm sets, auto-record, drive enumeration/speed qualification/time-remaining UI, formatting, shares and eject remain later acceptance. The frontend sticky transport, include checkboxes and navigation remain T3. Free-space enforcement here is a fixed safety reserve, not full AC8's speed qualification or ten-minute warning.

For GBrain (lead to promote): Bookworm-safe full-width capture can reuse the native libasound adapter without constructing pyalsaaudio PCM; pinning USB directory descriptors prevents SD-path fallback after mount removal.

## Review round 1 fixes and operator recovery

Acknowledged the six findings in [review 6146004178](https://github.com/pepperhorn/visualz/pull/17#pullrequestreview-6146004178) and the lead's addendum at `dc49b6717236bcd61cf0553dc94e64f3a7597ad8:docs/handoffs/2026-12-02-0003-t1-recorder-service-review1--lead-to-codex.md`. The owned files and HTTP/WS fields, routes and existing CLI flags remain the same. The lead's UUID coordination at `32b888c` adds optional `--expected-uuid`.

1. Drive validation reads the opened directory FD's kernel `mnt_id`, matches that exact mountinfo entry and its major/minor against `fstat`, then checks USB sysfs backing. Reopening the configured directory must yield the same mount ID, device and inode. Stacked local-over-USB mounts and bind overlays cannot authorize writes using a hidden USB entry.
2. Capture failure and take publication share the state lock. A capture failure during drive open/initial sync fails Record and waits for take finalization. It cannot clear the failure or publish a permanent recording state with dead capture.
3. The app tracks WS connections, closes them during `on_shutdown`, and refuses new sockets once shutdown starts. Recorder cleanup therefore runs before the ordinary handler timeout even with an open UI. Cleanup is idempotent.
4. Mount validation and free-space enforcement are separate operations. Audio reserves 16 MiB plus the next complete multichannel block's size before writing; idle/paused takes also check the reserve. Low space stops capture into that take and uses the reserve to checkpoint the last common fully completed frame. If a block fails halfway through selected tracks, its samples are excluded from the common frame boundary. Missing/replaced mounts prevent further checkpoint writes and retain the preceding checkpoint.
5. `take.json` is now written and fsynced to `.take.json.tmp`, atomically replaced through the pinned directory FD, and the directory is fsynced. The previous metadata survives a temporary-file write or replace failure. The take parent directory is also synced on creation. Metadata `frames` is the common recovery boundary: metadata is published only after every selected WAV's header and audio have synced. A power cut between individual WAV header updates can leave differing visible header lengths; recover them using the last committed metadata, not by choosing the longest file.
6. The default logical backlog limit is ten seconds, independently of the five-second audio RAM buffer. Crossing it reports `state:error` with `USB drive too slow: audio backlog exceeded limit`, stops accepting the take's timeline and cancels queued/future audio writes. The writer checkpoints only completed common frames and discards the remaining backlog. Transient overflow within the limit retains exact silence insertion. Stop does not drain an ever-growing silence debt. A currently executing kernel write/fsync can still block on failing hardware; Python cannot cancel a kernel filesystem operation.

### Optional UUID pinning for T2

Add `--expected-uuid ABCD-1234` to the existing command when an installer-selected drive must be retained. UUID strings may contain only ASCII letters, digits and hyphens. The recorder follows `/dev/disk/by-uuid/<UUID>`, requires the result to be a block device, and compares its actual major/minor with the opened USB mount. This check runs on every take and each subsequent identity check. Missing UUID links, changed UUID devices and another USB volume mounted at the same path fail closed. Omitting the flag retains USB-only recording without a UUID requirement. No new HTTP option is introduced.

### Operator recovery contract

After a crash, interrupted checkpoint, disk-full error or lost mount:

1. Stop the recorder service. Restore the original USB volume and copy the take folder before modifying it. Do not restart recording into that take.
2. Use only the committed `take.json`. Ignore `.take.json.tmp`. Its `frames`, selected `channels` and segment `start_frame` values describe the last common durable boundary. Missing or invalid `take.json` means automatic recovery must stop; keep the folder for manual salvage. Files/segments absent from that metadata are uncommitted and must not be included in an aligned export.
3. To rewrite the listed WAV headers and truncate their tails to that boundary, run `python -m visualz.recorder.recover /mounted/usb/takes/TAKE`. This helper enforces the normal USB/mount checks, validates that every listed payload is long enough before modifying any header, and fsyncs each repaired WAV. It deliberately discards samples after the checkpoint. Re-running it is safe if interrupted. Unlisted later segments and temporary metadata remain untouched; exclude them from export.
4. After recovery, listed segments concatenate in metadata order to exactly `frames` frames per selected channel. Do not infer the shared boundary from an individual WAV header or live `written_frames`; live counters are not durability receipts. Free space or fix the drive's throughput before starting a new take. Capture failure requires a service restart.

Deterministic regressions cover real FD mount IDs with stacked mountinfo; same-inode/different-mount path overlays; expected UUID replacement/absence/non-block lookup; the capture-open barrier; shutdown with an active take/socket; reserve reached during and between blocks; partial multitrack ENOSPC; checkpoint interruption between header updates; ENOSPC during metadata write and replace; idempotent common-boundary recovery; and a writer held below capture throughput across repeated steps. No Pi access, merge, monitoring or child work occurred.

### Round 1 verified implementation head and output

**Verified implementation head:** `64558d13e6905d2948c1e9017bc10eccad851c2f`. The following commit updates only this return handoff; its exact final branch tip is in the implementation report and PR comment. The initial milestone verification above is historical.

```text
.venv/bin/ruff check .
All checks passed!
PYTHONPATH=/tmp/visualz-t6-playwright xvfb-run -a .venv/bin/python -m pytest
303 passed, 1 warning in 49.83s
VISUALZ_BOOKWORM_ALSA_DIR=/tmp/visualz-bookworm-review.nkbmUI/usr/lib/python3/dist-packages .venv/bin/pytest tests/recorder tests/audio/test_bookworm_compatibility.py -q
34 passed in 1.10s
.venv/bin/python -m visualz.recorder --help
passed; includes --expected-uuid
.venv/bin/python -m visualz.recorder.recover --help
passed
```

The warning remains pygame's existing pkg_resources deprecation. Bookworm verification used the actual extracted Debian 0.8.4 Python extension, not a mock. `orch-deslop` reviewed the owned diff and prose, kept the failure-handling guards needed by these regressions, and formatted owned Python files before the final full and Bookworm reruns. `git diff --check` passed. The branch still changes only T1's recorder package, recorder tests and task handoffs.

## Review round 2: recovery and shared transport

Acknowledged [review 6146137271](https://github.com/pepperhorn/visualz/pull/17#pullrequestreview-6146137271) and the lead's exact contract at `fa88b5ea243983044fe1e808042297fd2e5bb2d5:docs/handoffs/2026-12-02-0003-t1-t3-transport-and-recovery--lead-to-codex.md`. This round changes only recorder code/tests and this return; T3's files remain untouched.

- Recovery validates the take directory, committed metadata and every WAV against the authorized parent's kernel mount ID and `st_dev`. Metadata/WAVs must be regular files; nested mounts and file bind mounts are refused. All WAVs are opened and validated before any repair. The exact validated descriptors remain open and are used for header updates/truncation, so path replacement cannot redirect mutation. Recording creation/checkpointing also validates its take/artifact descriptors; temporary metadata is validated before truncation.
- Recovery validates the complete audio layout before mutation: object metadata, integer depth 16/24, integer sample rate 1–384000, integer frames 0–2^63−1, nonempty unique integer channel IDs 1–256, and consecutive segments numbered from 1 with strictly increasing integer offsets starting at zero and ending no later than declared frames. Adjacent offsets and the final frame count define all segment lengths; each payload must fit the recorder's 1,000,000,000-byte limit and the actual file. A final empty segment is allowed, including an initially empty take. Preflight refusal for invalid layout, undersized audio or an unauthorized descriptor leaves every WAV unchanged. Missing/invalid metadata still requires manual salvage.
- A shared header helper completes positive short positional writes while advancing offsets. Zero/negative progress or an OS error fails the checkpoint/repair. Checkpoint metadata is not published until all full headers are synced. Recovery truncates a WAV only after its complete header write. An I/O failure during repair can leave some headers patched; the committed metadata remains authoritative and the command can be rerun. This does not claim filesystem-wide atomic repair across multiple files.
- Full status snapshots now include positive integer `sequence`, generated under the state lock on every snapshot build. The sequence increases across HTTP, WS, callers, and takes until service restart. Clients compare it only within a connection generation and reset their baseline on reconnect; socket arrival order is not freshness evidence.
- Pause/Resume/Stop optionally accept `expected_take`. The equality check and transition share the state lock; Stop also holds the operation lock that serializes Record/Stop. A stale take returns HTTP 409 with a readable JSON `error` before changing transport state or enqueueing work. Legacy empty-body/`{}` clients still work. Record does not accept this option. All routes and existing CLI flags, including UUID pinning, remain unchanged.

New regressions cover descriptor mount/device/type refusal with no WAV mutation; retaining the same validated FDs through path replacement; invalid depths, rates, frames, channels and segment layouts; valid segmented recovery; short/no-progress/failed header writes; partial progress followed by no progress; increasing sequences across concurrent callers/takes; and shared GET/POST/WS ordering with stale Pause/Resume/Stop rejection and legacy transport success. Earlier USB, low-space, interruption, backlog, capture barrier and shutdown regressions still run.

### Round 2 verified implementation head and output

**Verified implementation head:** `cbcc506e27483ce1799c769ee0994b536af7df28`. The next commit updates only this return; the final branch head is reported on the PR and in the implementation response.

```text
.venv/bin/ruff check .
All checks passed!
PYTHONPATH=/tmp/visualz-t6-playwright xvfb-run -a .venv/bin/python -m pytest
339 passed, 1 warning in 53.49s
VISUALZ_BOOKWORM_ALSA_DIR=/tmp/visualz-bookworm-review.nkbmUI/usr/lib/python3/dist-packages .venv/bin/pytest tests/recorder tests/audio/test_bookworm_compatibility.py -q
70 passed in 1.39s
```

Both CLI help commands and `git diff --check` passed. The warning is the existing pygame/pkg_resources deprecation. Actual extracted Debian Bookworm 0.8.4 binding verification includes the original compatibility subprocess, not just a mocked adapter. `orch-deslop` reviewed the owned code/prose, replaced path reopening with retained descriptors, and formatted owned files before these final reruns. No Pi, deploy, merge, watch, sibling edits or child work occurred. Operator recovery still requires a stopped recorder and a copy of the take; preflight refusals cause no WAV changes, while an I/O failure after repair begins requires rerunning against the same committed checkpoint.

## Review round 3: stable take identity, atomic arming and aliases

Acknowledged [review 6146285323](https://github.com/pepperhorn/visualz/pull/17#pullrequestreview-6146285323) and the shared addendum at `e91f9f19493bba9564b02d165b95ee44e0846dc6:docs/handoffs/2026-12-02-0003-t1-t3-stable-take-id--lead-to-codex.md`. This section supersedes the earlier basename interpretation of `expected_take`; the canonical contract above is updated too.

- Every full GET/POST/WS snapshot now includes `take_id`: null before any successfully published take, then a fresh UUIDv4 string. `take` remains the friendly folder basename and may be reused after a folder is moved and the local timestamp repeats. `take_id` remains visible after Stop and changes only when a replacement is successfully published. The same ID is stored in the take's metadata.
- Guarded Pause/Resume/Stop requests use `{"expected_take":"<take_id UUID>"}`. Basenames are not accepted as substitute identities. An old ID returns HTTP 409 without affecting a replacement even when both takes have the identical display basename. Legacy empty bodies/`{}` remain supported. Routes, CLI and sequence semantics remain unchanged.
- The writer returns the prepared basename and UUID through its command result and does not publish new take state or clear the previous error. Record publishes basename, ID, selection, depth, counters, error and transport state in a single state-lock acquisition after arming succeeds. An internal failure revision detects new errors during arming without clearing a previous error early. Capture failure still fails Record and finalizes the prepared take; cleanup of an unpublished take cannot overwrite the previous take's written-frame counter.
- During arming, snapshots show the previous complete published take and error with newer sequences. A Stop based on that snapshot waits behind Record's operation lock, then rejects the old UUID after the new take is published. The new recording remains active. Meter telemetry may continue for the capture device independently of the take.
- Recovery requires single-link WAVs and distinct `(st_dev, st_ino)` identities for all targets during preflight. Segment aliases, channel aliases, hardlinks outside the take and repeated descriptors are refused before any WAV is modified. Make an independent copy for repair; an archive restored as hardlinks requires manual inspection/copying before automatic recovery. Previously tested mount/layout, short-write, interrupted-checkpoint and segmented-recovery behavior remains.

Deterministic tests freeze the local clock and cover both retaining and moving the old take folder, compare actual Recorder/aiohttp HTTP and WS snapshots, prove delayed old-ID Stop and basename controls are rejected, and verify the correct new-ID Stop succeeds. Two arming barriers (drive opening and completed preparation before publication) verify the old selection, eight recorded frames, error, name and UUID remain together. A waiting HTTP Stop then returns 409 after atomic publication. Recovery tests assert byte-for-byte preservation for hardlinked segments, channels, external links and duplicate descriptors with single-link files. No T3, install or other sibling files were edited.

### Round 3 verified implementation head and output

**Verified implementation head:** `ab2833d3a7b640335813d0d5efe8197295df9bfc`. The following commit updates only this return; the final pushed branch head is reported in the implementation response and PR comment.

```text
.venv/bin/ruff check .
All checks passed!
PYTHONPATH=/tmp/visualz-t6-playwright xvfb-run -a .venv/bin/python -m pytest
346 passed, 1 warning in 51.23s
VISUALZ_BOOKWORM_ALSA_DIR=/tmp/visualz-bookworm-review.nkbmUI/usr/lib/python3/dist-packages .venv/bin/pytest tests/recorder tests/audio/test_bookworm_compatibility.py -q
77 passed in 1.42s
```

Both CLI help commands and `git diff --check` passed. The single warning remains pygame's existing pkg_resources deprecation. The Bookworm path contains the actual extracted Debian 0.8.4 extension and exercises the compatibility subprocess. `orch-deslop` reviewed the owned diff/prose and formatting before the final full and Bookworm runs; no additional cleanup was needed. The actual aiohttp API and WS were compared with the real Recorder and a test-only mounted-drive adapter, without a fake transport service. Physical X32/XR18, USB removal and throughput tests remain pending. No Pi, merge, watch, sibling edits or child work occurred.
