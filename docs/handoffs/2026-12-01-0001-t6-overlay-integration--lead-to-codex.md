# Handoff: 0001-t6 — Overlay integration (lead → Codex)

- **Date:** 2026-12-01
- **Type:** dispatch
- **Ledger:** 0001 · **Spec:** [0001](../specs/0001-audio-reactive-visuals.md) · **Plan:** [T6](../plans/0001-audio-reactive-visuals.md#t6--overlay-integration)
- **Branch:** orch/0001-t6-overlay-integration · **Worktree:** created by T3
- **PR:** pending
- **Base commit:** b4d4748
- **Port:** 5216 if running a server
- **Status:** closed (PR #11 merged)

## Goal

Wire the merged renderer and web controls together and make the overlay assets available in the installed wheel.

## Context you need

Read the [renderer return](2026-12-01-0001-t3-overlay--codex-to-lead.md), particularly its three explicitly deferred integration changes, and the [web controls return](2026-12-01-0001-t4-control-ui--codex-to-lead.md). GBrain outcome: `projects/visualz-overlays-pr-10`.

## Scope

- **In:** stage runtime, existing HTTP preview context, wheel package assets, regression tests.
- **Out:** public API changes, renderer redesign, T2, and accessing or deploying to videopi.
- **Files you own:** `visualz/__main__.py`, `visualz/server/__init__.py`, `pyproject.toml`, new T6 integration tests under `tests/overlay/`, and own handoff files.

## Acceptance criteria

- [ ] Overlay receives stage runtime and can draw the control address.
- [ ] HTTP preview uses current theme and Store data directory, exercising custom theme and uploaded assets in a real endpoint test.
- [ ] Built wheel contains actual fonts and notices plus example templates.
- [ ] No public-contract changes. Scope remains disjoint from T2.

## Verify with

```bash
.venv/bin/ruff check .
xvfb-run -a .venv/bin/pytest
```

Verify the built wheel archive and report the command and outcome.

## Open questions

None. Escalate any required shared-contract change rather than expanding scope.

## Receiver ack

Acknowledged by Codex, 2026-12-01. I will wire runtime into the stage overlay, pass a current state snapshot and Store data directory into HTTP previews, package bundled fonts/notices/examples, and add integration regressions only in owned files. I will verify under Xvfb and inspect a built wheel, then commit a return handoff and open a draft PR. No public-contract changes, T2 edits, Pi access, merge or watching. No open questions. GBrain pages read: projects/visualz-overlays-pr-10 and projects/visualz-web-controls-pr-9.
