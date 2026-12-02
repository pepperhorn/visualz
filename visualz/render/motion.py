"""Time-integrated tunnel travel and event-driven mosaic layout."""

import math


class Motion:
    def __init__(self):
        self.travel = self.burst = 0.0
        self.layout = 0
        self.sequence = None
        self.held = False

    def tick(self, dt, audio, speed, reactivity):
        sequence = audio.get("beat_sequence")
        events = (
            max(0, sequence - (self.sequence or 0))
            if sequence is not None
            else bool(audio["beat"]) and not self.held
        )
        self.sequence, self.held = sequence, bool(audio["beat"])
        decay = math.exp(-dt * 4)
        self.travel = (self.travel + speed * (dt * 0.35 + self.burst * (1 - decay) / 4)) % 64
        self.burst *= decay
        if events:
            self.layout = (self.layout + events) % 64
            self.burst = min(1.0, audio["bass"] * reactivity) * 2
