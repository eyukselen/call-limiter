"""
Boundary-overlap regression tests for burst mode.

History
-------
The original fixed-window burst limiter anchored its window to the
limiter's CONSTRUCTION time (``window_start``). A caller clustering
demand at a window boundary could then be admitted at the tail of one
window and the head of the next back-to-back. Measured on the original
design (lab/burst_boundary.py, 2026-12-10):

    Admitted calls                : 2000 / 2000
    Volley timespan               : 10.0 ms
    Implied instantaneous rate   : 199,381 calls/sec
    Max calls in ANY 1-s sliding window : 2000   (quota: 1000)

The fix: windows are anchored to their own FIRST CALL (``self.anchor``)
and release one full period after that call, so back-to-back full
volleys cannot overlap into any rolling period-length window.

These tests pin that property. If they fail, someone has changed the
anchor semantics.
"""

import time

import pytest

from call_limiter import CallLimiter


class TestBurstBoundaryOverlap:
    """Replicates the lab experiment as a repeatable pytest module."""

    def test_two_back_to_back_full_volleys_do_not_overlap(self):
        """
        Core experiment: fire one full quota instantly, then immediately
        fire a second full quota with no idle gap.

        The second volley must be paced: it can only be admitted as the
        first volley ages out of the rolling window.
        """
        calls = 100
        period = 0.5
        limiter = CallLimiter(calls=calls, period=period, allow_burst=True)

        timestamps = []

        # Volley 1: full quota, should be near-instant
        v1_start = time.perf_counter()
        for _ in range(calls):
            limiter.wait()
            timestamps.append(time.perf_counter())
        v1_span = timestamps[-1] - v1_start

        # Volley 2: full quota, fired immediately, no idle gap
        v2_start = time.perf_counter()
        for _ in range(calls):
            limiter.wait()
            timestamps.append(time.perf_counter())
        v2_span = timestamps[-1] - v2_start

        # Volley 1 was admitted at full burst speed
        assert v1_span < 0.05, f"Volley 1 took {v1_span:.3f}s, burst should be instant"

        # Volley 2 had to pace itself for ~one period
        assert v2_span == pytest.approx(period, abs=0.1), (
            f"Volley 2 spanned {v2_span:.3f}s, expected ~{period}s "
            "(must pace until volley 1 ages out)"
        )

    def test_max_calls_in_any_rolling_window(self):
        """
        The property the lab experiment measured: no rolling window of
        length ``period`` may contain more than ``calls`` admissions.

        Old design: 2x quota. Anchored design: quota (+ measurement slop).
        """
        calls = 100
        period = 0.5
        limiter = CallLimiter(calls=calls, period=period, allow_burst=True)

        timestamps = []
        for _ in range(2 * calls):  # two full quotas, back-to-back
            limiter.wait()
            timestamps.append(time.perf_counter())

        # Exact sliding-window count: for each admission, how many
        # admissions (incl. itself) fell within `period` of it?
        max_in_window = 0
        lo = 0
        for hi in range(len(timestamps)):
            while timestamps[hi] - timestamps[lo] > period:
                lo += 1
            max_in_window = max(max_in_window, hi - lo + 1)

        # Small epsilon over quota for measurement slop (admissions are
        # timestamped just AFTER wait() returns).
        assert max_in_window <= calls + 3, (
            f"{max_in_window} calls in a rolling {period}s window, "
            f"quota is {calls}: window anchoring regressed"
        )

    def test_burst_capability_preserved_after_idle(self):
        """
        The other half of the contract: anchoring must not cost the burst.
        After a fully-spent window and an idle gap past the period, the
        next full quota must again be admitted instantly.
        """
        calls = 50
        period = 0.5
        limiter = CallLimiter(calls=calls, period=period, allow_burst=True)

        for _ in range(calls):          # spend the window
            limiter.wait()

        time.sleep(period + 0.05)       # idle past anchor + period

        start = time.perf_counter()
        for _ in range(calls):          # full quota again
            limiter.wait()
        burst_span = time.perf_counter() - start

        assert burst_span < 0.05, (
            f"Post-idle burst took {burst_span:.3f}s, anchor did not reset"
        )

    @pytest.mark.parametrize(
        ("calls", "period"),
        [
            (10, 0.2),    # small quota, short window
            (50, 0.5),    # the lab scale (100x compressed)
            (200, 1.0),   # larger quota
        ],
    )
    def test_no_overlap_holds_across_configurations(self, calls, period):
        """The anchor invariant is scale-independent."""
        limiter = CallLimiter(calls=calls, period=period, allow_burst=True)

        timestamps = []
        for _ in range(2 * calls):
            limiter.wait()
            timestamps.append(time.perf_counter())

        max_in_window = 0
        lo = 0
        for hi in range(len(timestamps)):
            while timestamps[hi] - timestamps[lo] > period:
                lo += 1
            max_in_window = max(max_in_window, hi - lo + 1)

        assert max_in_window <= calls + 3, (
            f"{max_in_window} calls in a rolling {period}s window, quota {calls}"
        )
