"""Stage camera commands, motion ownership and recorder take linking.

Recording has one owner at a time: a linked audio take or a manual recording.
Every input that can change recording ownership (recorder take events and EOF,
take-link toggles, manual commands and stage shutdown) is appended to one
ordered inbox and applied by the recording worker one item at a time. Capture
is observed before each item, so a camera fault settles the owner before any
later input is applied. Each take and each manual recording moves through the
transition tables below; terminal results are copied once and never change.
"""

import threading
import time
from collections import OrderedDict, deque
from copy import deepcopy
from dataclasses import dataclass
from queue import Empty, Full, Queue
from uuid import uuid4

from visualz.camera.ptz import HoldCancellation
from visualz.state.runtime import CommandQueueFull

# Take: armed -> starting -> recording -> stopping -> finalized | failed | interrupted.
# "failed" straight from armed: rejected before capture (manual video owns the camera,
# or the start event was lost). "failed" from recording: the camera ended the file.
# Leaving stopping: interrupted if the take was cut short (EOF, recorder restart, lost
# events, link disabled, shutdown), failed on a recording error, otherwise finalized.
TRANSITIONS = {
    "take": {
        "armed": {"starting", "failed"},
        "starting": {"recording", "failed"},
        "recording": {"stopping", "failed"},
        "stopping": {"finalized", "failed", "interrupted"},
    },
    "manual": {
        "starting": {"recording", "failed"},
        "recording": {"stopping", "failed"},
        "stopping": {"stopped", "failed"},
    },
}


@dataclass
class Recording:
    """One claim on the capture recording slot: a linked take or a manual recording."""

    kind: str
    state: str
    session: str | None = None
    take_id: str | None = None
    start_at: float | None = None
    take_timestamp: str | None = None
    stop_at: float | None = None
    stop_received: bool = False
    late: bool = False
    fault: str | None = None
    file: str | None = None
    result: dict | None = None

    @property
    def open(self):
        return self.state in TRANSITIONS[self.kind]

    def move(self, state):
        if state not in TRANSITIONS[self.kind].get(self.state, ()):
            raise RuntimeError(f"Illegal {self.kind} transition {self.state} -> {state}")
        self.state = state


def _recording_error(status):
    return status["recording_error"] if "recording_error" in status else status.get("error")


class CameraAPI:
    """Separate workers keep recording I/O independent of PTZ's hold deadline.

    Stage commands acknowledge worker submission. Completion/errors are published
    in camera_control status; capture metadata is published in video status.
    """

    def __init__(self, store, capture, ptz_factory=None, *, clock=time.monotonic):
        from visualz.camera.ptz import PTZController

        self.store, self.capture, self.clock = store, capture, clock
        self.ptz_factory = ptz_factory or PTZController
        self.motion_jobs = Queue(32)
        self.quit, self.release = threading.Event(), threading.Event()
        self.motion_lock = threading.Lock()
        self.epoch, self.deadline = 0, None
        self.ptz = None
        # Connection tokens use their own lock so WS setup/teardown never waits on device I/O.
        self.connection_lock = threading.Lock()
        self.connections, self.dropped = set(), set()
        self.connection_cancels = {}
        self.motion_wake = threading.Event()
        self.hold_owner = None
        self.threads = []
        # Receipt side, guarded by inbox_lock (no I/O under it).
        self.inbox_lock = threading.Lock()
        self.inbox = deque()
        self.pending_summaries = []
        # Manual commands can be refused; recorder events cannot be offered again once the
        # recorder exits, so they are only dropped past a large cap, and then counted.
        self.command_limit, self.event_limit = 32, 4096
        self.queued_commands = self.queued_events = 0
        self.wake = threading.Event()
        self.closing = False
        self.recorder_online = True
        self.rx_session, self.rx_sequence = None, 0
        self.resync = False
        enabled = store.snapshot()["settings"]["camera"]["record_with_take"]
        self.link_on = enabled
        # Worker side: only the recording worker (or close()) touches these.
        self.enable_at = self.clock() if enabled else None
        self.session = None
        self.takes = OrderedDict()
        self.take_history = 64  # Runtime outcomes kept for status; open takes stay.
        self.manual = None
        self.capture_owner = None
        self.lost_events = 0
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
        with self.connection_lock:
            self.connections.add(token)
            self.connection_cancels[token] = HoldCancellation()
        return token

    def disconnect(self, token):
        """Invalidate the token now; the dead-man thread stops its hold off the event loop."""
        with self.connection_lock:
            self.connections.discard(token)
            cancelled = self.connection_cancels.pop(token, None)
            if cancelled is not None:
                cancelled.set()
            self.dropped.add(token)
        self.motion_wake.set()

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

    # Receipt: turn every input into ordered inbox items. Never blocks on I/O.

    def _push(self, *item):
        self.inbox.append(item)
        self.wake.set()

    def _command(self, action):
        with self.inbox_lock:
            if self.closing:
                raise ValueError("Camera service is stopping")
            if self.queued_commands >= self.command_limit:
                raise CommandQueueFull("Camera worker queue is full; retry later")
            self.queued_commands += 1
            self._push("manual", action)
        return {"queued": True}

    def start_recording(self):
        return self._command("start")

    def stop_recording(self):
        return self._command("stop")

    def _settings_changed(self, state):
        enabled = state["settings"]["camera"]["record_with_take"]
        with self.inbox_lock:
            if self.closing or enabled == self.link_on:
                return
            self.link_on = enabled
            self.resync = self.resync or enabled
            self._push("link", enabled, self.clock())

    def recorder_connected(self):
        with self.inbox_lock:
            self.recorder_online = True

    def recorder_disconnected(self):
        with self.inbox_lock:
            if self.recorder_online and not self.closing:
                self._push("disconnect")
            self.recorder_online = False

    def recorder_status(self, status):
        """Queue each recorder event not yet received, exactly once and in order."""
        with self.inbox_lock:
            if self.closing or not self.recorder_online:
                return
            events = status["take_events"]
            if status["take_session"] != self.rx_session:
                self.rx_session = status["take_session"]
                self.pending_summaries.clear()
                self.rx_sequence = events[0]["sequence"] - 1 if events else 0
                self.resync = True
                self._push("session", self.rx_session)
            fresh = [event for event in events if event["sequence"] > self.rx_sequence]
            if fresh:
                stopped = {event["take_id"] for event in fresh if event["action"] == "stop"}
                for pending in self.pending_summaries:
                    opened = pending["open"]
                    # Later events can retire an open take across manual/link markers too.
                    if opened is not None and (opened["take_id"] in stopped
                                              or opened["take_id"] != fresh[0]["take_id"]):
                        pending["open"] = None
            missing = (max(0, fresh[0]["sequence"] - self.rx_sequence - 1) if fresh else 0)
            # A tail summary owns the overflow interval until events can be retained again.
            summary = self.inbox[-1][1] if self.inbox and self.inbox[-1][0] == "overflow" else None
            if missing:
                if summary is not None:
                    summary["lost"] += missing
                else:
                    self._push("gap", missing, "window")
                self.resync = True
            kept = fresh[:max(0, self.event_limit - self.queued_events)]
            for event in kept:
                self._push("event", dict(event))
            self.queued_events += len(kept)
            if kept:
                summary = None
            if fresh:
                self.rx_sequence = fresh[-1]["sequence"]
            if len(kept) < len(fresh):
                if summary is None:
                    summary = {"lost": 0, "open": None}
                    self.pending_summaries.append(summary)
                    self._push("overflow", summary)
                summary["lost"] += len(fresh) - len(kept)
                self.resync = True
            opened = (dict(take_id=status["take_id"], start_at=status["take_start_at"],
                           take_timestamp=status["take_timestamp"])
                      if status["state"] in ("recording", "paused") and status.get("take_id")
                      else None)
            if summary is not None:
                summary["open"] = opened
                self.resync = False
            elif self.resync:
                self.resync = False
                if opened:
                    self._push("open", opened)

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
            with self.connection_lock:
                closed = owner is not None and owner not in self.connections
                cancelled = self.connection_cancels.get(owner)
            if closed:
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
            cancellation = cancelled if cancelled is not None else HoldCancellation()
            self.ptz.hold(_guard=lambda: cancellation.claim(args["expires"], self.clock), **speeds)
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
        while not self.quit.is_set():
            self.motion_wake.wait(0.025)
            self.motion_wake.clear()
            try:
                with self.connection_lock:
                    dropped, self.dropped = self.dropped, set()
                with self.motion_lock:
                    if self.release.is_set() or self.hold_owner in dropped or (
                            self.deadline is not None and self.clock() >= self.deadline):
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

    # Recording worker: apply inbox items strictly in order, one at a time.

    def process_pending(self, limit=None):
        """Apply up to `limit` queued items; return True once shutdown was applied."""
        applied = 0
        while limit is None or applied < limit:
            with self.inbox_lock:
                if not self.inbox:
                    break
                item = self.inbox.popleft()
                if item[0] == "overflow":
                    self.pending_summaries = [pending for pending in self.pending_summaries
                                              if pending is not item[1]]
                elif item[0] == "event":
                    self.queued_events -= 1
                elif item[0] == "manual":
                    self.queued_commands -= 1
            applied += 1
            self._observe()
            try:
                self._apply(item)
            except Exception as exc:
                self._error(exc)
            if item[0] == "shutdown":
                return True
        self._observe()
        return False

    def _record_loop(self):
        while True:
            self.wake.wait(0.1)
            self.wake.clear()
            done = self.process_pending()
            self._publish_video()
            if done:
                return

    def _error(self, error):
        self.store.runtime.publish_status("video", {"command_error": None if error is None
                                                    else str(error)})

    def _observe(self):
        """Settle an owner whose file the capture service ended on its own (camera fault)."""
        owner = self.capture_owner
        if owner is None or owner.state != "recording":
            return
        try:
            live = self.capture.status()
        except Exception as exc:
            self._error(exc)
            return
        # A recording error latched before a later input wins, however long finalizing takes.
        owner.fault = owner.fault or _recording_error(live)
        if live.get("recording_finalized"):
            self._settle(owner, "failed", live,
                         owner.fault or "Video recording ended before it was stopped")

    def _apply(self, item):
        kind = item[0]
        if kind == "event":
            self._apply_event(item[1])
        elif kind == "overflow":
            self._apply(("gap", item[1]["lost"], "overflow"))
            if item[1]["open"] is not None:
                self._apply(("open", item[1]["open"]))
        elif kind == "open":
            if self.enable_at is not None and (self.session, item[1]["take_id"]) not in self.takes:
                self._begin_take(item[1], late=True)
        elif kind == "session":
            self._interrupt("Recorder restarted; linked video stopped")
            self.session = item[1]
        elif kind == "gap":
            self.lost_events += item[1]
            why = "camera inbox full" if item[2] == "overflow" else "recorder window rolled over"
            self._interrupt(f"{item[1]} recorder take events were lost ({why}); "
                            "linked video stopped", always=True)
        elif kind == "disconnect":
            self._interrupt("Recorder disconnected; linked video stopped")
        elif kind == "link":
            enabled, at = item[1], item[2]
            self.enable_at = at if enabled else None
            if not enabled:
                self._interrupt("Take link disabled; linked video stopped")
        elif kind == "manual":
            if item[1] == "start":
                self._manual_start()
            else:
                self._manual_stop()
            self._error(None)
        elif kind == "shutdown":
            self._interrupt("Stage shutdown; linked video stopped")
            if self.manual is not None and self.manual.state == "recording":
                self._manual_stop()

    def _apply_event(self, event):
        if self.enable_at is None:
            return  # Link off: the receipt cursor already moved past this event.
        take = self.takes.get((self.session, event["take_id"]))
        if event["action"] == "start":
            if take is None and event["start_at"] >= self.enable_at:
                self._begin_take(event)
            return
        if take is None:
            if event["start_at"] < self.enable_at:
                return  # Completed before the link was enabled.
            take = self._register(event)
            self._settle(take, "failed", {}, "Take start event was lost")
        take.stop_received = True
        if take.state == "recording":
            take.stop_at = event.get("stop_at")
            self._stop(take)

    def _register(self, info, *, late=False):
        take = Recording("take", "armed", session=self.session, take_id=info["take_id"],
                         start_at=info["start_at"], take_timestamp=info["take_timestamp"],
                         late=late)
        self.takes[self.session, take.take_id] = take
        while len(self.takes) > self.take_history:
            oldest = next((key for key, old in self.takes.items() if not old.open), None)
            if oldest is None:
                break
            del self.takes[oldest]
        return take

    def _begin_take(self, info, *, late=False):
        self._interrupt("A newer take started; linked video stopped")
        take = self._register(info, late=late)
        if self.manual is not None and self.manual.open:
            reason = f"Manual video recording is running; take {take.take_id} has no video"
            self._settle(take, "failed", {}, reason)
            raise ValueError(reason)
        take.move("starting")
        self._publish_video()
        try:
            started = self.capture.start_recording(
                take_id=take.take_id, start_at=take.start_at, take_timestamp=take.take_timestamp)
        except Exception as exc:
            self._settle(take, "failed", {"recording_error": str(exc)}, str(exc))
            raise
        take.file = (started or {}).get("file")
        take.move("recording")
        self.capture_owner = take
        self._error(None)

    def _interrupt(self, reason, *, always=False):
        take = self.capture_owner
        if take is not None and take.kind == "take" and take.state == "recording":
            self._stop(take, interrupted=reason)
            self._error(reason)
        elif always:
            self._error(reason)

    def _stop(self, owner, *, interrupted=None):
        """Stop capture for the owner and settle it from the finalized file."""
        owner.move("stopping")
        self._publish_video()
        try:
            if owner.kind == "take" and not interrupted:
                self.capture.stop_recording(stop_at=owner.stop_at)
            else:
                self.capture.stop_recording()
            status = self.capture.status()
            if status.get("recording") or status.get("finalizing"):
                error = _recording_error(status) or "Video recording did not finalize"
                status = {**status, "recording_error": error, "error": error}
        except Exception as exc:
            status = {"recording": False, "error": str(exc), "recording_error": str(exc)}
        error = _recording_error(status)
        if owner.fault:
            self._settle(owner, "failed", status, owner.fault)
        elif interrupted:
            self._settle(owner, "interrupted", status, interrupted)
        elif error:
            self._settle(owner, "failed", status, error)
        else:
            self._settle(owner, "finalized" if owner.kind == "take" else "stopped", status, None)

    def _settle(self, owner, state, status, reason):
        """Freeze a terminal result once; the transition table rejects any second settle."""
        owner.move(state)
        if self.capture_owner is owner:
            self.capture_owner = None
        status = deepcopy(status)
        if owner.kind == "manual":
            owner.result = dict(state=state, reason=reason, file=status.get("file", owner.file),
                                error=_recording_error(status),
                                **{key: status.get(key) for key in (
                                    "elapsed", "file_size", "video_packets")})
            return
        defaults = dict(recording=False, pending=False, finalizing=False, recording_finalized=False,
                        file=None, video_packets=0, first_video_frame_verified=False,
                        video_start_monotonic=None, video_end_monotonic=None,
                        last_video_frame_monotonic=None, first_video_frame_monotonic=None,
                        take_offset_ms=None)
        result = self._coverage_status({**defaults, **status}, owner.start_at, owner.stop_at)
        if state != "finalized":
            result.update(take_covered=False, coverage_state="uncovered",
                          coverage_error=reason or result["coverage_error"])
        result.update(take_id=owner.take_id, take_session=owner.session, take_phase=state,
                      take_error=reason, take_late=owner.late)
        owner.result = result

    def _manual_start(self):
        if self.manual is not None and self.manual.open:
            raise ValueError("Manual video recording is already running")
        take = self.capture_owner
        if take is not None:
            raise ValueError(f"Linked take {take.take_id} is recording video")
        manual = self.manual = Recording("manual", "starting")
        self._publish_video()
        try:
            started = self.capture.start_recording()
        except Exception as exc:
            self._settle(manual, "failed", {"recording_error": str(exc)}, str(exc))
            raise
        manual.file = (started or {}).get("file")
        manual.move("recording")
        self.capture_owner = manual

    def _manual_stop(self):
        if self.manual is None or self.manual.state != "recording":
            raise ValueError("No manual video recording is running")
        self._stop(self.manual)

    @staticmethod
    def _coverage_status(status, start_at, stop_at):
        status["error"] = status.get("recording_error", status.get("error"))
        offset = status.get("take_offset_ms")
        verifying = status.get("recording", False) or status.get("finalizing", False)
        video_start = status.get("video_start_monotonic")
        video_end = status.get("video_end_monotonic")
        spans_take = (start_at is not None and stop_at is not None
                      and stop_at >= start_at
                      and video_start is not None and video_end is not None
                      and video_start <= start_at
                      and video_end + 1e-6 >= stop_at)
        status["take_start_at"], status["take_stop_at"] = start_at, stop_at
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
        if start_at is not None and not status["take_covered"]:
            if not verifying:
                coverage_error = (status.get("error") or status.get("video_span_error") or
                                  ("Audio take stop time is unknown" if stop_at is None else
                                   "Video does not span the whole audio take"))
            elif offset is None or offset < 0 or status.get("preroll_fallback"):
                coverage_error = "Video pre-roll does not cover the audio take start"
        status["coverage_error"] = coverage_error
        return status

    def _take_view(self, take, live):
        if take is None:
            return None
        if take.result is not None:
            return deepcopy(take.result)
        if self.capture_owner is take:
            view = self._coverage_status(dict(live), take.start_at, take.stop_at)
        else:
            view = dict(take_start_at=take.start_at, take_stop_at=take.stop_at,
                        take_covered=False, coverage_state="pending_verification",
                        coverage_error=None)
        view.update(take_id=take.take_id, take_session=take.session, take_phase=take.state,
                    take_error=None, take_late=take.late)
        return view

    def _publish_video(self):
        """Top-level fields are live capture truth; `take` and `manual` are per-owner."""
        try:
            live = self.capture.status()
            take = next(reversed(self.takes.values()), None)
            manual = self.manual
            status = dict(live)
            status["take"] = self._take_view(take, live)
            if manual is None or manual.result is not None:
                status["manual"] = deepcopy(manual and manual.result)
            else:
                status["manual"] = dict(state=manual.state, reason=None, file=manual.file, error=None)
            owner = self.capture_owner
            status["lost_events"] = self.lost_events
            status["linked_take"] = owner.take_id if owner is not None and owner.kind == "take" else None
            status["take_results"] = [
                {"session": t.session, "take_id": t.take_id, "phase": t.state,
                 "error": t.result["take_error"] or t.result["error"],
                 "take_covered": t.result["take_covered"], "file": t.result.get("file")}
                for t in [t for t in self.takes.values() if t.result is not None][-32:]
            ]
            self.store.runtime.publish_status("video", status)
        except Exception as exc:
            self._error(exc)

    def close(self):
        with self.inbox_lock:
            if not self.closing:
                self.closing = True
                self._push("shutdown")
        self.unsubscribe()
        self.quit.set()
        recording = next((t for t in self.threads if t.name == "camera-recording"), None)
        for thread in self.threads:
            if thread.ident is not None:
                thread.join()
        if recording is None or recording.ident is None:
            # Never started: drain here so accepted inputs are still applied once.
            self.process_pending()
            self._publish_video()
        self.capture.close()
