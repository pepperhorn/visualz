# Handoff: 0001-t4 — control UI (codex → lead)

- **Date:** 2026-12-01
- **Type:** return
- **Ledger:** 0001
- **Spec:** [0001](../specs/0001-audio-reactive-visuals.md)
- **Plan:** [0001 T4](../plans/0001-audio-reactive-visuals.md)
- **Dispatch:** [acknowledged handoff](2026-12-01-0001-t4-control-ui--lead-to-codex.md)
- **ADR:** [native renderer](../decisions/0002-native-renderer.md)
- **Branch:** orch/0001-t4-control-ui
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-bc037c47-b6b9e50cba85092a
- **Base commit:** dd408077f32a910a9935c6ff7cd2c61138c79b23
- **PR:** https://github.com/pepperhorn/visualz/pull/9 (draft)
- **Port:** 5214 (no persistent server left running)
- **Status:** closed (PR #9 merged; integration tracked in ledger)

## Goal

Replace the placeholder with a phone-friendly static control UI using the merged T1 contracts, verified off-device against its neutral workers.

## Context you need

The spec, plan, dispatch and ADR above are the source of scope. Read the [T1 return](2026-11-14-0001-t1-scaffold--codex-to-lead.md) for server and worker contracts. The show Pi was not accessed. GBrain search found no matching Visualz project page; no GBrain pages were used or written.

## Scope

- **In:** web/**, tests/web/**, dispatch acknowledgement and this return.
- **Out:** Other tasks, server/schema changes, mixer/recording, hardware access and deployment.
- **Files owned/changed:** web/index.html, tests/web/test_control.py, tests/web/test_browser.py, tests/web/test_review_regressions.py and the two task handoffs.

## Acceptance criteria

- [x] Control-side controls for AC1, AC3–AC13 and AC20–AC24 are implemented against T1 contracts.
- [x] Phone portrait layout, persistent blackout and slide controls, level meter, automatic reconnect, two-client synchronization.
- [x] Off-device tests exercise schema drafts, HTTP/WebSocket protocols and phone interactions.
- [x] Draft PR prepared with verification and committed handoff.
- [ ] Actual rendering, uploaded-font appearance, theme-resolved previews, hardware timing and physical-device behavior need T2/T3 integration and the Pi smoke gate.

## What changed

`web/index.html` is self-contained: CSS and vanilla module JavaScript, no CDN, dependency or build step. Existing packaging installs only this file, so no packaging changes are needed.

Sections are Live, Look, Audio, Overlays, Scenes, Assets and System. The UI provides all eight modes, auto-cycle, live variables, server-rendered overlay previews, overlay creation/editing/order/live/clear/import/export, scene saving and recall, picture-set editing and ordering, image/logo/clip/font uploads, per-clip playback settings, kaleido source selection, palette and theme editing, audio device and channel selection, camera settings/snap/delete/latest-photo display, output/profile controls and stage restart. Camera controls hide when no camera is reported. Rejected hand edits show file/error/kind/resolved and total counts, with the existing dismiss command.

Forms derive fields, choices, bounds and nested editors from `/api/schemas`. Optional text styles can be added individually. Colours support hex with alpha, theme tokens and a colour picker. Uploaded font assets are selectable separately from bundled font names. Unstructured mode parameter objects use JSON fields because T1 publishes no parameter schemas.

## Verify with

```bash
python3.11 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/ruff check . && .venv/bin/pytest
xvfb-run -a .venv/bin/pytest -q
```

Optional browser coverage needs `.venv/bin/pip install playwright` and `.venv/bin/playwright install chromium`; protocol-module coverage needs Node. Both were installed/available here. They are test tools only, not runtime requirements. Tests skip those optional portions when unavailable.

## Verification output

```text
$ .venv/bin/ruff check . && .venv/bin/pytest
All checks passed!
171 passed, 3 skipped

$ xvfb-run -a .venv/bin/pytest -q
174 passed, 1 warning
```

The three headless skips are the existing GL/smoke/process tests; all pass under Xvfb. The warning is pygame's upstream pkg_resources deprecation.

Chromium at 390×844 verified no horizontal overflow, mode/blackout/now-playing changes, full colour-depth selection, custom palette creation/use, overlay text editing, scene saving, real image upload and picture-set insertion, camera visibility from telemetry, two-client sync and reconnect. Node exercises unique command IDs, pending-versus-complete handling, readable errors, disconnect uncertainty, no command replay, exponential reconnect and HTTP patches. Server tests exercise the installed HTML route, schema retrieval, preview, scene recall and two clients using a camera command double.

Orch-deslop: removed an unused connection flag and a redundant browser test operation; formatted the code and tests and replaced fixed browser waits with response waits. Re-read the diff and prose, then re-ran verification.

## Decisions made

- HTTP mutations provide validation errors and acknowledgements. Unrelated live controls use the WebSocket baseline. Edited resources retain an authoritative read cache; broadcasts invalidate that cache and fresh reads reconcile it. Acknowledged writes remain projected until a guarded read incorporates them; telemetry drives meters and camera status; worker commands use WebSocket with UUID/random IDs. Reconnect fetches fresh state, and uncertain commands are not replayed.
- Settings apply on control change/blur and persist through the existing server. Fields save as leaf PATCHes. Per-client autosaves run in order against fresh state. Positional edits carry their authored array snapshot and reject changed layouts; failed array operations cancel dependent edits. Explicit dictionary-entry deletion uses a fresh document PUT because PATCH cannot remove keys. No offline replay queue is kept.
- Keep the page self-contained to preserve current installed-package behavior. Browser/node testing adds no package or deployment dependency.
- Existing schema names drive fields; bundled font choices follow the design mockup list. Actual font availability/rendering remains T3's responsibility.

## Open questions and out-of-scope issues

- T1's `render_preview(template, variables, size)` call in `visualz/server/__init__.py` supplies no theme or data directory. T3/lead should check how preview rendering resolves custom theme colours and uploaded image/font paths. This UI uses the existing endpoint and does not duplicate renderer layout. Current T1 previews are transparent placeholders.
- No physical Pi, HDMI/projector, USB audio/multichannel interface, webcam, actual shader transitions or real font/logo rendering was tested. No sub-100-ms stage latency claim is made from off-device tests.
- Settings dictionaries can be created/edited, but the existing recursive PATCH merge offers no key-deletion operation. The UI does not offer a misleading remove button for settings dictionary entries.

## Return

- **Outcome:** control-side implementation complete; ready for independent review and worker integration.
- **Commits:** dispatch acknowledgement 63c8d74; initial implementation and return 2ce0e08; PR metadata 49dcd02; review fixes and this updated handoff are committed together after verification.
- **Follow-ups:** review the draft PR; integrate with T2/T3 and verify preview context and real hardware criteria before deployment.
- **For GBrain (lead to promote):** packaged web assets currently include only index.html; keep static assets inline or update packaging when splitting files. The preview seam needs a source for theme and uploaded-asset context.


## Review round 1 fixes

[Review 6127081293](https://github.com/pepperhorn/visualz/pull/9#pullrequestreview-6127081293) covered head `49dcd02d5a6eccae8eb107925b32278ebe5aae69`. All five findings were T4 defects and have been addressed within web/** and tests/web/**:

1. Autosaves no longer spread captured sibling values into a full object. Inputs identify their state paths and send leaf patches. A per-client queue rebases each array operation on fresh state. Pending local values remain visible during broadcasts; focused inputs are reconciled in place, preserving the DOM node, draft value and focus. Failed saves show failure feedback instead of claiming success. A remotely deleted document closes its editor without replaying or resurrecting pending edits.
2. The modal has an accessible name from its heading. It includes keyboard-operable previous/next/clear/blackout controls, saving status and error/status messages. Show commands bypass held editor saves. The background footer remains available outside the modal.
3. Adding a nullable logo now passes its field context to the seed selector, so a store containing only an uploaded video logo works. Background, outline and shadow have explicit Unset actions that save JSON null.
4. Selecting a picture-set asset updates the asset path and dependent picture/clip type together in one array patch. Only image/clip assets offer the Media Library kaleido action; font and logo assets do not.
5. Preview URLs use a bounded content-hash token rather than encoded template contents. The token includes the template, now-playing values and theme and covers UTF-16 text. A saved template containing 1,600 accented characters fetches its preview with HTTP 200 and a URL under 200 characters.

New Chromium regressions hold the first HTTP write while making another edit in Band/Song, brightness/contrast and separate overlay text blocks. They assert persisted results, exact leaf patch bodies, retained focus/node identity across an unrelated broadcast, and preservation of a remote title change. They also exercise all four show controls by keyboard during the held save, a rejected save's in-dialog feedback, remote deletion during a save, real MP4 logo-only ingest, nullable text colours, preview invalidation/URL length and picture/clip selection. Font action eligibility uses metadata only; it does not claim font rasterization coverage.

Post-cleanup verification: Ruff clean; **162 passed, 3 existing display skips** headless; **165 passed, 1 upstream pygame warning** under Xvfb. Orch-deslop removed the stale full-object autosave callbacks and redundant class assignment/mutable binding, then the full verification was re-run. No server/schema files, Pi access, merge or PR watching.

T1/T3 preview context remains separate: the existing renderer call supplies no theme/data-directory argument, and T1 previews are transparent stubs. Fixing the T4 URL transport does not establish renderer parity. The server also has no revision/CAS contract: truly simultaneous writes by different clients to the same leaf or same array remain last-writer-wins; the queue addresses this client's overlapping operations and preserves unrelated fields.


## Review round 2 fixes

[Review 6127269104](https://github.com/pepperhorn/visualz/pull/9#pullrequestreview-6127269104) covered head `9f52969b35dc3234baad040c58ac0e498f64de9b`. All four findings are addressed in the T4-owned UI and tests, preserving the original regression coverage:

1. Autosave completion no longer fetches/applies a full HTTP snapshot. HTTP reads are used only to prepare writes; confirmed UI state comes only from the WebSocket. Blackout labels and toggle intent use confirmed state, so a late autosave read cannot rewind a newer blackout update or turn Restore into another enable request.
2. Array operations carry the full array snapshot they were authored against. The UI checks that layout when queueing and again against the server read before writing. Dirty controls retain their authored path/snapshot across broadcasts. A failed array operation cancels dependent queued operations on that array, restores confirmed rows and reports failure. A remote reorder during a dirty draft rejects the positional edit instead of writing to a different row; a fresh edit can then succeed.
3. Saved preview keys hash confirmed template/now-playing/theme state rather than optimistic edits. A held write therefore keeps the old valid preview URL; the confirmed socket update changes it after acceptance. A connection retry adds a bounded retry counter to the URL so an image that failed with unchanged content is fetched again.
4. Editor refresh dependencies now include assets, palette names, mode names and picture sets; device changes also invalidate the editor. Reconciliation preserves controls with actual input drafts, rather than every focused control. A clean focused field accepts remote updates immediately; blur clears draft context and reconciles the current state.

Four new Chromium tests cover a produced-but-held stale HTTP read with a newer blackout/Restore cycle; a rejected move followed by a queued edit and successful retry; a remote move while a row has a dirty draft; a renderer double showing blue before a held write and red after confirmation through the real preview endpoint; an aborted image request recovered after reconnect with identical content; a second client's upload appearing in an already-open logo selector; and clean focused Song updates. Existing tests still cover overlapping leaf saves, focus retention for dirty drafts, modal live controls, logo-only real ingest, null colours, media type selection and bounded Unicode URLs.

Post-cleanup verification:

```text
.venv/bin/ruff check . && .venv/bin/pytest
All checks passed!
166 passed, 3 skipped

xvfb-run -a .venv/bin/pytest -q
169 passed, 1 warning
```

The skips and warning remain the existing display checks and upstream pygame deprecation. Orch-deslop removed the obsolete full-snapshot completion read and redundant option-list assertion, reviewed the queue/draft/preview paths and prose, and re-ran verification. Only web/index.html, tests/web/test_review_regressions.py and this return handoff changed in this round.

T1/T3 renderer parity, uploaded-asset/theme context and Pi behavior remain separate integration work. The tests use a renderer double to verify revision transport and visible image refresh, not T3 layout. Client-side array guards cannot add atomic revision/CAS guarantees to the existing server; a truly simultaneous remote write between the guard read and PATCH remains a server-contract limitation. No Pi access, server/schema changes, merge or watching.


## Review round 3 fix: acknowledgement before socket confirmation

[Review 6127435367](https://github.com/pepperhorn/visualz/pull/9#pullrequestreview-6127435367) covered head `761181c161c0f8f06883bab5d988ff0384c90414`. Its remaining finding was a T4 race: HTTP success removed a projected edit before the corresponding socket snapshot arrived. That visibly restored old text and made a subsequent array draft use the wrong authored snapshot, despite the first write having succeeded.

Successful writes now become acknowledged entries in the projection instead of disappearing at HTTP completion. Saving status distinguishes writes still in flight from writes already acknowledged. The next edit is authored against the accepted values even while state broadcasts are delayed. Older socket snapshots cannot rewind a newer acknowledged value on that path. Matching socket snapshots observed after HTTP acknowledgement retire entries together, accounting for coalesced writes and overlapping parent/child updates. A pre-existing baseline cannot falsely confirm an edit that later reverts to that value. A newer acknowledged value on the same path replaces the older entry.

Scoped reconciliation reads only the paths owned by still-acknowledged entries from a fresh server response. It updates their projections, not the full live baseline. This lets a genuinely newer remote overwrite supersede an acknowledged local value even if its intermediate socket snapshot was coalesced. A socket-generation guard discards a reconciliation response if the stream advanced during the read. It cannot overwrite unrelated live controls such as blackout. Saved preview keys still use the socket-confirmed baseline.

The new Chromium regression holds state messages while real HTTP writes and telemetry continue. It verifies first-row HTTP success stays visible; a second row saves before either broadcast arrives; releasing the older snapshot does not rewind the second row; and releasing the remaining snapshots leaves both accepted values intact. It also checks logo creation followed by a corner change while broadcasts are held, a change/revert sequence whose intermediate snapshot must not rewind the reverted value, and a later remote overwrite becoming visible instead of being masked indefinitely. All earlier race, draft, preview, media and modal-control regressions remain.

Post-deslop verification:

```text
.venv/bin/ruff check . && .venv/bin/pytest
All checks passed!
167 passed, 3 skipped

xvfb-run -a .venv/bin/pytest -q
170 passed, 1 warning
```

Orch-deslop combined duplicate projection guards, removed a redundant acknowledgement check, cached a repeated parent lookup and reviewed the diff/prose before re-running verification. Only web/index.html, tests/web/test_review_regressions.py and this return handoff changed. The display skips, upstream pygame warning, T1/T3 renderer integration and server CAS limitations are unchanged. No Pi access, merge, watching or deployment.


## Review round 4 fix: repeated values do not establish order

[Review 6129612249](https://github.com/pepperhorn/visualz/pull/9#pullrequestreview-6129612249) covered head `50e817f6b70685f6953473505bbcebd37de083d7`. The prior acknowledgement retirement rule was unsound: matching values plus a client receive counter cannot distinguish an old A from a newer A in an A/B/A sequence. That retirement code and acknowledgement receive-version field are removed.

Edited resources now have a cache maintained for the page session. Overlay/scene/picture-set documents, now-playing, and edited settings sections use fresh authoritative reads. Blackout settings use exact field scopes so unrelated live controls remain socket-authoritative. An unversioned broadcast invalidates affected cached state; its values never overwrite that state directly, even when they match the latest save. The cache survives acknowledgement completion and subsequent broadcasts, so a later old B cannot replace the current A after an earlier matching A packet.

HTTP-acknowledged writes stay projected until a fresh read incorporates them into the cache. Read responses are accepted only if neither an invalidation nor a local mutation occurred during the request; otherwise another read is scheduled. These are request-generation guards, not inferred server revisions. They also prevent a read produced before the next row save from replacing that accepted edit. Saved previews use this confirmed view, excluding unacknowledged drafts. Fresh reads continue to expose legitimate remote edits, reorders and deletes. Earlier row-layout guards, dependent cancellation, focus handling, preview retry and media fixes remain.

The deterministic Chromium regression starts at A, saves B/A/B while holding each distinct state broadcast, releases the first B and then old A, and commits a valid second-row edit before releasing the final snapshots. It also holds a produced read from before that second-row save and checks that releasing it cannot rewind the row. The original reviewed head was tested temporarily and restored: the regression failed with `assert '{{band}}' == 'Repeated value'` after the second delayed snapshot. With the fix, it and all prior regressions pass.

Post-deslop verification:

```text
.venv/bin/ruff check . && .venv/bin/pytest
All checks passed!
168 passed, 3 skipped

xvfb-run -a .venv/bin/pytest -q
171 passed, 1 warning
```

Orch-deslop removed the invalid equality-based retirement path, named local counters as request generations, and extracted the shared broadcast-holding test helper before re-running verification. Only web/index.html, tests/web/test_review_regressions.py and this return handoff changed.

No API change is required for this fix. Its cost is additional coalesced GET /api/state reads after invalidations for edited resources. A future monotonic server revision could avoid those reads; that is an API change for the lead to plan separately. The existing server CAS limitation and T1/T3 renderer integration remain unchanged. No Pi access, merge or watching.


## Review round 5 fix: transient refresh failures recover autonomously

[Review 6129802024](https://github.com/pepperhorn/visualz/pull/9#pullrequestreview-6129802024) covered head `aee8099c707a2a7d51b168103207fa6c7b48dc50`. A failed reconciliation had left cached resources invalidated without scheduling another read, so a single 503 could hide a remote rename or deletion indefinitely.

The refresh scheduler now retains an explicit dirty flag and retries failed GETs without another broadcast or user action. Backoff starts at 250 ms, doubles through 500 ms / 1 s / 2 s / 4 s and caps at 5 s. Success stops retries, resets the delay and reports synchronization recovery. There is at most one refresh request and one retry timer. HTTP mutations are not replayed. All prior invalidation/mutation-generation guards still run before cache updates.

Refresh retries pause on disconnect, hidden pages and pagehide. Outstanding reads use an AbortController; suspended reads cannot apply results. Retry callbacks check their timer identity, so even a callback queued before cancellation cannot start an orphan read. Reconnect, visibility restoration and pageshow resume invalidated refreshes immediately. Protected cached values and acknowledged projections remain available during the interruption.

The deterministic rename/deletion regression protects an editor resource, causes exactly the first subsequent GET /api/state to return 503, and verifies automatic recovery with exactly one state broadcast and two read attempts. Both the modal and list update, or the deleted editor closes, while the socket stays connected. The reviewed head was temporarily served and restored: the rename case failed waiting for the new dialog title, reproducing the indefinite staleness.

A controlled-timer test exercises the backoff cap, success reset, pagehide cancellation, a deliberately fired canceled callback and pageshow recovery. It does not need real multi-second waits. All earlier ordering, stale-read, repeated-value, focus, preview, media and live-control regressions remain.

Post-deslop verification:

```text
.venv/bin/ruff check . && .venv/bin/pytest
All checks passed!
171 passed, 3 skipped

xvfb-run -a .venv/bin/pytest -q
174 passed, 1 warning
```

Orch-deslop flattened the aborted-read branch, renamed the running flag for the refresh scheduler and clarified retry feedback, then re-ran verification. Only web/index.html, tests/web/test_review_regressions.py and this return handoff changed. No API/dependency changes, Pi access, merge or watching.
