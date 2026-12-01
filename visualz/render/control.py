"""Render-side clocks for mode cycling and gallery selection."""

import random


class Cycle:
    def __init__(self):
        self.config = None
        self.started = 0.0
        self.beats = 0
        self.previous_beat = False
        self.sequence = None

    def tick(self, config, now, beat, beat_sequence=None):
        key = repr(config)
        if key != self.config:
            self.config, self.started, self.beats = key, now, 0
        onset = beat and not self.previous_beat
        self.previous_beat = beat
        if beat_sequence is not None:
            onset = max(0, beat_sequence - self.sequence) if self.sequence is not None else 0
            self.sequence = beat_sequence
        self.beats += int(onset)
        ready = (
            now - self.started >= config["interval"]
            if config["trigger"] == "seconds"
            else self.beats >= config["interval"]
        )
        if config.get("enabled", True) and ready:
            self.started = now
            self.beats = max(0, self.beats - config["interval"])
            return True
        return False


def successor(items, current, shuffle=False, step=1):
    if shuffle and len(items) > 1:
        index = items.index(current) if current in items else -1
        return items[random.choice([i for i in range(len(items)) if i != index])]
    index = items.index(current) if current in items else -1
    return items[(index + step) % len(items)]
