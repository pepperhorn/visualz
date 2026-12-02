# Handoff: 0003-t1 and 0003-t3 — Stable take identity and recovery (lead → Codex)

- **Date:** 2026-12-02
- **Type:** dispatch addendum
- **Ledger:** 0003 · **Plan:** [USB recording](../plans/0003-usb-recording.md)
- **Backend:** [PR #17](https://github.com/pepperhorn/visualz/pull/17), reviewed `56c6425`
- **Phone UI:** [PR #18](https://github.com/pepperhorn/visualz/pull/18), current `c362d53`

## Shared transport change

The [backend review](https://github.com/pepperhorn/visualz/pull/17#pullrequestreview-6146285323) demonstrated that a folder name can be reused if the prior folder is moved. Keep the existing human-readable folder names. Give each successfully published take an opaque, non-reusable `take_id`, using a fresh UUID. Every full snapshot includes `take_id` (null before a published take) alongside the existing display basename `take`. The recently completed take may still be shown. The `expected_take` JSON field in the draft API now carries the opaque ID, not the basename. Legacy empty-body callers remain supported. Mismatch still returns HTTP 409 without a state change. Sequence semantics and other fields/routes remain unchanged.

The phone page captures the ID when opening Stop, invalidates on ID or connection-generation change, and sends it on guarded Pause, Resume and Stop. The dialog caption still shows the friendly take name. Do not fall back to names or unconditional controls when a valid ID is absent.

## T1 — Backend

1. Publish basename, opaque ID, selection, counters, and transport state in one state-lock step after successful arming. Have the writer return the prepared basename without publishing any partial take state. Keep previous error and take visible until a replacement is successfully published, while retaining capture failure/finalization protection. Inject arming barriers and verify GET, WS and a waiting stale Stop cannot act on a half-published replacement.
2. Fix the repeated-basename case with the new `take_id` contract. Freeze/reuse the local timestamp, move the old take folder away, arm a replacement with the same basename and prove its ID differs and stale Stop returns HTTP 409 without affecting it. Preserve the current take folder naming convention.
3. During recovery preflight, reject aliased WAV descriptors before mutation. Compare descriptor device/inode and prevent rewriting a WAV with an unexpected hardlink. Tests must show byte-for-byte preservation on refusal and preserve valid segmented recovery. Mount and full-layout protections remain.

## T3 — Phone UI

Update the page and fake-service tests to use the shared contract without unrelated changes. In Chromium, replace a take with a different `take_id` but identical display basename while the confirmation is open. It must cancel. Verify the payload uses the ID, a delayed HTTP 409 leaves the replacement recording, and a snapshot with no usable ID cannot send an unguarded transport action. Preserve focus and sequence handling. Update the current PR; it needs a fresh exact-head review.

## Verification

Retain original ownership, run both original full suites, the real Bookworm binding tests for T1 and mobile browser scenarios for T3. Update each return handoff and push the same PR. No Pi, merge, monitoring or new child work. Lead reruns the combined transport test before hardware.
