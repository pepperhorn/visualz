# 0017-t1 phone layout split

- Date: 2026-12-02 · dispatch addendum · ledger 0017
- Branch: `orch/0017-t1-phone-live-look` · [PR #22](https://github.com/pepperhorn/visualz/pull/22)
- Prior head: `10ca310837124375b3aa1ca4a00897e3873451c7` · comparison release: `671b64b`
- [Spec](../specs/0017-phone-ui-mockup-alignment.md) · [plan](../plans/0017-phone-ui-mockup-alignment.md) · [original dispatch](2026-12-02-0017-t1-phone-live-look--lead-to-codex.md)

Keep the compact phone navigation, Live grid and real meter, Look controls, short-screen keyboard visibility and selected-mode focus. Keep deployed request and ordering behavior for existing actions. Remove the new shared ordering and capture changes. Keep existing Scenes recall and Save current scene in Scenes; omit new Look scene shortcuts if they cannot reuse existing behavior without introducing the dirty-input race. Document any move to the Scenes page in the UI and handoff. Do not change backend or hardware.

Own original T1 files. Retain layout/accessibility tests. Compare against the deployed request flows for offline mode, a held unrelated save, gallery source/advance, referenced asset deletion, Blackout and native backup. Scope tests to the behavior retained in this split, not new ordering semantics. Run Ruff, diff check, full Chromium/Xvfb, orch-deslop. Keep PR #22 as a draft on the same branch, update return handoff and report exact head. Separate scene-ordering work is deferred. No Pi access, merge, watch or child work.
