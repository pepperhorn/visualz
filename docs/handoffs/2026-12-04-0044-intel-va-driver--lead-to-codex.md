# Handoff: 0044 — Install the Intel VA-API driver on x86 hosts (S32) (lead → codex)

- **Date:** 2026-12-04
- **Type:** quick (dependency change; human-approved: "S32 ok")
- **Ledger:** 0044 (suggestion S32)
- **Branch:** orch/0044-intel-va-driver · **Worktree:** created by T3
- **Base commit:** current main
- **Port:** none
- **Status:** open

## Goal
On videopc (Intel HD 530, Skylake, Ubuntu 26.04, amd64), live capture tries VAAPI H.264 decode first and fails:

```
[VAAPI] Failed to initialise VAAPI connection: -1 (unknown libva error)
```

That costs one restart before capture falls back to software decoding, which then uses about 55% CPU for ffmpeg.

Root cause: no VA driver is installed. `libva2` is present, but neither `intel-media-va-driver` nor `i965-va-driver` is. `deploy/install.sh:208–213` (`install_packages`) installs no VA driver. The `visualz` user is already in the `render` group, and `/dev/dri/renderD128` exists. Ubuntu offers `intel-media-va-driver` 26.1.2, which supports Gen9 Skylake and newer.

## Scope
- In `install_packages`, install `intel-media-va-driver` on amd64 only. Use `dpkg --print-architecture`; the same installer runs on the Raspberry Pi (arm64/armhf), where the package doesn't exist.
- `vainfo` (package `vainfo`) for qualification is optional. Your call; record it.
- Update the x86 qualification guide `docs/guides/x86-qualification.md` with a short line: the VA driver is installed by the installer, and how to check it with `vainfo --display drm --device /dev/dri/renderD128`.
- If the installer has tests that assert the package list, update them, and add a test for the amd64 versus arm branch.
- **Out:** changing capture's VAAPI or fallback logic.

## Files you own
- `deploy/install.sh`, in `install_packages` only
- `docs/guides/x86-qualification.md`, the VA line only
- installer tests under `tests/`, existing or new
- your own 0044 handoff files

## Acceptance criteria
- [ ] amd64 installs `intel-media-va-driver`. Other architectures don't try to.
- [ ] `bash -n deploy/install.sh` passes. `ruff check . && pytest` pass.

## Verify with
```bash
python3.11 -m venv .venv && .venv/bin/pip install -e '.[dev]'
bash -n deploy/install.sh && .venv/bin/ruff check . && .venv/bin/pytest
```
Keep scratch files in the worktree, not /tmp. **Deploy freeze:** videopc is away at a gig. The lead deploys and checks `video.decoder` on the hardware afterwards.

---
## Receiver ack

I will install `intel-media-va-driver` and `vainfo` only when `dpkg --print-architecture` reports amd64, document the DRM qualification command, and test amd64 versus arm64/armhf package selection. Capture and fallback logic stay out of scope. No open questions. Hardware qualification remains with the lead after the deploy freeze.

---
## Return (implementer → lead; write as …--codex-to-lead.md)
