"""Reject clock steps that make load timestamps disagree with elapsed-time measurements."""

from tools.certify.policy import finite_nonnegative


class ClockIntegrity:
    def __init__(self):
        self.first = None
        self.previous = None
        self.samples = 0
        self.invalid = False
        self.max_step_seconds = 0.0

    def observe(self, wall_time, monotonic_ns):
        if not finite_nonnegative(wall_time) or not finite_nonnegative(monotonic_ns):
            self.invalid = True
            return
        value = (wall_time, monotonic_ns)
        if self.previous is not None:
            wall_delta = wall_time - self.previous[0]
            elapsed = (monotonic_ns - self.previous[1]) / 1e9
            if elapsed <= 0 or wall_delta <= 0:
                self.invalid = True
            self.max_step_seconds = max(self.max_step_seconds, abs(wall_delta - elapsed))
        self.first = self.first or value
        self.previous = value
        self.samples += 1

    def result(self):
        elapsed = (self.previous[1] - self.first[1]) / 1e9 if self.samples >= 2 else 0
        wall = self.previous[0] - self.first[0] if self.samples >= 2 else 0
        drift = abs(wall - elapsed)
        # A step above 100ms or >0.2% accumulated drift is measurement evidence failure.
        # This never edits timestamps, rescales samples or changes the application budget.
        return {
            "stable": not self.invalid
            and self.samples >= 2
            and self.max_step_seconds <= 0.1
            and drift <= max(0.1, elapsed * 0.002),
            "samples": self.samples,
            "wall_elapsed_seconds": wall,
            "monotonic_elapsed_seconds": elapsed,
            "max_step_discrepancy_seconds": self.max_step_seconds,
            "absolute_elapsed_drift_seconds": drift,
            "missing_or_invalid_clock_values": self.invalid,
        }
