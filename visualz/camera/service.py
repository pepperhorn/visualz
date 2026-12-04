"""Stage camera commands, motion ownership and recorder take linking."""

import threading
import time
from queue import Empty, Full, Queue
from collections import deque
from uuid import uuid4

from visualz.state.runtime import CommandQueueFull


class CameraAPI:
    """Separate workers keep recording I/O independent of PTZ's hold deadline.

    Stage commands acknowledge worker submission. Completion/errors are published
    in camera_control status; capture metadata is published in video status.
    """

    def __init__(self, store, capture, ptz_factory=None, *, clock=time.monotonic):
        from visualz.camera.ptz import PTZController

        self.store, self.capture, self.clock = store, capture, clock
        self.ptz_factory = ptz_factory or PTZController
        self.motion_jobs, self.record_jobs = Queue(32), Queue(32)
        self.quit, self.release = threading.Event(), threading.Event()
        self.motion_lock = threading.Lock()
        self.recorder_lock = threading.Lock()
        self.recorder_messages = deque()
        self.epoch, self.deadline = 0, None
        self.ptz = None
        self.connections = set()
        self.hold_owner = None
        self.session, self.sequence, self.linked_take = None, 0, None
        self.link_enabled = False
        self.recorder_online = True
        self.interrupted_take = None
        self.take_start_at, self.take_stop_at = None, None
        self.enable_at = (self.clock() if store.snapshot()["settings"]["camera"]["record_with_take"]
                          else None)
        self.unsubscribe = store.subscribe(self._settings_changed)
        commands = {
            "absolute": self.absolute, "hold": self.hold, "stop_motion": self.stop_motion,
            "save_position": self.save_position, "rename_position": self.rename_position,
            "recall_position": self.recall_position,
            "start_recording": self.start_recording, "stop_recording": self.stop_recording,
        }
        for name, handler in commands.items():
            store.runtime.register_command("camera", name, handler)

    def _put(self, queue, job):
        try:
            queue.put_nowait(job)
        except Full as exc:
            raise CommandQueueFull("Camera worker queue is full; retry later") from exc
        return {"queued": True}

    def _motion(self, action, args):
        return self._put(self.motion_jobs, (self.epoch, action, args))

    def absolute(self, pan=None, tilt=None, zoom=None):
        return self._motion("absolute", dict(pan=pan, tilt=tilt, zoom=zoom))

    def connect(self):
        token = uuid4().hex
        with self.motion_lock:
            self.connections.add(token)
        return token

    def disconnect(self, token):
        with self.motion_lock:
            self.connections.discard(token)
            if self.hold_owner == token:
                self.deadline, self.hold_owner = None, None
                if self.ptz:
                    self.ptz.stop()

    def hold(self, pan=0, tilt=0, zoom=0, _received_at=None, _connection=None):
        received = self.clock() if _received_at is None else _received_at
        return self._motion("hold", dict(pan=pan, tilt=tilt, zoom=zoom,
                                          expires=received + 0.5, connection=_connection))

    def stop_motion(self):
        self.epoch += 1
        self.release.set()
        return {"queued": True}

    def save_position(self, slot):
        return self._motion("save", dict(slot=slot))

    def rename_position(self, slot, name):
        return self._motion("rename", dict(slot=slot, name=name))

    def recall_position(self, slot, duration=1.0):
        return self._motion("recall", dict(slot=slot, duration=duration))

    def start_recording(self):
        return self._put(self.record_jobs, "start")

    def stop_recording(self):
        return self._put(self.record_jobs, "stop")

    def _settings_changed(self, state):
        enabled = state["settings"]["camera"]["record_with_take"]
        with self.recorder_lock:
            if enabled and self.enable_at is None:
                self.enable_at = self.clock()
            elif not enabled:
                self.enable_at = None

    def recorder_connected(self):
        with self.recorder_lock:
            self.recorder_online = True

    def recorder_disconnected(self):
        # EOF follows received snapshots, including completed takes awaiting disk I/O.
        with self.recorder_lock:
            if (self.recorder_online and
                    (not self.recorder_messages or self.recorder_messages[-1][0] != "disconnect")):
                self.recorder_messages.append(("disconnect", None))
            self.recorder_online = False

    def recorder_status(self, status):
        with self.recorder_lock:
            if not self.recorder_online:
                return
            if (self.recorder_messages and self.recorder_messages[-1][0] == "status"
                    and self.recorder_messages[-1][1]["take_session"] == status["take_session"]):
                self.recorder_messages[-1] = ("status", status)
            elif len(self.recorder_messages) < 32:
                self.recorder_messages.append(("status", status))
            else:
                raise CommandQueueFull("Recorder input overflow; some take events were lost")

    def start(self):
        self.threads = [threading.Thread(target=work, daemon=True, name=name)
                        for work, name in ((self._motion_loop, "camera-control"),
                                           (self._record_loop, "camera-recording"),
                                           (self._watch_motion, "camera-deadman"))]
        self.capture.start()
        for thread in self.threads:
            thread.start()

    def _position(self, slot):
        if type(slot) is not int or not 0 <= slot < 6:
            raise ValueError("Position slot must be 0..5")
        return self.store.snapshot()["settings"]["camera"]["positions"][slot]

    def _select_controls(self, names, *, read=False, write=False):
        selected, skipped = [], {}
        for name in names:
            control = self.ptz.controls.get(name) if self.ptz else None
            reason = ("unavailable" if control is None else
                      "read-only" if write and not control.writable else
                      "write-only" if read and not control.readable else None)
            if reason:
                skipped[name] = reason
            else:
                selected.append(name)
        return selected, skipped

    def _report_skipped(self, skipped):
        self.store.runtime.publish_status("camera_control", {"skipped_axes": skipped})

    def _execute_motion(self, action, args):
        slot = args.get("slot")
        if action in ("save", "rename", "recall"):
            position = self._position(slot)
        if action == "rename":
            name = args["name"]
            if not isinstance(name, str) or len(name) > 80:
                raise ValueError("Position name must be a string of at most 80 characters")
        elif self.ptz is None or not self.ptz.has_ptz:
            raise ValueError("PTZ unavailable")
        controls = {"pan": "pan_absolute", "tilt": "tilt_absolute", "zoom": "zoom_absolute"}
        if action == "absolute":
            values = {control: args[key] for key, control in controls.items()
                      if args[key] is not None}
            if not values:
                raise ValueError("Supply pan, tilt or zoom")
            _, skipped = self._select_controls(values, write=True)
            self._report_skipped(skipped)
            if skipped:
                raise ValueError(f"Cannot set axes: {skipped}")
            self.ptz.set(**values)
            self.deadline, self.hold_owner = None, None
        elif action == "hold":
            owner = args["connection"]
            if owner is not None and owner not in self.connections:
                raise ValueError("Hold connection is closed")
            if self.clock() >= args["expires"]:
                self.ptz.stop()
                self.deadline, self.hold_owner = None, None
                raise ValueError("Hold expired; refresh the hold command")
            speeds = {"pan_speed": args["pan"], "tilt_speed": args["tilt"],
                      "zoom_continuous": args["zoom"]}
            selected, skipped = self._select_controls(speeds, write=True)
            self._report_skipped(skipped)
            requested = {name: reason for name, reason in skipped.items() if speeds[name]}
            if requested:
                raise ValueError(f"Cannot move axes: {requested}")
            speeds = {name: speeds[name] for name in selected}
            self.ptz.hold(**speeds)
            self.deadline = args["expires"]
            self.hold_owner = owner
        elif action == "recall":
            selected, skipped = self._select_controls(controls.values(), read=True, write=True)
            self._report_skipped(skipped)
            if not selected:
                raise ValueError("No readable, writable position axes for recall")
            self.ptz.glide({control: position[key] for key, control in controls.items()
                            if control in selected}, duration=args["duration"])
            self.deadline, self.hold_owner = None, None
        elif action in ("save", "rename"):
            if action == "save":
                selected, skipped = self._select_controls(controls.values(), read=True)
                self._report_skipped(skipped)
                if not selected:
                    raise ValueError("No readable position axes to save")
                values = {key: self.ptz.get(control) for key, control in controls.items()
                          if control in selected}
            else:
                values = {"name": args["name"]}

            def change(state):
                state["settings"]["camera"]["positions"][slot].update(values)

            self.store.transaction(change)

    def _publish_ptz(self):
        values = {}
        if self.ptz and not self.ptz.status()["closed"]:
            try:
                selected, _ = self._select_controls(self.ptz.controls, read=True)
                values = {name: self.ptz.get(name) for name in selected}
            except OSError:
                pass  # PTZController latches the device fault and stops motion.
        status = self.ptz.status() if self.ptz else {"ptz": False, "message": "PTZ unavailable"}
        if status.get("closed") or status.get("gone"):
            status["ptz"] = False
        for name, value in status.get("last_written", {}).items():
            if not self.ptz.controls[name].readable:
                values[name] = value
        self.store.runtime.publish_status("camera_control", {**status, "values": values})

    def _watch_motion(self):
        while not self.quit.wait(0.025):
            try:
                with self.motion_lock:
                    if self.release.is_set() or (self.deadline is not None
                                                 and self.clock() >= self.deadline):
                        self.release.clear()
                        self.deadline, self.hold_owner = None, None
                        if self.ptz:
                            self.ptz.stop()
            except (OSError, ValueError) as exc:
                self.store.runtime.publish_status("camera_control", {"command_error": str(exc)})

    def _motion_loop(self):
        retry_at, publish_at = 0, 0
        try:
            while not self.quit.is_set():
                try:
                    now = self.clock()
                    if (self.ptz is None or self.ptz.status()["gone"]) and now >= retry_at:
                        retry_at = now + 2
                        try:
                            self.ptz = self.ptz_factory(self.capture.device)
                            self.ptz.stop()
                            self._publish_ptz()
                        except OSError as exc:
                            self.store.runtime.publish_status("camera_control", {
                                "ptz": False, "error": str(exc), "values": {},
                            })
                    try:
                        epoch, action, args = self.motion_jobs.get(timeout=0.025)
                    except Empty:
                        action = None
                    if action:
                        if action in ("save", "rename"):
                            self._execute_motion(action, args)
                        else:
                            with self.motion_lock:
                                if epoch == self.epoch:
                                    self._execute_motion(action, args)
                        if epoch == self.epoch:
                            self.store.runtime.publish_status(
                                "camera_control", {"last_action": action, "command_error": None})
                    if now >= publish_at:
                        publish_at = now + 0.2
                        self._publish_ptz()
                except Exception as exc:
                    self.store.runtime.publish_status("camera_control", {
                        "command_error": str(exc),
                        **({"ptz": False} if self.ptz is None else {}),
                    })
                    self.quit.wait(0.025)
        finally:
            if self.ptz:
                try:
                    self.ptz.close()
                except OSError as exc:
                    self.store.runtime.publish_status("camera_control", {"command_error": str(exc)})

    def _linked_start(self, event):
        if self.linked_take == event["take_id"]:
            return
        if self.interrupted_take == event["take_id"]:
            raise ValueError("Recorder disconnected during this take; linked video was stopped")
        self.capture.start_recording(take_id=event["take_id"], start_at=event["start_at"],
                                     take_timestamp=event["take_timestamp"])
        self.linked_take = event["take_id"]
        self.take_start_at, self.take_stop_at = event["start_at"], None
        self.store.runtime.publish_status("video", {"command_error": None})

    def _recorder_update(self, status):
        with self.recorder_lock:
            boundary = self.enable_at
        events = status["take_events"]
        same_session = self.session == status["take_session"]
        if boundary is None:
            if self.linked_take:
                self.capture.stop_recording()
                self.linked_take = None
            self.link_enabled = False
            self.session = status["take_session"]
            self.sequence = max((e["sequence"] for e in events), default=0)
            return
        enabling = not self.link_enabled
        if not same_session:
            if self.linked_take:
                self.capture.stop_recording()
                self.linked_take = None
            self.sequence = events[0]["sequence"] - 1 if events else 0
        self.session, self.link_enabled = status["take_session"], True
        if same_session and events and events[0]["sequence"] > self.sequence + 1:
            if self.linked_take:
                self.capture.stop_recording()
                self.linked_take = None
            self.session = None
            raise ValueError("Recorder take events were lost; reconnect the take link")
        for event in events:
            if event["sequence"] <= self.sequence:
                continue
            self.sequence = event["sequence"]
            if event["action"] == "start" and event["start_at"] >= boundary:
                self._linked_start(event)
            elif event["action"] == "stop" and event["take_id"] == self.linked_take:
                self.take_stop_at = event.get("stop_at")
                self.capture.stop_recording(stop_at=self.take_stop_at)
                self.linked_take = None
        # An already-active take may predate enabling or our first connection.
        if (enabling or not same_session) and status["state"] in ("recording", "paused"):
            self._linked_start(dict(take_id=status["take_id"], start_at=status["take_start_at"],
                                    take_timestamp=status["take_timestamp"]))

    def _stop_disconnected(self):
        if self.linked_take:
            self.capture.stop_recording()
            self.interrupted_take, self.linked_take = self.linked_take, None
            self.store.runtime.publish_status("video", {
                "command_error": "Recorder disconnected; linked video stopped",
            })

    def _record_loop(self):
        while not self.quit.is_set():
            try:
                try:
                    action = self.record_jobs.get(timeout=0.1)
                except Empty:
                    action = None
                if action == "start":
                    self.capture.start_recording()
                    self.take_start_at, self.take_stop_at = None, None
                elif action == "stop":
                    self.capture.stop_recording()
                    self.linked_take = None
                if action:
                    self.store.runtime.publish_status("video", {"command_error": None})
                with self.recorder_lock:
                    messages = list(self.recorder_messages)
                    self.recorder_messages.clear()
                for kind, payload in messages:
                    try:
                        if kind == "status":
                            self._recorder_update(payload)
                        else:
                            self._stop_disconnected()
                    except Exception as exc:
                        self.store.runtime.publish_status("video", {"command_error": str(exc)})
                if self.linked_take and not self.store.snapshot()["settings"]["camera"]["record_with_take"]:
                    self.capture.stop_recording()
                    self.linked_take = None
                    self.link_enabled = False
            except Exception as exc:
                self.store.runtime.publish_status("video", {"command_error": str(exc)})
            self._publish_video()

    def _publish_video(self):
        try:
            status = self.capture.status()
            offset = status.get("take_offset_ms")
            verifying = status.get("recording", False) or status.get("finalizing", False)
            video_start = status.get("video_start_monotonic")
            video_end = status.get("video_end_monotonic")
            spans_take = (self.take_start_at is not None and self.take_stop_at is not None
                          and self.take_stop_at >= self.take_start_at
                          and video_start is not None and video_end is not None
                          and video_start <= self.take_start_at
                          and video_end + 1e-6 >= self.take_stop_at)
            status["take_start_at"], status["take_stop_at"] = self.take_start_at, self.take_stop_at
            status["take_covered"] = (spans_take and not verifying and not status.get("error")
                                      and status.get("video_packets", 0) > 0
                                      and status.get("first_video_frame_verified", False)
                                      and status.get("first_video_frame_monotonic") is not None
                                      and not status.get("pending", False)
                                      and offset is not None and offset >= 0
                                      and not status.get("preroll_fallback"))
            status["coverage_state"] = ("covered" if status["take_covered"] else
                                        "pending_verification" if verifying else "uncovered")
            coverage_error = None
            if self.take_start_at is not None and not status["take_covered"]:
                if not verifying:
                    coverage_error = (status.get("error") or status.get("video_span_error") or
                                      ("Audio take stop time is unknown" if self.take_stop_at is None else
                                       "Video does not span the whole audio take"))
                elif offset is None or offset < 0 or status.get("preroll_fallback"):
                    coverage_error = "Video pre-roll does not cover the audio take start"
            status["coverage_error"] = coverage_error
            status["linked_take"] = self.linked_take
            self.store.runtime.publish_status("video", status)
        except Exception as exc:
            self.store.runtime.publish_status("video", {"error": str(exc)})

    def close(self):
        self.unsubscribe()
        self.quit.set()
        for thread in self.threads:
            if thread.ident is not None:
                thread.join()
        self.capture.close()
