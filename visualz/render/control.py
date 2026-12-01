"""Render-side clocks for mode cycling and gallery selection."""

import random


class Cycle:
    def __init__(self):
        self.config = None
        self.started = 0.0
        self.beats = 0
        self.previous_beat = False

    def tick(self, config, now, beat):
        key = repr(config)
        if key != self.config:
            self.config, self.started, self.beats = key, now, 0
        onset = beat and not self.previous_beat
        self.previous_beat = beat
        self.beats += int(onset)
        ready = (
            now - self.started >= config["interval"]
            if config["trigger"] == "seconds"
            else self.beats >= config["interval"]
        )
        if config.get("enabled", True) and ready:
            self.started, self.beats = now, 0
            return True
        return False


def successor(items, current, shuffle=False, step=1):
    if shuffle and len(items) > 1:
        return random.choice([item for item in items if item != current])
    index = items.index(current) if current in items else -1
    return items[(index + step) % len(items)]
