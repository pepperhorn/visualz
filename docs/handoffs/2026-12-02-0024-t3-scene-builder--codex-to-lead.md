# Handoff: 0024-t3 — Scene Builder and Live recall (codex → lead)

- Date: 2026-12-02 · Type: return · Outcome: done
- Ledger: 0024 · [Spec](../specs/0024-scene-layers.md) · [Plan T3](../plans/0024-scene-layers.md)
- [Dispatch and acknowledgement](2026-12-02-0024-t3-scene-builder--lead-to-codex.md)
- [Cue contract](2026-12-02-0024-t1-scene-cue-contract--codex-to-lead.md) · [Renderer/preview contract](2026-12-02-0024-t2-scene-rendering--codex-to-lead.md)
- Branch: `orch/0024-t3-scene-builder`
- Worktree: `/home/t3box/.t3/worktrees/visualz/t3-f2f72284-8b6dcfdb3d5df578`
- Base: `9b07043`, includes renderer merge `d3594ef`; implementation commit `4e48568`.
- Port: 5443; no development server left running.
- PR: https://github.com/pepperhorn/visualz/pull/36; final response and PR body identify delivery head.
- Status: ready for independent exact-head review; release target is the PC build. No deployment, Pi, merge, watch or children.

## Goal and scope

Deliver the Scenes draft editor and Live recall over the existing atomic scene and composite preview contracts. Owned files: `web/index.html`, browser tests, the scene-generation and saved-scene preconditions in `visualz/state/__init__.py` and `visualz/server/__init__.py`, matching server tests, and this task's handoffs. No renderer, schema, dependencies, DMX, deployment or ledger changes.

## What changed and acceptance

Scenes opens an inline draft from a saved preset or **New scene from live**. Editing changes only the local draft. Save scene creates a preset; Update scene replaces it. Use current live values and New scene from live both copy settings/background/layers from one deep copy of the latest authoritative socket snapshot, excluding optimistic and protected projections, still requiring Save/Update. Closing or replacing an edited draft asks before discarding it. Unrelated broadcasts and reconnects retain the draft; page reload does not retain an unsaved draft. An explicit update replaces the complete preset only if it still matches the base token fetched when opening/reloading the draft. Conflicts preserve local edits and offer a confirmed reload; this is not a collaborative merge.

The builder includes generator/fixed-image/solid/legacy background selection, mode/look/palette/source settings, ordered back-to-front text/image/credits layers, independent visibility, add/remove and moves in both directions. Layers retain IDs when reordered. Template copies become independent local text/image layers and preserve the T1 legacy timing mapping. Text has multiline blocks, styling/variables, separate seven-choice entry and exit selectors and durations, stay/once/loop, hold and post-exit gap. Credits has multiline styled text, speed, once/loop and gap; images expose their positioning/size/margin/opacity. There is no fixed UI layer-count cap. Missing legacy background/layers remain absent until configured; explicit empty layers are distinct and persist as `[]`.

Composite preview POSTs `{scene: <draft>}` to T2 at a chosen elapsed time, including unsaved new scenes. It debounces 350 ms, allows one request in flight, coalesces later edits, retries 503 after 700 ms, and checks draft revision and connection epoch before publishing blobs. It revokes replaced/closed preview object URLs. Relevant theme/now-playing/asset/palette broadcasts invalidate preview. No preview request writes or recalls a scene. T2's neutral-audio/no-camera limits remain.

Live has a compact scene selector and explicit Recall button, including repeated recall of the same scene, with a live-override indicator. Choosing an option alone does not recall it. An explicit pending choice is bound to its selected scene content and survives remote recalls when that content is unchanged; the separate On air label follows the authoritative active scene. An observed removal or content change clears the choice and disables Recall until explicit reselection. Scenes also has per-preset Recall. Live changes do not update saved presets. Existing Blackout and overlay/slide actions bypass unrelated autosaves.

## Stale-write contract and decisions

HTTP PATCH `/api/state` and POST `/api/scenes/{id}/live` accept optional `If-Scene-Generation: <nonnegative decimal integer>`. Store compares it to `live_scene.generation` inside the transaction, before mutating the candidate. Mismatch returns the existing 400 JSON error shape with `Scene changed. Review the live controls and try again.` No state, cue generation or preset is changed. Invalid header syntax also returns 400. Omission preserves the old API contract, including old clients and existing WebSocket patch behavior.

POST `/api/scenes/{id}/live` now also accepts optional `If-Scene-Revision: <Scene-Revision token>`. Store checks this content token inside the same recall transaction as the cue-generation condition. Changed or deleted selected content returns 409 JSON with `Selected scene changed. Choose it again before recalling.` and commits no cue. Unfenced legacy recalls remain compatible, including 404 for an unknown ID. No state schema, migration or mandatory request body is added.

The browser captures the selected scene document and click-time generation, reads GET `/api/scenes/{id}` to get its saved revision, and compares that document to the selection before POST. A changed connection or newer pending choice cancels preparation. It then sends both optional conditions so replacement after preparation is rejected at commit, even if the browser has not seen any deletion snapshot. Explicit pending choice remains disabled after invalidation until a new selection; ordinary same-scene Recall is still supported.

The browser guards recall and live mode/look/source writes with the generation it acted on. Queued edits check connection epoch and cue generation before dispatch and after their preparatory read, then send the same generation precondition for commit-time protection. A typed Look field also remembers its initial generation/connection. Cue-owned settings are mode, modes, look, source_asset and picture_set; unrelated settings retain existing behavior. Recall is sent directly rather than waiting for the general autosave tail. This cue precondition remains separate from the saved-scene content condition below; the general queue is unchanged.

Saved-scene responses from POST `/api/scenes` and GET/PUT/PATCH `/api/scenes/{id}` add `Scene-Revision: <opaque content token>`, without changing the JSON body. The browser fetches the scene and token together when opening/reloading a saved scene. PUT `/api/scenes/{id}` accepts optional `If-Scene-Revision: <token>`. `Store.replace_scene` hashes and compares the current saved scene inside the transaction before replacing it. A changed or deleted scene returns 409 JSON with `Saved scene changed. Your draft was kept. Reload the saved scene before updating.` and commits nothing. The token is a SHA-256 of sorted JSON including all scene fields; clients treat it as opaque. Identical content yields the same token, including after a restart; this is a content condition rather than an incrementing persisted revision. No migration or schema change is needed. PUT without the header retains the legacy replacement contract. Other legacy write paths remain unfenced.

On 409, the browser preserves the entire draft and original token and shows a persistent conflict message and **Reload saved scene**. Reload fetches the current document/token, then confirms before discarding unsaved edits; cancel retains the draft. New edits to that reloaded base can be updated normally. Reload responses are checked against the committed draft revision, a separate revision for every local input event (including unblurred buffers), and the connection epoch before they can replace a draft. Input during a pending load invalidates it and preserves the focused text. Another reload requires confirmation before discarding committed or buffered edits. Each Edit/Reload attempt also has a request sequence: only the latest attempt can open a draft or surface a load error. Creating or closing a draft retires older requests. Response order cannot make an older attempt win, while the latest response still obeys input, connection and discard guards.

Cue-owned pending jobs and protected scopes carry their authored cue generation. On a different authoritative generation, only those superseded projections are retired. Already committed writes are not rolled back or replayed. A late acknowledgement cannot restore an old projection, mark the new cue as failed, or cancel array work authored for a newer cue. Other pending/protected resources and normal autosave dispatch remain intact. Both capture actions use the authoritative snapshot rather than this projected view.

The reusable-template picker retains an explicit pending ID and an immutable copy of its selected authoritative document. Unchanged broadcasts preserve the selection. Removal or changed content clears the selection to a visible removed/changed placeholder and disables Copy until reselection; this also detects replacements seen only in a coalesced broadcast or after reconnect. Copy validates against the current authoritative library and uses the selected document, so it cannot silently adopt different replacement content. Copies remain local independent scene layers. These are content-bound selections, not persisted incarnation IDs; identical content is equivalent when no deletion was observed.

Shared styled pickers capture their authored path/array baseline, cue generation and connection epoch when opened, using the same field-intent helper as ordinary input. Rerenders refresh choices/previews without reauthoring that intent. Live Palette and Look Source choices save normally on a stable cue/connection; a held choice across a cue or reconnect is rejected before dispatch. Existing preparatory-read and atomic generation fences still protect an already dispatched save.

Scene draft fields and pickers additionally carry a draft-instance identity. Accepted Edit/Reload and Close draft advance that identity independently of ordinary local draft edits and preview rerenders. A popup from a replaced draft closes even if reconciliation reuses its trigger at the same path, and the save closure rejects a mismatched instance as a second guard. Focus returns to visible navigation when the old context is replaced; if a trigger disappears, the existing visible fallback handles collapsed mobile navigation. Remote deletion of a saved preset leaves its independent inline draft and same-instance popup intact; Escape returns focus to the surviving trigger. None of these local choices persist or recall until explicit Save/Update or Recall.

Only the current WebSocket publishes live state. Recall HTTP responses are acknowledgements, and Save uses only its returned scene/token for its draft baseline; it does not fetch/publish a full HTTP state snapshot. Late recall/save responses cannot replace newer live state. Closed/replaced sockets are cleared/ignored, including delayed messages after reconnect. Existing protected-scope refresh reads retain their abort/invalidation checks and do not publish a full state snapshot.

Explicit Save/Update is independent of scene recall, so a running cue cannot autosave a draft into a preset. A save already dispatched may finish after disconnect; it is not automatically retried. The user must inspect the saved preset if a network response is lost.

## Verification

Commands:

```bash
.venv/bin/ruff check .
git diff --check
LIBGL_ALWAYS_SOFTWARE=1 xvfb-run -a .venv/bin/pytest -q tests/web/test_scene_builder.py tests/server/test_scene_cues.py
LIBGL_ALWAYS_SOFTWARE=1 xvfb-run -a .venv/bin/pytest -q
git diff --stat main...HEAD
```

Focused verification: **28 passed in 15.98s**. Covers phone/desktop overflow, explicit create/update, all layer types and timing controls, independent template copies, actual composite preview, empty/legacy persistence, repeated recall/override reporting, two-client delayed PATCH rejection, typed-before-cue rejection, preview response coalescing, local draft retention across reconnect, no queued Look dispatch after reconnect, and independent Blackout/slide transport. Server regressions exercise stale recall/PATCH and an intervening cue at the Store transaction boundary. Existing full-suite coverage includes legacy shows, backup round-trips and stage/preview rendering.

Final verification after cleanup on implementation commit `4e48568374b428fa79b679b1fc6156d9b02fc923`:

```text
.venv/bin/ruff check .
All checks passed!
git diff --check
passed
LIBGL_ALWAYS_SOFTWARE=1 xvfb-run -a .venv/bin/pytest -q
636 passed, 1 warning in 337.47s (0:05:37)
```

No skipped tests. Chromium and Xvfb ran; the warning is pygame's existing pkg_resources deprecation. The earlier in-progress run was interrupted after UI labels changed; an exploratory browser run used old autosave/dialog expectations, which are now updated to explicit Save and the inline builder. Those are not final qualification results.

## orch-deslop

Read the code diff, tests and return prose. Removed unrelated CSS/formatting changes and redundant Live-select click handler setup. Reused the generic field editor for draft controls and the existing Store transaction and T2 renderer instead of introducing parallel schemas, persistence or rendering. Ruff/diff and the full software-GL Chromium suite run after cleanup. No additional behavior was added during cleanup.

## Known gotchas, open questions and follow-ups

GBrain read: `projects/visualz-scene-cue-pr-30` and `projects/visualz-phone-layout-pr-22`. Only the lead writes GBrain. No open scope questions. The user changed the release target to the PC build when authorizing R3. Hardware stack-depth, actual PC GPU/performance and release deployment remain the lead's separately approved qualification work. This return claims host Chromium/Xvfb/software-GL verification only; no deployment or Pi work. Version 4 rollback still requires T1's full pre-upgrade data backup.

Lead next action: fresh independent review of the exact PR head. No watcher is registered.


## Review round 1

[Review 6161047816](https://github.com/pepperhorn/visualz/pull/36#pullrequestreview-6161047816) requested changes at `878008522e98326f889c32aa56e6ae656752b44a`. All three findings are addressed:

1. Pending target is retained independently of remote active-scene broadcasts, with a distinct On air label. The two-client test selects Intended while Current is live, recalls Remote on the other client, and verifies the first client's next Recall still sends Intended.
2. Recall and Save never publish HTTP live snapshots. Socket identity checks reject messages from a closed/replaced socket. Tests hold a real successful recall response across a newer two-client cue, repeat across reconnect and inject an obsolete socket frame, then verify mode/on-air status and a subsequent guarded recall. Save/read tests hold an HTTP state snapshot generated during a real save across another client's recall, with and without reconnect. Save completion does not wait for that state read, and late delivery cannot roll live state back.
3. The opt-in scene content token is checked at commit, preserving unfenced clients. Two clients open the same legacy preset; the first adds/saves a text layer, the second's name-only stale Update returns 409 without removing that layer. Its local name remains editable. Canceling Reload preserves edits; accepting Reload gets the saved layer/base token and a subsequent rename succeeds. Blackout remains enabled during the conflict. Server tests cover successful conditional PUT/new token, stale rejection, deletion, unchanged legacy bodies/PUT, and an intervening saved-scene change after request parsing but before the Store transaction.

Focused scene Chromium/API/protocol verification: `38 passed in 25.30s`. Production fixes are in `4656b29c8ea7c488c290189c0580a373f5cb9ba8`; the deterministic dialog test synchronization is in `721ede72e2c57c4ade84c92ed2cd73106b8dd033`. The intermediate full run passed 643 tests but exposed overlapping reload-dialog handlers in the new test. That test now awaits each actual dialog, its decision and the pending click's completion. Final full verification after orch-deslop on `721ede72e2c57c4ade84c92ed2cd73106b8dd033` (2026-12-03 UTC):

```text
.venv/bin/ruff check .
All checks passed!
git diff --check
passed
LIBGL_ALWAYS_SOFTWARE=1 xvfb-run -a .venv/bin/pytest -q
644 passed, 1 warning in 358.48s (0:05:58)
```

No skipped tests; real Chromium and software-GL stage/preview coverage ran. Only the existing pygame/pkg_resources deprecation warning. Delivery head includes this updated return; code/tests are unchanged after the verified commit. No general queue, renderer, schema, dependency, Pi, merge, watch or child work.

R1 orch-deslop reviewed the fix diff, tests, wire contract and PR prose. Removed the obsolete HTTP state publication paths rather than adding a second live-state ordering scheme. Kept the preset condition scene-only and reused the Store transaction; no general revision store or merge engine. Removed formatter changes outside the edited script. Ruff, diff and full software-GL Chromium/Xvfb run on the cleaned diff.


## Review round 2

[Review 6161390103](https://github.com/pepperhorn/visualz/pull/36#pullrequestreview-6161390103) requested changes at `430407ded81d26eb2d3fe4d32ca79e4c3e517302`. Addressed together as Scene Builder intent/state correctness in implementation commit `2a1aa5ec26e58b227e9680defafe42acf276c351`:

1. Superseded cue-generation projections are retired without clearing unrelated queued/protected edits. New scene from live and Use current live values share a capture helper that copies one authoritative socket snapshot. Two-client tests hold an already committed brightness PATCH response across a remote cue and exercise each capture action. The saved background, stack and all scene-owned settings match that cue, brightness stays at 1 rather than the superseded 0.4, and an unrelated queued band-name edit remains visible and eventually commits. Releasing the old success response cannot reintroduce the old Look.
2. A separate local-input revision invalidates an in-flight scene load even before text blurs into the draft model. The browser test starts from an unchanged text-layer draft, removes the saved layer remotely, gets 409, holds the real reload GET and types without blurring. Releasing the response retains the layer, text and focus with explicit retry feedback. Canceling the next discard confirmation retains the text; accepting a subsequent confirmation reloads the current empty stack. Draft replacement/close checks include buffered controls as well as committed edits.
3. Template selection is retained across broadcasts. A second-client Blackout cannot switch Title Card to another template. Deletion invalidates the choice and requires reselection, including after recreation under the same ID. Browser tests cover both unchanged selection and deletion/reselection and compare copied text content/block counts to the chosen template.

The earlier Save regression now holds the actual successful 201 POST response, rather than waiting for an incidental state GET. It tests delivery across a remote cue with and without reconnect, bounds request-start/hold waits, and confirms the final Recall by its real 200 response, expected generation header and resulting generation 2. R1 safeguards and independent show transport remain covered.

Focused real Chromium/API/protocol verification: `43 passed in 34.89s`. Final full software-GL Chromium/Xvfb verification after cleanup on implementation commit `2a1aa5ec26e58b227e9680defafe42acf276c351`:

```text
.venv/bin/ruff check .
All checks passed!
git diff --check
passed
LIBGL_ALWAYS_SOFTWARE=1 xvfb-run -a .venv/bin/pytest -q
649 passed, 1 warning in 339.94s (0:05:39)
```

No skips. Only the existing pygame/pkg_resources deprecation warning. The delivery head adds this return documentation without changing verified code/tests. Only web UI, its browser tests and this return changed in R2; no Store/API contract, schema, renderer, dependency, general queue refactor, Pi, merge, watch or children.

R2 orch-deslop reviewed code/tests and this prose. Shared the authoritative capture helper between both actions, removed the duplicate connection check and retained only scene-generation-specific projection retirement. Restored unrelated formatter changes. The full suite runs after cleanup on the committed code/test diff.


## Review round 3 — PC build target

The user authorized continuing after R3 and changed the release target to the PC build. [Review 6161598089](https://github.com/pepperhorn/visualz/pull/36#pullrequestreview-6161598089) requested changes at `016aba4f421642652d91649bf3c8e08571a4c425`. Implementation commit: `8d7903147fe0f58b39578be38b5f6360390e5a83`.

1. Pending Recall is invalidated on observed removal/content change. It is bound to the selected document and carries both the click-time cue generation and saved scene revision to the atomic recall boundary. Real Chromium tests cover observed removal, a final replacement-only snapshot, and a real Recall POST held while the selected ID is deleted/recreated with every intervening socket state suppressed. The stale POST returns 409 without incrementing generation or changing active scene; a fresh choice can recall the replacement. Server tests cover deletion/replacement, legacy recall compatibility, and replacement inserted between HTTP handling and Store transaction commit.
2. Pending Template Copy is bound to immutable selected content. It survives unchanged broadcasts but cannot adopt changed content under the same ID after a final coalesced snapshot or a disconnected deletion/recreation. The browser tests suppress intermediate state messages, reconnect to the final replacement, verify the visible invalidation and disabled Copy, and then explicitly reselect before the replacement text can be copied. No server template-copy endpoint or schema change was needed because draft copies are local and use the chosen document.
3. Edit/Reload now has a latest-request sequence separate from document/input revisions. Older successes and errors are ignored, and only the latest response can pass the existing guards and open the draft. Chromium tests hold real GETs for two different Edit choices or an older conflict Reload followed by a newer Edit, release them in both orders, and verify the newer target wins without a spurious “Draft changed” error. R1/R2 retain the connection, buffered input and discard-confirmation checks. New/Close draft actions retire outstanding loads.

The existing repeated-Recall assertion now waits for its actual successful POST response and generation 2 instead of asserting immediately after the click. Focused real Chromium/API/protocol: `54 passed in 48.70s`. The first full run passed 659 tests but `tests/render/test_five_modes.py::test_scope_reentry_drops_old_trails_and_resize_rebuilds_history` failed on its first draw with PyOpenGL `Attempt to retrieve context when no valid context` and an EGL software/hardware-device warning. This is an existing renderer test, outside the changed paths; a similar host-context failure was recorded during T2 qualification. An immediate isolated rerun under the identical software-GL/Xvfb command passed (`1 passed in 0.67s`). No implementation or test changes were made for it. Final unchanged full verification after orch-deslop on `8d7903147fe0f58b39578be38b5f6360390e5a83`:

```text
.venv/bin/ruff check .
All checks passed!
git diff --check
passed
LIBGL_ALWAYS_SOFTWARE=1 xvfb-run -a .venv/bin/pytest -q
660 passed, 1 warning in 359.54s (0:05:59)
```

No skips. Only the existing pygame/pkg_resources deprecation warning. The final delivery head adds this return documentation without changing verified code/tests. Owned changes: UI, scene recall Store/API precondition, corresponding server/browser tests and this return. No deployment, Pi, merge, watch or children.

R3 orch-deslop reviewed code/tests and prose. Reused the existing scene content token for recall rather than adding a schema/incarnation store, and retained only selected template content rather than copying whichever document now owns its ID. Kept load sequence separate from input revision. Removed unrelated formatter changes. Full verification runs after cleanup on the committed implementation.

## Review round 4 — document key order

[Review 6161948125](https://github.com/pepperhorn/visualz/pull/36#pullrequestreview-6161948125) confirmed the three R3 fixes. It found that equivalent JSON with reordered object keys could invalidate Recall or Copy.

The selection guards now compare JSON values structurally. Object key order is ignored, array order is preserved, and the server still checks scene revision at recall commit. Other UI equality and reconciliation paths are unchanged. A Chromium regression failed on the previous code and passed after the fix. It verifies both selections across a reordered WebSocket snapshot and sends a reordered GET response before a successful guarded Recall.

Ruff and diff checks passed. The focused browser/server run passed 53 tests. Full software-GL Chromium/Xvfb verification after cleanup passed all 661 tests, with one existing pygame deprecation warning. No host was changed.


## Current-main integration — shared preview pickers

[Review 6162177777](https://github.com/pepperhorn/visualz/pull/36#pullrequestreview-6162177777) identified runtime integration regressions at `01fc0ea7719abac7698a34c1da96cd7916e132a2`, after the lead merged current main (including the preview picker). The worktree was clean, fetched origin, and fast-forwarded only from the prior local head to that exact pushed branch before edits. No new integration merge was created by this fix round.

Implementation: `5558b9e9e6625ac5d98d82a8f94ce20f431f1ffd`. Own changes are limited to `web/index.html`, `tests/web/test_scene_builder.py`, `tests/web/test_preview_picker.py`, and this return.

1. Fixed the authored metadata mismatch: a shared field-intent helper records path/array baseline, scene generation and connection epoch for ordinary fields and styled pickers at input/open time. A continuously connected Live Palette or Look Source choice now sends a valid guarded PATCH. Holding either picker across a remote cue or reconnect rejects the old choice without a PATCH; reopening creates a valid new intent. A real Palette PATCH held before commit across another client's cue returns 400 from the atomic server fence. Existing array rebase, dispatch checks and server/API behavior are unchanged.
2. Bound shared pickers to the local scene draft instance. Replacing a draft by accepted Edit or Reload closes its Asset or Font picker and restores visible focus; a reused trigger cannot route an old choice into the new draft. A save-time instance check also covers stale callbacks. The regression matrix uses two real image-backed scenes and delayed real GETs for Edit/Reload, tests both Asset and Font, then verifies a new valid choice reaches a real unsaved composite PNG preview without persistence, and changes only its intended preset on explicit Update. No cue is fired.
3. Rewrote the retired scene-dialog test around the inline builder. Deleting the saved preset remotely keeps the independent draft and its current picker; Escape restores focus to its surviving trigger. Separate delayed-Edit coverage removes the actual Asset trigger by loading a generator background, closes the popup and restores focus to the visible More summary with mobile navigation collapsed. Existing legacy dialog focus tests remain intact.

Focused real Chromium results: 91 existing preview-picker/phone/browser/editor regression tests passed in 228.16s; 60 scene-builder and preview-picker tests passed in 122.82s (the runs overlap). These include the previously failing Live palette/Look source flows and the replaced focus test. New tests also cover fresh choice after stale rejection, atomic generation rejection, fonts and explicit preview/Update behavior.

The checkout filesystem showed approximately 27 GiB free and 69% free inodes; focused runs emitted no quota warnings. The first full run completed all test bodies successfully (`789 passed`) but produced nine renderer fixture teardown errors while Store flushed to `/tmp/pytest-of-t3box`: `OSError: [Errno 122] Disk quota exceeded`. `/tmp` is a separate quota-enabled tmpfs (`usrquota`), not the checkout filesystem. It showed 5.8 GiB used of 7.3 GiB, with free inodes; those figures do not establish remaining per-user quota. No application/test assertions were changed or weakened for these errors, and no shared files or caches were deleted.

Final qualification reruns the unchanged code with private `TMPDIR` and pytest `--basetemp` under `/home/t3box/visualz-picker-check.vQsOKt` on the filesystem with 27 GiB free. It uses the merged picker handoff's explicit software EGL recipe (`LIBGL_ALWAYS_SOFTWARE=1 PYOPENGL_PLATFORM=egl SDL_VIDEO_X11_FORCE_EGL=1`). Final qualification on unchanged implementation `5558b9e9e6625ac5d98d82a8f94ce20f431f1ffd`:

```text
.venv/bin/ruff check .
All checks passed!
git diff --check
passed
TMPDIR=/home/t3box/visualz-picker-check.vQsOKt LIBGL_ALWAYS_SOFTWARE=1 PYOPENGL_PLATFORM=egl SDL_VIDEO_X11_FORCE_EGL=1 xvfb-run -a .venv/bin/pytest -q --basetemp=/home/t3box/visualz-picker-check.vQsOKt/pytest
789 passed, 1 warning in 444.20s (0:07:24)
```

No skips, failed assertions, teardown errors or quota warnings in the private-directory run. Only the existing pygame/pkg_resources deprecation warning. The delivery head adds this return documentation without modifying the verified code/tests.

Integration orch-deslop: reviewed code, regression tests and return prose. Shared intent capture instead of duplicating incompatible picker metadata, and used a draft-instance counter separate from input and load revisions. Restored unrelated stylesheet formatting. Ruff/diff and full qualification run after cleanup on the committed code. No Store/schema/API/dependency changes, hardware/PC/Pi work, deployment, new merge, watch or children.
