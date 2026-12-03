import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from visualz import gl


@pytest.fixture
def pygame_display(monkeypatch):
    monkeypatch.setattr(gl.os, "environ", gl.os.environ.copy())
    display = Mock()
    pygame = SimpleNamespace(
        display=display,
        mouse=Mock(),
        error=RuntimeError,
        GL_CONTEXT_PROFILE_MASK=1,
        GL_CONTEXT_PROFILE_ES=2,
        GL_CONTEXT_MAJOR_VERSION=3,
        GL_CONTEXT_MINOR_VERSION=4,
        GL_DOUBLEBUFFER=5,
        OPENGL=8,
        DOUBLEBUF=16,
        FULLSCREEN=32,
    )
    monkeypatch.setitem(sys.modules, "pygame", pygame)
    monkeypatch.setattr(gl, "api", Mock())
    monkeypatch.setattr(gl, "display_refresh", lambda _: 50)
    return display


@pytest.mark.parametrize("refused", [False, True])
def test_vsync_request_and_fallback(monkeypatch, pygame_display, refused):
    monkeypatch.setattr(gl, "host_profile", lambda: "high")
    display = pygame_display
    if refused:
        display.set_mode.side_effect = [RuntimeError("no vsync"), None]
    context = gl.Context((1920, 1080))
    assert display.set_mode.call_args_list[0].kwargs == {"vsync": 1}
    assert context.frame_period == 1 / 50
    if refused:
        assert display.set_mode.call_args_list[1].kwargs == {"vsync": 0}
    context.close()


@pytest.mark.parametrize("machine", ["armv7l", "aarch64"])
def test_pi_keeps_default_swap_interval_and_flip_only(monkeypatch, pygame_display, machine):
    monkeypatch.setattr("visualz.schema.profiles.platform.machine", lambda: machine)
    refresh, clock, sleep = Mock(), Mock(), Mock()
    monkeypatch.setattr(gl, "display_refresh", refresh)
    monkeypatch.setattr(gl.time, "monotonic", clock)
    monkeypatch.setattr(gl.time, "sleep", sleep)
    context = gl.Context((1280, 720))
    pygame_display.set_mode.assert_called_once_with((1280, 720), 8 | 16 | 32)
    context.swap()
    pygame_display.flip.assert_called_once_with()
    refresh.assert_not_called()
    clock.assert_not_called()
    sleep.assert_not_called()
    context.close()


@pytest.mark.parametrize("flip_duration", [0, 1 / 60, 0.1])
def test_pacing_includes_flip_time(monkeypatch, flip_duration):
    now = [100.0]
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        now[0] += seconds

    def flip():
        now[0] += flip_duration

    monkeypatch.setattr(gl.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(gl.time, "sleep", sleep)
    context = gl.Context.__new__(gl.Context)
    context.pygame = SimpleNamespace(display=SimpleNamespace(flip=flip))
    context.frame_period = 1 / 60
    context.last_swap = now[0]
    for _ in range(120):
        context.swap()
    assert now[0] - 100 >= 120 / 60 - 1e-9
    assert sum(sleeps) == pytest.approx(120 * max(0, 1 / 60 - flip_duration))


def test_refresh_uses_linked_sdl(monkeypatch):
    def get_mode(index, mode):
        assert index == 0
        mode._obj.refresh_rate = 50
        return 0

    function = Mock(side_effect=get_mode)
    loader = Mock(return_value=SimpleNamespace(SDL_GetCurrentDisplayMode=function))
    monkeypatch.setattr(gl.ctypes, "CDLL", loader)
    pygame = SimpleNamespace(base=SimpleNamespace(__file__="/pygame/base.so"))
    assert gl.display_refresh(pygame) == 50
    loader.assert_called_once_with("/pygame/base.so")
    function.return_value = -1
    function.side_effect = None
    assert gl.display_refresh(pygame) == 60
    loader.side_effect = OSError("unavailable")
    assert gl.display_refresh(pygame) == 60
