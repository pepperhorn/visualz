import pytest

from visualz.schema import defaults
from visualz.schema import profiles


@pytest.mark.parametrize(
    "machine,expected",
    [("x86_64", "high"), ("AMD64", "high"), ("armv7l", "low"), ("aarch64", "low")],
)
def test_pre_gl_profile(monkeypatch, machine, expected):
    monkeypatch.setattr(profiles.platform, "machine", lambda: machine)
    assert profiles.host_profile() == expected


@pytest.mark.parametrize(
    "modes,expected",
    [
        (["1920x1080i", "1920x1080", "1280x720"], (1920, 1080)),
        (["1920x1080i", "1280x720"], (1280, 720)),
        (["3840x2160", "1600x900", "1024x768"], (1600, 900)),
        (["1920x1080i"], (1920, 1080)),
        (["bad", "0x0", "4096x2160"], (1920, 1080)),
    ],
)
def test_output_mode_names(modes, expected):
    assert profiles.output_size(modes) == expected


def test_auto_explicit_and_pi(monkeypatch):
    monkeypatch.setattr(profiles.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(profiles, "connector_modes", lambda: ["1920x1080i", "1600x900"])
    settings = defaults()["settings"]
    assert profiles.stage_size(settings) == (1600, 900)
    settings["stage"].update(width=1920, height=1080)
    assert profiles.stage_size(settings) == (1920, 1080)
    settings["stage"].update(width="auto", height=720)
    assert profiles.stage_size(settings) == (1600, 720)
    settings["stage"]["height"] = "auto"
    settings["hardware_profile"] = "low"
    assert profiles.stage_size(settings) == (1280, 720)
    settings["hardware_profile"] = "auto"
    assert profiles.stage_size(settings, "low") == (1280, 720)
    monkeypatch.setattr(profiles.platform, "machine", lambda: "aarch64")
    assert profiles.stage_size(settings) == (1280, 720)


def test_connector_discovery(monkeypatch, tmp_path):
    real_path = profiles.Path
    monkeypatch.setattr(profiles, "Path", lambda _: tmp_path)
    connector = tmp_path / "card1-HDMI-A-1"
    connector.mkdir()
    (connector / "status").write_text("connected\n")
    (connector / "modes").write_text("1920x1080i\n1920x1080\n")
    assert profiles.connector_modes() == ["1920x1080i", "1920x1080"]
    other = real_path(tmp_path / "card1-DP-1")
    other.mkdir()
    (other / "status").write_text("connected")
    (other / "modes").write_text("1280x720")
    assert profiles.connector_modes() == []
    (other / "status").write_text("disconnected")
    (connector / "modes").unlink()
    assert profiles.connector_modes() == []
