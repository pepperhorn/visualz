"""An image response reads capture identity and bytes from the same publication."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError
from types import SimpleNamespace

import pytest

from visualz.state import runtime as runtime_module
from visualz.state.runtime import Runtime


def test_monotonic_capture_age_and_snapshot_immutable(monkeypatch):
    clock = SimpleNamespace(wall=1000, monotonic=200)
    monkeypatch.setattr(runtime_module, "time", SimpleNamespace(
        time=lambda: clock.wall, monotonic=lambda: clock.monotonic))
    runtime = Runtime()
    metadata = {"seq": 42, "captured_at": 940, "captured_monotonic": 140}
    runtime.publish_image("stage-mirror", b"old", metadata=metadata)
    snapshot = runtime.image_snapshot("stage-mirror")
    metadata["seq"] = 100
    assert snapshot.seq == 42
    assert snapshot.captured_monotonic == 140
    clock.wall += 10000
    clock.monotonic += 5
    assert clock.monotonic - snapshot.captured_monotonic == 65
    with pytest.raises(FrozenInstanceError):
        snapshot.seq = 100
    runtime.publish_image("stage-mirror", b"new", metadata={
        "seq": 43, "captured_at": clock.wall, "captured_monotonic": clock.monotonic,
    })
    assert snapshot.content == b"old"
    assert runtime.image("stage-mirror") == (b"new", "image/jpeg")


def test_snapshot_identity_stays_atomic_during_publication():
    runtime = Runtime()
    runtime.publish_image("stage-mirror", b"0", metadata={"seq": 0})

    def publish():
        for seq in range(1, 1000):
            runtime.publish_image("stage-mirror", str(seq).encode(), metadata={"seq": seq})

    with ThreadPoolExecutor() as pool:
        worker = pool.submit(publish)
        for _ in range(1000):
            snapshot = runtime.image_snapshot("stage-mirror")
            assert int(snapshot.content) == snapshot.seq
        worker.result()


def test_snapshot_renews_missing_demand_and_respects_retirement():
    runtime = Runtime()
    demand = runtime.track_image_demand("stage-mirror")
    assert runtime.image_snapshot("stage-mirror") is None
    assert demand.expires_at > 0
    runtime.publish_image("stage-mirror", b"frame", metadata={"seq": 1}, generation=demand)
    assert runtime.image_snapshot("stage-mirror").seq == 1
    demand.retiring = True
    assert runtime.image_snapshot("stage-mirror") is None
