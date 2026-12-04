"""Bounded CPU phase timings and flip-return intervals (seconds internally)."""

from collections import Counter, deque
import time


PHASES = ("drain_commands", "store.snapshot", "engine.draw", "overlay.draw", "context.flip")


def _percentile(values, fraction):
    """Linear interpolation between sorted samples at (n - 1) * fraction."""
    position = (len(values) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(values) - 1)
    return values[lower] + (values[upper] - values[lower]) * (position - lower)


class FrameTiming:
    def __init__(self, refresh_period=None, window=600, clock=time.monotonic, pacing_period=None):
        self.refresh_period = refresh_period
        self.pacing_period = pacing_period
        self.clock = clock
        self.frames = deque(maxlen=window)
        self.last_flip = None
        self.last_paced = None

    def start_frame(self, now):
        self.started = now
        self.marks = [now]

    def mark(self):
        self.marks.append(self.clock())

    def finish_frame(self, flipped_at, paced_at):
        self.marks.append(flipped_at)
        if self.last_flip is not None:
            durations = [end - start for start, end in zip(self.marks, self.marks[1:])]
            durations.append(self.started - self.last_paced)
            # The preceding pacing wait belongs to this flip-to-flip interval.
            durations.append(self.last_paced - self.last_flip)
            self.frames.append((flipped_at - self.last_flip, durations))
        self.last_flip, self.last_paced = flipped_at, paced_at

    def summary(self):
        if not self.frames:
            return None
        intervals = sorted(interval for interval, _ in self.frames)
        period = self.refresh_period or _percentile(intervals, 0.5)
        phases = (*PHASES, "between_frames", "software_pacing")
        slow = [durations for interval, durations in self.frames if interval > 1.5 * period]
        attribution = Counter(phases[max(range(len(phases)), key=row.__getitem__)] for row in slow)

        def slow_summary(values):
            ordered = sorted(values)
            return (
                {"p50": 1000 * _percentile(ordered, 0.5), "max": 1000 * ordered[-1]}
                if ordered
                else None
            )

        return {
            "samples": len(intervals),
            "interval_ms": {
                **{f"p{p}": 1000 * _percentile(intervals, p / 100) for p in (50, 95, 99)},
                "max": 1000 * intervals[-1],
            },
            "display_refresh_hz": 1 / self.refresh_period if self.refresh_period else None,
            "pacing_period_ms": 1000 * self.pacing_period if self.pacing_period else None,
            "refresh_period_ms": 1000 * period,
            "refresh_period_source": "reported" if self.refresh_period else "median_interval",
            "slow_frames": len(slow),
            "slow_frames_by_longest_phase": {phase: attribution[phase] for phase in phases},
            "slow_work_before_flip_ms": slow_summary(sum(row[:4]) for row in slow),
            "slow_elapsed_before_flip_ms": slow_summary(sum(row) - row[4] for row in slow),
            "phase_max_ms": {
                phase: 1000 * max(row[index] for _, row in self.frames)
                for index, phase in enumerate(phases)
            },
        }
