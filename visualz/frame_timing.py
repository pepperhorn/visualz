"""Bounded CPU phase timings and swap-completion intervals (seconds internally)."""

from collections import Counter, deque
import time


PHASES = ("drain_commands", "store.snapshot", "engine.draw", "overlay.draw", "context.swap")


def _percentile(values, fraction):
    """Linear interpolation between sorted samples at (n - 1) * fraction."""
    position = (len(values) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(values) - 1)
    return values[lower] + (values[upper] - values[lower]) * (position - lower)


class FrameTiming:
    def __init__(self, refresh_period=None, window=600, clock=time.monotonic):
        self.refresh_period = refresh_period
        self.clock = clock
        self.frames = deque(maxlen=window)
        self.last_swap = None

    def start_frame(self, now):
        self.started = now
        self.marks = [now]

    def mark(self):
        self.marks.append(self.clock())

    def finish_frame(self, swapped_at):
        self.marks.append(swapped_at)
        if self.last_swap is not None:
            durations = [end - start for start, end in zip(self.marks, self.marks[1:])]
            # Includes event polling, fps/status publishing, and summary overhead.
            durations.append(self.started - self.last_swap)
            self.frames.append((swapped_at - self.last_swap, durations))
        self.last_swap = swapped_at

    def summary(self):
        if not self.frames:
            return None
        intervals = sorted(interval for interval, _ in self.frames)
        period = self.refresh_period or _percentile(intervals, 0.5)
        phases = (*PHASES, "between_frames")
        slow = [durations for interval, durations in self.frames if interval > 1.5 * period]
        attribution = Counter(phases[max(range(len(phases)), key=row.__getitem__)] for row in slow)
        return {
            "samples": len(intervals),
            "interval_ms": {
                **{f"p{p}": 1000 * _percentile(intervals, p / 100) for p in (50, 95, 99)},
                "max": 1000 * intervals[-1],
            },
            "refresh_period_ms": 1000 * period,
            "refresh_period_source": "reported" if self.refresh_period else "median_interval",
            "slow_frames": len(slow),
            "slow_frames_by_phase": {phase: attribution[phase] for phase in phases},
            "phase_max_ms": {
                phase: 1000 * max(row[index] for _, row in self.frames)
                for index, phase in enumerate(phases)
            },
        }
