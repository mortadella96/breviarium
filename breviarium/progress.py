"""Estimate analysis progress from completed work and recent local timings."""

from bisect import bisect_right
from itertools import accumulate
from math import isfinite
from statistics import median


CHECKPOINTS = (0, 12, 40, 55, 75, 76, 95, 100)
STAGES = (
    ("preparation", "download", "read"),
    ("audio",),
    ("frames",),
    ("vision",),
    ("audio_filter",),
    ("summary",),
    ("saving",),
)
DEFAULT_SECONDS = {
    "base": (10, 30, 40, 70, 12, 90, 5),
    "quick": (12, 35, 95, 180, 45, 235, 6),
    "deep": (12, 130, 170, 260, 55, 295, 8),
}


class AnalysisProgress:
    def __init__(self, history, profile, stamp):
        expected = []
        for stages, fallback in zip(STAGES, DEFAULT_SECONDS[profile], strict=True):
            samples = [
                sum(
                    value for value in (report.get(stage) for stage in stages)
                    if isinstance(value, (int, float)) and isfinite(value) and value > 0
                )
                for report in history
            ]
            samples = [seconds for seconds in samples if seconds > 0]
            expected.append(median(samples) if len(samples) >= 3 else fallback)
        total = sum(expected)
        self.boundaries = tuple(accumulate((0, *(100 * seconds / total for seconds in expected))))
        self.expected = expected
        self.checkpoint = 0
        self.since = stamp
        self.floor = 0.0

    def advance(self, checkpoint, stamp):
        checkpoint = min(99, checkpoint)
        if checkpoint > self.checkpoint:
            self.floor = self.value(stamp)
            self.checkpoint = checkpoint
            self.since = stamp

    def value(self, stamp):
        if not self.checkpoint:
            return 0.0
        index = bisect_right(CHECKPOINTS, self.checkpoint) - 1
        start, end = CHECKPOINTS[index:index + 2]
        low, high = self.boundaries[index:index + 2]
        fraction = (self.checkpoint - start) / (end - start)
        position = low + fraction * (high - low)
        # A long-running call can add a little to the estimate, but only
        # real checkpoints can approach the end of its phase.
        headroom = min(6, (high - position) * 0.45)
        halfway = max(2, self.expected[index] * headroom / (high - low))
        elapsed = max(0, stamp - self.since)
        estimate = position + headroom * elapsed / (halfway + elapsed)
        return min(99, max(self.floor, estimate))
