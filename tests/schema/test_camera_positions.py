import json

import pytest

from visualz.schema import defaults, validate
from visualz.schema.migrations import migrate, SCHEMA_VERSION
from visualz.state import Store


@pytest.mark.parametrize("version", [0, 1, 2, 3, 4])
def test_old_state_installs_six_camera_slots_without_changing_show(tmp_path, version):
    old = defaults()
    old["schema_version"] = version
    del old["settings"]["camera"]
    old["now_playing"]["song"] = "Preserved"
    (tmp_path / "state.json").write_text(json.dumps(old))
    store = Store(tmp_path)
    try:
        state = store.get()
        assert state["schema_version"] == SCHEMA_VERSION
        assert state["now_playing"]["song"] == "Preserved"
        camera = state["settings"]["camera"]
        assert len(camera["positions"]) == 6
        assert camera["version"] == 1
        assert camera["record_with_take"] is False
        assert migrate(state) == state
    finally:
        store.close()
    assert json.loads((tmp_path / "state.json.bak").read_text()) == old


def test_camera_schema_rejects_bad_slots_and_independent_defaults():
    state = defaults()
    state["settings"]["camera"]["positions"][0]["pan"] = 7200
    assert defaults()["settings"]["camera"]["positions"][0]["pan"] == 0
    state["settings"]["camera"]["positions"].pop()
    with pytest.raises(ValueError):
        validate("settings", state["settings"])


def test_positions_and_record_with_take_survive_restart(tmp_path):
    store = Store(tmp_path)
    positions = store.get()["settings"]["camera"]["positions"]
    positions[3].update(name="Singer", pan=3600, tilt=-7200, zoom=25)
    store.patch({"settings": {"camera": {"positions": positions, "record_with_take": True}}})
    store.close()
    store = Store(tmp_path)
    try:
        camera = store.get()["settings"]["camera"]
        assert camera["positions"][3] == positions[3]
        assert camera["record_with_take"] is True
    finally:
        store.close()
