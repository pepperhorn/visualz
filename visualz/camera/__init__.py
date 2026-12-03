"""Bounded UVC still worker. Photos live in memory unless explicitly saved."""

from collections import deque
from io import BytesIO
from pathlib import Path
from queue import Queue, Empty, Full
from threading import Event, Thread
import subprocess
import os
import fcntl
import struct
import time
from hashlib import sha256
from uuid import uuid4
from PIL import Image, ImageEnhance, ImageOps


def discover_devices(exclude=()):
    exclude = {os.path.realpath(path) for path in exclude}
    result = []
    for path in sorted(Path("/dev").glob("video*")):
        if os.path.realpath(path) in exclude:
            continue
        try:
            descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            try:
                capability = bytearray(104)
                fcntl.ioctl(descriptor, 0x80685600, capability)  # VIDIOC_QUERYCAP
                driver = capability[:16].split(b"\0")[0]
                caps, device_caps = struct.unpack_from("II", capability, 84)
                caps = device_caps if caps & 0x80000000 else caps
                if driver == b"uvcvideo" and caps & 1:
                    name = capability[16:48].split(b"\0")[0].decode(errors="replace")
                    result.append(dict(id=str(path), name=name))
            finally:
                os.close(descriptor)
        except OSError:
            continue
    return result


def image_key(set_id):
    return "camera-" + sha256(set_id.encode()).hexdigest()[:32]


class Worker:
    def __init__(self, store, capture_service=None):
        self.store, self.runtime = store, store.runtime
        self.capture_service = capture_service
        self._photos = {}
        self._devices = []
        self._jobs = Queue(32)
        self._stop = Event()
        self._thread = None
        self.runtime.register_command("camera", "snap", self.snap)
        self.runtime.register_command("camera", "delete_all", self.clear)
        self.runtime.publish_status("camera", dict(present=False, devices=[], latest=None))

    def start(self):
        if self._thread is None:
            self._thread = Thread(target=self._run, name="camera-stills", daemon=True)
            self._thread.start()

    def _enqueue(self, action, set_id):
        if set_id not in self.store.snapshot()["picture_sets"]:
            raise ValueError("Unknown picture set")
        try:
            self._jobs.put_nowait((action, set_id))
        except Full:
            raise ValueError("Camera queue is full") from None
        return {"queued": True}

    def snap(self, set_id):
        return self._enqueue("snap", set_id)

    def clear(self, set_id):
        return self._enqueue("clear", set_id)

    def latest(self, set_id):
        photos = self._photos.get(set_id, ())
        return photos[-1][1] if photos else None

    def photos(self, set_id):
        return tuple(self._photos.get(set_id, ()))

    def devices(self):
        return list(self._devices)

    def _capture(self, config):
        if self.capture_service is not None and (
            not config["device"]
            or os.path.realpath(config["device"]) == os.path.realpath(self.capture_service.device)
        ):
            image = self.capture_service.snapshot()
        else:
            device = config["device"] or (self._devices[0]["id"] if self._devices else None)
            if device is None:
                raise ValueError("No UVC camera available")
            command = [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-threads",
                "1",
                "-f",
                "v4l2",
                "-input_format",
                "mjpeg",
                "-video_size",
                "640x360",
                "-i",
                device,
                "-frames:v",
                "1",
                "-threads",
                "1",
                "-f",
                "image2pipe",
                "-vcodec",
                "mjpeg",
                "pipe:1",
            ]
            result = self._grab(command)
            if result.returncode:
                raise ValueError(result.stderr.decode(errors="replace")[-300:])
            with Image.open(BytesIO(result.stdout)) as source:
                image = source.convert("RGB")
        if config["mirror"]:
            image = ImageOps.mirror(image)
        image = image.rotate(-config["rotation"], expand=True)
        return ImageEnhance.Brightness(image).enhance(1 + config["brightness"])

    def _grab(self, command):
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
            deadline = time.monotonic() + 5
            try:
                while not self._stop.is_set():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise ValueError("Camera capture timed out")
                    try:
                        stdout, stderr = process.communicate(timeout=min(0.1, remaining))
                        return subprocess.CompletedProcess(
                            command, process.returncode, stdout, stderr
                        )
                    except subprocess.TimeoutExpired:
                        continue
                raise ValueError("Camera capture cancelled")
            finally:
                if process.poll() is None:
                    process.kill()
                process.communicate()

    def _job(self, function, *args):
        try:
            function(*args)
        except Exception as exc:
            self.runtime.publish_status("camera", {"error": str(exc)})

    def _delete(self, set_id):
        self._photos.pop(set_id, None)
        directory = self.store.data_dir / "camera" / set_id
        if directory.exists():
            for file in directory.glob("*.jpg"):
                file.unlink()
        self.runtime.publish_image(image_key(set_id), None)
        self.runtime.publish_status("camera", {"latest": None})

    def _take(self, set_id, config):
        image = self._capture(config)
        if self._stop.is_set():
            return
        key = uuid4().hex
        photos = deque(self._photos.get(set_id, ()))
        photos.append((key, image))
        while len(photos) > config["keep_count"]:
            photos.popleft()
        self._photos[set_id] = tuple(photos)
        content = BytesIO()
        image.save(content, "JPEG", quality=85)
        name = image_key(set_id)
        self.runtime.publish_image(name, content.getvalue(), "image/jpeg")
        self.runtime.publish_status("camera", {"latest": name, "error": None})
        directory = self.store.data_dir / "camera" / set_id
        if config["save"]:
            directory.mkdir(parents=True, exist_ok=True)
            temporary = directory / (key + ".tmp")
            try:
                with temporary.open("xb") as file:
                    file.write(content.getvalue())
                    file.flush()
                    os.fsync(file.fileno())
                temporary.replace(directory / (key + ".jpg"))
            finally:
                temporary.unlink(missing_ok=True)
        if directory.exists():
            keep = {key + ".jpg" for key, _ in photos} if config["save"] else set()
            for file in directory.glob("*.jpg"):
                if file.name not in keep:
                    file.unlink()

    def _restore(self, set_id, config):
        directory = self.store.data_dir / "camera" / set_id
        photos = []
        if config["save"] and directory.exists():
            files = sorted(directory.glob("*.jpg"), key=lambda p: p.stat().st_mtime_ns)
            for file in files[-config["keep_count"] :]:
                try:
                    with Image.open(file) as image:
                        photos.append((file.stem, image.convert("RGB")))
                except OSError:
                    continue
        self._photos[set_id] = tuple(photos)
        if photos:
            content = BytesIO()
            photos[-1][1].save(content, "JPEG")
            name = image_key(set_id)
            self.runtime.publish_image(name, content.getvalue(), "image/jpeg")
            self.runtime.publish_status("camera", {"latest": name})

    def _run(self):
        due, scanned = {}, -100.0
        while not self._stop.is_set():
            now = time.monotonic()
            if now - scanned > 5:
                if self.capture_service is None:
                    self._devices = discover_devices()
                else:
                    device = self.capture_service.device
                    self._devices = self.capture_service.devices() + discover_devices(
                        exclude={device}
                    )
                self.runtime.publish_status(
                    "camera", dict(present=bool(self._devices), devices=self._devices)
                )
                scanned = now
            try:
                action, set_id = self._jobs.get(timeout=0.1)
            except Empty:
                action, set_id = None, None
            sets = self.store.snapshot()["picture_sets"]
            for removed in set(self._photos) - set(sets):
                if self._stop.is_set():
                    return
                self._job(self._delete, removed)
            for key, picture_set in sets.items():
                if self._stop.is_set():
                    return
                if key not in self._photos:
                    self._job(self._restore, key, picture_set["camera"])
            if action == "clear":
                self._job(self._delete, set_id)
                due[set_id] = now + sets.get(set_id, {}).get("camera", {}).get("interval", 30)
            for key, picture_set in sets.items():
                if self._stop.is_set():
                    return
                config = picture_set["camera"]
                if (action == "snap" and key == set_id) or (
                    config["enabled"] and now >= due.get(key, 0)
                ):
                    due[key] = now + config["interval"]
                    self._job(self._take, key, config)

    def close(self):
        self._stop.set()
        if self._thread:
            self._thread.join()
