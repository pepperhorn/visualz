"""Scene persistence, independent cue snapshots and legacy compatibility."""

from copy import deepcopy
import json

import pytest

from visualz.schema import defaults, validate
from visualz.schema.migrations import migrate
from visualz.state import Store


def scene(key="act", **fields):
    state = defaults()
    return dict(id=key, name=key, mode="liquid", modes={},
                look=state["settings"]["look"], **fields)


def text_layer():
    return dict(
        id="title", type="text", visible=True,
        texts=defaults()["overlays"]["lower-third"]["texts"], variables={},
        timing=dict(enter=dict(preset="slide-left", seconds=0.4),
                    exit=dict(preset="scale", seconds=0.8), playback="loop",
                    hold_seconds=3, gap_seconds=2),
    )


def test_atomic_cue_resets_and_live_edits_never_change_preset(tmp_path):
    store = Store(tmp_path, debounce=3600)
    try:
        saved = scene(background={"type": "solid", "colour": "#112233"}, layers=[text_layer()])
        store.patch({"scenes": {"act": saved}, "active_overlay": "title-card",
                     "settings": {"blackout": {"enabled": True}}})
        published = []
        store.subscribe(published.append)
        for generation in (1, 2):
            result = store.recall_scene("act")
            assert result["live_scene"]["generation"] == generation
            assert result["live_scene"]["layers"] == saved["layers"]
            assert result["active_overlay"] is None
            assert result["settings"]["blackout"]["enabled"]
        assert len(published) == 2
        frozen = store.snapshot()
        store.patch({"settings": {"look": {"brightness": 0.3}}, "live_scene": {"layers": []}})
        assert store.get()["scenes"]["act"] == saved
        assert len(frozen["live_scene"]["layers"]) == 1
        store.capture_scene("act")
        assert store.get()["scenes"]["act"]["layers"] == []
        assert store.get()["scenes"]["act"]["look"]["brightness"] == 0.3
        store.patch({"settings": {"look": {"brightness": 0.9}}})
        assert store.get()["scenes"]["act"]["look"]["brightness"] == 0.3
        expected = store.get()
    finally:
        store.close()
    store = Store(tmp_path)
    try:
        assert store.get() == expected
        assert not store.runtime.status()["stage"]["state_recovered"]
    finally:
        store.close()


def test_absent_stack_preserves_and_empty_stack_clears(tmp_path):
    store = Store(tmp_path)
    try:
        store.patch({"scenes": {"legacy": scene("legacy"), "empty": scene("empty", layers=[])},
                     "live_scene": {"layers": [text_layer()]}, "active_overlay": "title-card"})
        store.recall_scene("legacy")
        assert store.get()["active_overlay"] == "title-card"
        assert store.get()["live_scene"]["layers"] == [text_layer()]
        store.recall_scene("empty")
        assert store.get()["active_overlay"] is None
        assert store.get()["live_scene"]["layers"] == []
    finally:
        store.close()


def test_template_copies_have_stable_independent_ids(tmp_path):
    store = Store(tmp_path)
    try:
        store.patch({"scenes": {"act": scene(), "other": scene("other")}})
        store.copy_scene_template("act", "lower-third")
        store.copy_scene_template("other", "lower-third")
        first = deepcopy(store.get()["scenes"]["act"]["layers"])
        second = store.get()["scenes"]["other"]["layers"]
        assert first[0]["id"] != second[0]["id"]
        store.transaction(lambda s: s["overlays"].pop("lower-third"))
        store.recall_scene("act")
        store.patch({"live_scene": {"layers": []}})
        assert store.get()["scenes"]["act"]["layers"] == first
        before = store.get()
        with pytest.raises(KeyError):
            store.copy_scene_template("act", "missing")
        assert store.get() == before
    finally:
        store.close()


@pytest.mark.parametrize("change", [
    {"layers": [text_layer(), text_layer()]},
    {"background": {"type": "image", "asset": "assets/missing/image.png"}},
    {"layers": [dict(text_layer(), template_id="missing")]},
    {"layers": [dict(text_layer(), timing={})]},
    {"layers": [dict(text_layer(), visible=1)]},
])
def test_invalid_scene_transaction_rolls_back(tmp_path, change):
    store = Store(tmp_path)
    try:
        before = store.get()
        with pytest.raises(ValueError):
            store.patch({"scenes": {"act": scene(**change)}})
        assert store.get() == before
    finally:
        store.close()


@pytest.mark.parametrize("version", [0, 1, 2, 3])
def test_old_state_upgrade_adds_only_dormant_cue(tmp_path, version):
    old = defaults()
    old.pop("live_scene")
    old["schema_version"] = version
    old["scenes"]["act"] = scene()
    old["active_overlay"] = "title-card"
    (tmp_path / "state.json").write_text(json.dumps(old))
    expected = migrate(old)
    assert "layers" not in expected["scenes"]["act"]
    assert expected["live_scene"] == dict(generation=0, background=None, layers=None)
    store = Store(tmp_path)
    try:
        assert store.get() == expected
    finally:
        store.close()
    assert json.loads((tmp_path / "state.json.bak").read_text()) == old


@pytest.mark.parametrize("preset", ["none", "fade", "slide-left", "slide-right", "slide-up", "slide-down", "scale"])
def test_complete_timing_and_unbounded_stack(preset):
    layer = text_layer()
    layer["timing"]["enter"]["preset"] = preset
    layer["timing"]["exit"]["preset"] = preset
    validate("scene", scene(layers=[dict(layer, id=f"layer-{n}") for n in range(100)]))
    validate("scene", scene(layers=[dict(
        id="credits", type="credits", visible=False, text=layer["texts"][0],
        speed=40, playback="once", gap_seconds=0,
    )]))


def test_image_copy_order_visibility_and_font_references(tmp_path):
    store = Store(tmp_path)
    try:
        assets = {
            key: dict(id=key, path=f"assets/{key}/file.png", original=None,
                      kind=kind, name=key, warnings=[])
            for key, kind in (("logo", "image"), ("font", "font"))
        }
        template = defaults()["overlays"]["lower-third"]
        template["logo"] = dict(asset=assets["logo"]["path"], corner="top-left",
                                size=100, margin=10, opacity=0.8)
        template["texts"][0]["font_asset"] = assets["font"]["path"]
        store.patch({"assets": assets, "scenes": {"act": scene()},
                     "overlays": {"lower-third": template}})
        store.copy_scene_template("act", "lower-third")
        layers = store.get()["scenes"]["act"]["layers"]
        assert [layer["type"] for layer in layers] == ["image", "text"]
        layers.reverse()
        layers[0]["visible"] = False
        store.patch({"scenes": {"act": {"layers": layers}}})
        store.recall_scene("act")
        assert store.get()["live_scene"]["layers"] == layers
        before = store.get()
        with pytest.raises(ValueError, match="missing asset reference"):
            store.transaction(lambda state: state["assets"].pop("font"))
        assert store.get() == before
        with pytest.raises(ValueError, match="missing asset reference"):
            store.transaction(lambda state: state["assets"].pop("logo"))
        assert store.get() == before
    finally:
        store.close()


def test_asset_like_text_is_content_not_a_reference(tmp_path):
    store = Store(tmp_path)
    try:
        layer = text_layer()
        layer["texts"][0]["text"] = "assets/are/just/words"
        layer["variables"]["band"] = "assets/also-words"
        store.patch({"scenes": {"act": scene(layers=[layer])}})
        store.recall_scene("act")
        assert store.get()["live_scene"]["layers"] == [layer]
    finally:
        store.close()


@pytest.mark.parametrize("patch", [
    {"settings": {"look": {"dither": 1}}},
    {"settings": {"look": {"brightness": True}}},
    {"overlays": {"logo-bug": {"order": False}}},
    {"scenes": {"act": {"look": {"dither": 1}}}},
])
def test_adjacent_schema_type_changes_do_not_skip_validation(tmp_path, patch):
    store = Store(tmp_path, debounce=3600)
    try:
        store.patch({"scenes": {"act": scene()}})
        store.flush()
        before = store.get()
        with pytest.raises(ValueError):
            store.patch(patch)
        assert store.get() == before
    finally:
        store.close()
    reopened = Store(tmp_path)
    try:
        assert reopened.get() == before
        assert not reopened.runtime.status()["stage"]["state_recovered"]
    finally:
        reopened.close()


def test_valid_number_boolean_changes_persist_in_free_params(tmp_path):
    store = Store(tmp_path, debounce=3600)
    # Params deliberately allow both JSON types; both writes must reach disk.
    try:
        saved = scene()
        saved["modes"] = {"plasma": {"params": {"flag": True}, "quality": "auto"}}
        store.patch({"scenes": {"act": saved},
                     "settings": {"modes": {"plasma": {"params": {"flag": True}}}}})
        store.flush()
        store.patch({"scenes": {"act": {"modes": {"plasma": {"params": {"flag": 1}}}}},
                     "settings": {"modes": {"plasma": {"params": {"flag": 1}}}}})
        store.flush()
        state = json.loads((tmp_path / "state.json").read_text())
        projection = json.loads((tmp_path / "scenes/act.json").read_text())
        settings = json.loads((tmp_path / "settings.json").read_text())
        assert type(state["scenes"]["act"]["modes"]["plasma"]["params"]["flag"]) is int
        assert type(projection["modes"]["plasma"]["params"]["flag"]) is int
        assert type(settings["modes"]["plasma"]["params"]["flag"]) is int
    finally:
        store.close()
    reopened = Store(tmp_path)
    try:
        assert type(reopened.get()["scenes"]["act"]["modes"]["plasma"]["params"]["flag"]) is int
        assert not reopened.runtime.status()["stage"]["state_recovered"]
    finally:
        reopened.close()


@pytest.mark.parametrize("operation", ["reload", "flush"])
def test_type_only_invalid_hand_edit_is_quarantined(tmp_path, operation):
    store = Store(tmp_path, debounce=3600)
    try:
        store.patch({"scenes": {"act": scene(layers=[text_layer()])}})
        store.flush()
        before = store.get()["scenes"]["act"]
        invalid = deepcopy(before)
        invalid["layers"][0]["visible"] = 1
        path = tmp_path / "scenes/act.json"
        path.write_text(json.dumps(invalid))
        if operation == "reload":
            store.reload_documents()
            store._pending.join()
        else:
            store.patch({"scenes": {"another": scene("another")}})
            store.flush()
        assert store.get()["scenes"]["act"] == before
        rejected = tmp_path / "scenes/act.invalid.json"
        assert rejected.exists()
        assert type(json.loads(rejected.read_text())["layers"][0]["visible"]) is int
    finally:
        store.close()


@pytest.mark.parametrize("operation", ["reload", "flush"])
def test_valid_type_only_hand_edit_is_adopted(tmp_path, operation):
    store = Store(tmp_path, debounce=3600)
    try:
        saved = scene()
        saved["modes"] = {"plasma": {"params": {"flag": True}, "quality": "auto"}}
        store.patch({"scenes": {"act": saved}})
        store.flush()
        saved["modes"]["plasma"]["params"]["flag"] = 1
        (tmp_path / "scenes/act.json").write_text(json.dumps(saved))
        if operation == "reload":
            store.reload_documents()
            store._pending.join()
        else:
            store.patch({"scenes": {"another": scene("another")}})
            store.flush()
        assert type(store.get()["scenes"]["act"]["modes"]["plasma"]["params"]["flag"]) is int
    finally:
        store.close()
    reopened = Store(tmp_path)
    try:
        assert type(reopened.get()["scenes"]["act"]["modes"]["plasma"]["params"]["flag"]) is int
        assert not reopened.runtime.status()["stage"]["state_recovered"]
    finally:
        reopened.close()

def test_v3_deep_mode_params_survive_projection_and_flush(tmp_path):
    state = defaults()
    state["schema_version"] = 3
    del state["live_scene"]
    params = {"leaf": True}
    for _ in range(340):
        params = {"child": params}
    state["settings"]["modes"]["plasma"]["params"] = params
    (tmp_path / "state.json").write_text(json.dumps(state))
    (tmp_path / "scenes").mkdir()
    (tmp_path / "scenes/act.json").write_text(json.dumps(scene()))

    store = Store(tmp_path, debounce=3600)
    try:
        assert "act" in store.get()["scenes"]
        assert not store.runtime.status()["stage"]["state_recovered"]
        store.patch({"settings": {"blackout": {"enabled": True}}})
    finally:
        store.close()

    reopened = Store(tmp_path)
    try:
        saved = reopened.get()
        assert saved["settings"]["modes"]["plasma"]["params"] == params
        assert saved["settings"]["blackout"]["enabled"]
        assert "act" in saved["scenes"]
        assert not reopened.runtime.status()["stage"]["state_recovered"]
    finally:
        reopened.close()
