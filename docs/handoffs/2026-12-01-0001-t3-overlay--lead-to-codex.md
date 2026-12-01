# Handoff: 0001-t3 — overlay (lead → codex)

- **Date:** 2026-12-01
- **Type:** dispatch
- **Ledger:** 0001 · **Spec:** [0001](../specs/0001-audio-reactive-visuals.md) · **Plan:** [0001](../plans/0001-audio-reactive-visuals.md) (T3)
- **Branch:** orch/0001-t3-overlay · **Worktree:** created by T3
- **PR:** pending
- **Base commit:** 67b08f9
- **Port:** 5213
- **Status:** closed (renderer PR #10 merged; integration tracked in ledger)

## Goal

Implement the overlay renderer, previews, example templates, fonts and boot control-address display from plan T3.

## Scope

- **In:** Plan T3, its task-specific acceptance criteria, and the dispatch acknowledgement and return documents.
- **Out:** Other plan tasks, mixer control, recording and live Pi deployment.
- **Files you own:** visualz/overlay/**, visualz/fonts/**, tests/overlay/**
- **Do not touch:** Shared schemas or server contracts. Report missing seams in the return handoff.

## Acceptance criteria

- [ ] Meet the acceptance criteria and verification in plan T3, excluding hardware checks that require the physical Pi. Report any unverified criteria explicitly.
- [ ] Open a draft PR with test results and a committed return handoff.

## Verify with

Follow the plan task and run `.venv/bin/ruff check . && .venv/bin/pytest`.

## Known gotchas / decisions already made

T1 is merged. Read the [T1 return](2026-11-14-0001-t1-scaffold--codex-to-lead.md) for worker stubs, status fields and commands. The show Pi has no HDMI attached and intermittently reports undervoltage. Do not access it. Off-device work is unblocked, but the hardware smoke gate remains for T2 and deployment. No relevant project page found in GBrain search.

## Open questions

None. Report any needed changes outside your file ownership.

## Receiver ack

Implement T3 within overlay, fonts and overlay tests: shared Pillow layout, cached GL elements, animations, loop logos, examples and licensed fonts. Keep shared contracts unchanged; report wiring gaps and hardware-only checks. No Pi access. GBrain search found no matching project pages.
