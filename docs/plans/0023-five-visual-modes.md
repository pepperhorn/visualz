# Plan 0023 — Five visual modes

T1 is the renderer and test work. Own `visualz/render/` and `tests/render/` only, plus T1 handoffs. Keep new modes unlisted by default until T2; exercise them explicitly in stage tests. Preserve existing render behaviour, stable beat/motion state across frame rates, crossfades and silent input. Verify Ruff, real GL tests under Xvfb and the full suite.

T2 exposes the modes in the default and existing-settings catalog, and gives them distinct compact Live tiles. Depends on T1 and shared-file availability. Own the settings/catalog integration, Live tile styling and affected browser/state/schema tests. Keep existing active choices and auto-cycle lists; test old saved state and rollback implications. Independently review each exact head. Hardware qualification follows T2 on the Pi.
