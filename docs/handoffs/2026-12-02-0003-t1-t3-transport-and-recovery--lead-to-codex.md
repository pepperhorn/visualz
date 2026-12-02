# Handoff: 0003-t1 and 0003-t3 — Recorder transport and recovery fixes (lead → Codex)

- **Date:** 2026-12-02
- **Type:** dispatch addendum
- **Ledger:** 0003 · **Plan:** [USB recording](../plans/0003-usb-recording.md)
- **Backend PR:** [#17](https://github.com/pepperhorn/visualz/pull/17) · reviewed `ae0871f`
- **Phone UI PR:** [#18](https://github.com/pepperhorn/visualz/pull/18) · reviewed `aa42e17`

## Goal

Fix the recovery and browser transport blockers on their existing branches so neither a restored take nor a second operator can mutate the wrong recording. No Pi access. Respect each task's original ownership.

## Shared transport contract

- Every full snapshot, including GET, successful POST and WS, has a positive integer `sequence`. Generate it in the recorder's state lock when the snapshot is built, strictly increasing for the life of that service instance. Existing fields and routes are unchanged. The page compares HTTP and WS snapshots only within its current connection generation, ignores lower sequence numbers, and resets its ordering baseline on reconnect. A WS arrival alone does not imply newer state.
- The page sends `{"expected_take": "<snapshot take basename>"}` on Pause, Resume and Stop. T1 accepts that optional field and checks equality under the same synchronization as the transition. Return HTTP 409 with a readable JSON `error` on a stale take, with no transition. Legacy empty bodies continue to work. Record does not use `expected_take`.
- Stop uses a nonblocking, accessible confirmation bound to that take. Cancel automatically if the take changes or fresh status is lost, and send only the captured take on confirmation. The server check closes any final browser-to-request race.

## T1 — Backend and recovery

Use the existing [T1 dispatch](2026-12-02-0003-t1-recorder-service--lead-to-codex.md) and [round-two review](https://github.com/pepperhorn/visualz/pull/17#pullrequestreview-6146137271).

1. Validate the mount ID and device of the opened take directory, committed metadata and every listed WAV against the authorized USB descriptor. A descendant mount or file bind mount can bypass path and no-follow guards alone. Validate the exact regular-file descriptors that will be modified; no outside-USB modifications.
2. Validate the whole checkpoint before mutation: supported bit depth, proper rate/frame bounds, unique positive channel IDs, and a valid consecutive segment sequence whose offsets begin at zero and cover the declared frames. Invalid metadata must leave every WAV unchanged.
3. Complete positive short positional header writes in checkpointing and recovery, advancing offsets until the full header is written. A no-progress or failed write does not publish the new boundary or report success. Add fault-injection regressions.
4. Implement the shared transport additions above and test a stale expected take, snapshot ordering, and original clients without the optional field. Keep existing CLI and storage safety regressions.

## T3 — Phone UI

Use the [T3 dispatch](2026-12-02-0003-t3-recorder-ui--lead-to-codex.md) and [PR #18 review](https://github.com/pepperhorn/visualz/pull/18).

1. Implement the shared transport behavior above. Cover two-client replacement while Stop is open, an old idle WS packet arriving around successful Record, the already covered delayed HTTP success, and reconnection. Test the server-rejection experience via the fake.
2. Put the error reason or direct access to it in the sticky transport. When at USB 32 on a phone, an operator should see why recording stopped. Only update announcement text when it changes. Keep fast telemetry out of state/alert live regions.
3. Rename the UI test module to a unique name (e.g. `test_recorder_phone.py`). In the combined checkout, the two `test_recorder.py` modules cause collection to fail under default pytest import mode.

## Verification

Rerun each task's original verification and orch-deslop. T1 also reruns the actual Bookworm binding tests. Update return handoffs, push same PRs, and report exact heads. The lead will rerun the combined real-service browser smoke and regular full test command after these fixes.
