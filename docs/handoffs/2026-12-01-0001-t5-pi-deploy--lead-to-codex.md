# Handoff: 0001-t5 — pi-deploy (lead → codex)

- **Date:** 2026-12-01
- **Type:** dispatch
- **Ledger:** 0001 · **Spec:** [0001](../specs/0001-audio-reactive-visuals.md) · **Plan:** [0001](../plans/0001-audio-reactive-visuals.md) (T5)
- **Branch:** orch/0001-t5-pi-deploy · **Worktree:** created by T3
- **PR:** pending
- **Base commit:** 67b08f9
- **Port:** 5215
- **Status:** closed (PR #8 merged; hardware acceptance tracked in ledger)

## Goal

Implement the Raspberry Pi OS Lite installer, service and setup guide. Verify off-device where possible and report remaining hardware checks. Do not install or change anything on videopi.

## Scope

- **In:** Plan T5, its task-specific acceptance criteria, and the dispatch acknowledgement and return documents.
- **Out:** Other plan tasks, mixer control, recording and live Pi deployment.
- **Files you own:** deploy/**, docs/guides/pi-setup.md
- **Do not touch:** Shared schemas or server contracts. Report missing seams in the return handoff.

## Acceptance criteria

- [ ] Meet the acceptance criteria and verification in plan T5, excluding hardware checks that require the physical Pi. Report any unverified criteria explicitly.
- [ ] Open a draft PR with test results and a committed return handoff.

## Verify with

Follow the plan task and run `.venv/bin/ruff check . && .venv/bin/pytest`.

## Known gotchas / decisions already made

T1 is merged. Read the [T1 return](2026-11-14-0001-t1-scaffold--codex-to-lead.md) for worker stubs, status fields and commands. The show Pi has no HDMI attached and intermittently reports undervoltage. Do not access it. Off-device work is unblocked, but the hardware smoke gate remains for T2 and deployment. No relevant project page found in GBrain search.

## Open questions

None. Report any needed changes outside your file ownership.

## Receiver ack

I will implement T5 in `deploy/**` and `docs/guides/pi-setup.md`: apt-only runtime installation, a non-root KMS/DRM boot service, separated Pi boot configuration, optional named Wi-Fi client setup, and hardware/setup troubleshooting. I will verify off-device, run orch-deslop, and open a draft PR with a committed return document. No access to videopi or live installation is in scope. AC17 and real audio/display/reboot checks remain hardware gates. GBrain search for visualz found no keyword matches; no relevant pages used. No open questions.
