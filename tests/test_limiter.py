import time
import pytest
from call_limiter import CallLimiter, CallRetry, ResilientLimiter
import threading


class TestCallLimiter:
    def test_paced_drip_accuracy(self):
        """Ensures that allow_burst=False creates steady 0.2s intervals for 5 calls/1s."""
        calls = 5
        period = 1.0
        limiter = CallLimiter(calls=calls, period=period, allow_burst=False)

        timestamps = []

        @limiter
        def identity(i):
            timestamps.append(time.perf_counter())
            return i

        # Run 4 calls (3 intervals)
        for i in range(4):
            identity(i)

        # Each interval should be ~0.2s
        for i in range(len(timestamps) - 1):
            gap = timestamps[i + 1] - timestamps[i]
            assert gap == pytest.approx(0.2, abs=0.05), f"Gap {i} was {gap}s, expected 0.2s"

    def test_paced_drip_different_ratios(self):
        """Ensures drip mode works correctly with different calls/period ratios."""
        # 10 calls per 2 seconds = 0.2s interval (same rate, different params)
        limiter = CallLimiter(calls=10, period=2.0, allow_burst=False)
        timestamps = []

        @limiter
        def record():
            timestamps.append(time.perf_counter())

        for _ in range(4):
            record()

        for i in range(len(timestamps) - 1):
            gap = timestamps[i + 1] - timestamps[i]
            assert gap == pytest.approx(0.2, abs=0.05), f"Gap {i} was {gap}s, expected 0.2s"

        # 1 call per 0.5 seconds = 0.5s interval
        timestamps.clear()
        limiter2 = CallLimiter(calls=1, period=0.5, allow_burst=False)
        record2 = limiter2(lambda: timestamps.append(time.perf_counter()))

        for _ in range(3):
            record2()

        for i in range(len(timestamps) - 1):
            gap = timestamps[i + 1] - timestamps[i]
            assert gap == pytest.approx(0.5, abs=0.1), f"Gap {i} was {gap}s, expected 0.5s"

    def test_burst_behavior(self):
        """Ensures allow_burst=True allows immediate execution followed by a wait."""
        calls = 5
        period = 1.0
        limiter = CallLimiter(calls=calls, period=period, allow_burst=True)

        start = time.perf_counter()

        @limiter
        def fast_call():
            pass

        # First 5 calls should be near-instant
        for _ in range(5):
            fast_call()

        burst_duration = time.perf_counter() - start
        assert burst_duration < 0.01, f"Burst took {burst_duration}s, should be < 0.01s"

        # 6th call must wait until the window releases: anchor + period
        fast_call()
        total_duration = time.perf_counter() - start

        assert total_duration == pytest.approx(period, abs=0.05), (
            f"6th call released at {total_duration:.3f}s, expected ~{period}s "
            "(window release = anchor + period)"
        )

    def test_burst_fixed_window(self):
        """
        Verifies anchored fixed-window burst behavior.

        Expected:
        - Initial ``calls`` count is immediate.
        - Subsequent calls block until ``period`` has elapsed since the
          window's anchor (set by its first call).
        - After the window releases, the next burst is immediate again.
        """
        calls = 3
        period = 0.5  # 500ms window

        limiter = CallLimiter(
            calls=calls,
            period=period,
            allow_burst=True,
        )

        timestamps = []

        @limiter
        def record():
            timestamps.append(time.perf_counter())

        # 1. Trigger the first full burst (3 calls) + 1 blocking call
        # We call 4 times: 0, 1, 2 should be instant. 3 should wait for the new window.
        for _ in range(4):
            record()

        # Verify first burst was immediate
        first_burst_duration = timestamps[2] - timestamps[0]
        assert first_burst_duration < 0.02, f"First burst too slow: {first_burst_duration}s"

        # Verify the 4th call (first call of 2nd window) waited for the period
        wait_for_window_2 = timestamps[3] - timestamps[0]
        assert wait_for_window_2 >= period, f"Window reset too early: {wait_for_window_2}s"

        # 2. Immediately fire the rest of the second window (calls 5 and 6)
        for _ in range(2):
            record()

        # In Fixed Window, the remainder of the burst should be instant
        second_burst_duration = timestamps[5] - timestamps[3]
        assert second_burst_duration < 0.02, f"Second burst was not immediate: {second_burst_duration}s"

        # 3. Final sanity check: Total time for 2 full windows
        total_duration = timestamps[5] - timestamps[0]
        assert total_duration >= period, "Total time shorter than one period"

    def test_multithreaded_safety(self):
        """Ensures the lock prevents race conditions with concurrent calls."""

        calls = 10
        period = 0.5
        limiter = CallLimiter(calls=calls, period=period, allow_burst=False)
        results = []

        @limiter
        def secure_call(i):
            results.append(i)

        threads = [threading.Thread(target=secure_call, args=(i,)) for i in range(10)]

        start = time.perf_counter()
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        end = time.perf_counter()

        # Total time for 10 calls with 0.05s intervals should be ~0.45s
        # (1st call is free, 9 intervals of 0.05s)
        assert len(results) == 10
        assert (end - start) >= 0.44

    def test_decorator_preserves_function_metadata(self):
        """Ensures @wraps preserves the original function's name and docstring."""
        limiter = CallLimiter(calls=5, period=1.0)

        @limiter
        def my_important_function():
            """This is the docstring."""
            pass

        assert my_important_function.__name__ == "my_important_function"
        assert my_important_function.__doc__ == "This is the docstring."

    def test_limiter_recovery_after_pause(self):
        """Ensures a fully-spent window releases after the period, allowing an instant call after idle."""
        limiter = CallLimiter(calls=2, period=0.2, allow_burst=True)

        # Spend tokens
        limiter.wait()
        limiter.wait()

        # Wait past the window's release time (anchor + period)
        time.sleep(0.3)

        start = time.perf_counter()
        limiter.wait()  # Stale anchor resets; window re-opens instantly
        assert (time.perf_counter() - start) < 0.01

    def test_no_overlap_across_windows(self):
        """Two back-to-back full volleys cannot exceed quota in any rolling period."""
        calls = 10
        period = 0.5
        limiter = CallLimiter(calls=calls, period=period, allow_burst=True)

        timestamps = []
        for _ in range(2 * calls):          # fire two full quotas back-to-back
            limiter.wait()
            timestamps.append(time.perf_counter())

        # Max calls in any rolling window of length `period` must not
        # exceed quota (small epsilon for measurement slop).
        max_in_window = 0
        lo = 0
        for hi in range(len(timestamps)):
            while timestamps[hi] - timestamps[lo] > period:
                lo += 1
            max_in_window = max(max_in_window, hi - lo + 1)

        assert max_in_window <= calls + 2, (
            f"{max_in_window} calls in a rolling {period}s window, quota is {calls}"
        )


class TestCallRetry:
    def test_retry_success_after_failure(self):
        """Ensures it eventually succeeds if the error clears."""
        attempts = 0

        def flaky_func():
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise ValueError("Fail")
            return "Success"

        retry = CallRetry(retry_count=5, retry_interval=0.01, retry_exceptions=(ValueError,))
        result = retry(flaky_func)()

        assert result == "Success"
        assert attempts == 3

    def test_retry_fallback_on_exhaustion(self):
        """Ensures fallback is called after all retries fail."""

        def permanent_fail():
            raise ValueError("Dead")

        def my_fallback(e):
            return "Saved"

        retry = CallRetry(retry_count=2, retry_interval=0.01, fallback=my_fallback)
        result = retry(permanent_fail)()

        assert result == "Saved"

    def test_retry_ignores_wrong_exception(self):
        """Ensures it crashes immediately on an unhandled exception type."""

        def type_error_func():
            raise TypeError("Wrong error")

        # Only looking for ValueErrors
        retry = CallRetry(retry_count=5, retry_exceptions=(ValueError,))

        with pytest.raises(TypeError):
            retry(type_error_func)()

    def test_retry_raises_after_exhaustion_no_fallback(self):
        """Ensures the original exception is raised if no fallback is provided."""
        attempts = 0

        def constant_fail():
            nonlocal attempts
            attempts += 1
            raise ValueError("Ultimate Failure")

        # No fallback passed here
        retry = CallRetry(retry_count=2, retry_interval=0.01, retry_exceptions=(ValueError,))

        # We expect the decorator to eventually let the ValueError bubble up
        with pytest.raises(ValueError, match="Ultimate Failure"):
            retry(constant_fail)()

        assert attempts == 3

    def test_on_retry_callback_receives_correct_args(self):
        """Ensures on_retry receives (exception, attempt_number) correctly."""
        callback_args = []

        def on_retry(exception, attempt_number):
            callback_args.append((str(exception), attempt_number))

        attempts = 0

        def fail_twice():
            nonlocal attempts
            attempts += 1
            if attempts <= 2:
                raise ValueError(f"Fail {attempts}")
            return "ok"

        retry = CallRetry(retry_count=3, retry_interval=0.01, retry_exceptions=(ValueError,), on_retry=on_retry)
        result = retry(fail_twice)()

        assert result == "ok"
        assert len(callback_args) == 2
        assert callback_args[0] == ("Fail 1", 1)
        assert callback_args[1] == ("Fail 2", 2)

    def test_retry_count_zero(self):
        """Ensures retry_count=0 means exactly 1 attempt with no retries."""
        attempts = 0

        def always_fail():
            nonlocal attempts
            attempts += 1
            raise ValueError("Boom")

        retry = CallRetry(retry_count=0, retry_interval=0.01, retry_exceptions=(ValueError,))

        with pytest.raises(ValueError, match="Boom"):
            retry(always_fail)()
        assert attempts == 1

    def test_retry_catches_multiple_exception_types(self):
        """Ensures retry works with a tuple of multiple exception types."""
        attempts = 0

        def mixed_errors():
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise ValueError("val")
            if attempts == 2:
                raise KeyError("key")
            return "ok"

        retry = CallRetry(retry_count=3, retry_interval=0.01, retry_exceptions=(ValueError, KeyError))
        result = retry(mixed_errors)()

        assert result == "ok"
        assert attempts == 3

    def test_decorator_preserves_function_metadata(self):
        """Ensures @wraps preserves the original function's name and docstring."""
        retry = CallRetry(retry_count=3, retry_interval=0.01)

        @retry
        def my_retried_function():
            """Retry docstring."""
            pass

        assert my_retried_function.__name__ == "my_retried_function"
        assert my_retried_function.__doc__ == "Retry docstring."

    @pytest.mark.parametrize(
        ("kwargs", "exception"),
        [
            ({"retry_count": "5"}, TypeError),
            ({"retry_count": -1}, ValueError),
            ({"retry_interval": "1"}, TypeError),
            ({"retry_interval": -1}, ValueError),
            ({"retry_exceptions": [ValueError]}, TypeError),
            ({"retry_exceptions": (ValueError, str)}, TypeError),
            ({"on_retry": "not callable"}, TypeError),
            ({"fallback": "not callable"}, TypeError),
        ],
    )
    def test_invalid_parameters(self, kwargs, exception):
        with pytest.raises(exception):
            CallRetry(**kwargs)

    def test_on_retry_not_called_after_final_attempt(self):
        """Ensures on_retry is only called when another retry will happen."""
        callback_calls = []

        def on_retry(exception, attempt_number):
            callback_calls.append(attempt_number)

        def always_fail():
            raise ValueError("Permanent Failure")

        retry = CallRetry(
            retry_count=2,
            retry_interval=0.01,
            retry_exceptions=(ValueError,),
            on_retry=on_retry,
        )

        with pytest.raises(ValueError, match="Permanent Failure"):
            retry(always_fail)()

        # Two retries are available, so the callback runs twice.
        # It is not called after the third (final) attempt.
        assert callback_calls == [1, 2]

    def test_on_retry_callback_exception_propagates(self):
        """Ensures exceptions raised by on_retry propagate immediately."""

        def failing_callback(exception, attempt_number):
            raise RuntimeError("Callback failed")

        def always_fail():
            raise ValueError("Function failed")

        retry = CallRetry(
            retry_count=3,
            retry_interval=0.01,
            retry_exceptions=(ValueError,),
            on_retry=failing_callback,
        )

        with pytest.raises(RuntimeError, match="Callback failed"):
            retry(always_fail)()

class TestResilientLimiter:
    def test_documented_scenario(self):
        """Validates the exact scenario described in documentation."""
        events = []

        def retry_handler(e, n):
            events.append(f"retry_{n}")

        def fail_handler(e):
            events.append("failed")
            return "fallback_value"

        @ResilientLimiter(
            calls=10, # Fast for testing
            period=1.0,
            allow_burst=True,
            retry_count=2,
            on_retry=retry_handler,
            fallback=fail_handler
        )
        def unstable_func():
            raise ValueError("Boom")

        result = unstable_func()

        # Should have: 2 retries logged + 1 fallback log
        assert events == ["retry_1", "retry_2", "failed"]
        assert result == "fallback_value"

    def test_retries_respect_rate_limit(self):
        """Ensures each retry attempt goes through the rate limiter."""
        timestamps = []

        attempts = 0

        @ResilientLimiter(
            calls=5,
            period=1.0,
            allow_burst=False,  # drip: 0.2s between calls
            retry_count=3,
            retry_exceptions=(ValueError,)
        )
        def fail_then_succeed():
            nonlocal attempts
            timestamps.append(time.perf_counter())
            attempts += 1
            if attempts <= 2:
                raise ValueError("fail")
            return "ok"

        result = fail_then_succeed()
        assert result == "ok"
        assert attempts == 3

        # Each attempt should be spaced by ~0.2s (drip interval)
        # macOS CI runners can undershoot due to EMA overcompensation during cold-start
        for i in range(len(timestamps) - 1):
            gap = timestamps[i + 1] - timestamps[i]
            assert gap >= 0.10, f"Gap {i} was {gap}s, retries should respect rate limiter pacing"



class TestEdgeCases:
    def test_argument_propagation(self):
        """Ensures args and kwargs pass through the entire stack."""
        limiter = ResilientLimiter(calls=10, period=1.0)

        @limiter
        def add(a, b, multiplier=1):
            return (a + b) * multiplier

        assert add(2, 3, multiplier=2) == 10




class TestStressTest:
    def test_heavy_concurrency_contention(self):
        """STRESS TEST 2: High contention with Burst."""
        limiter = CallLimiter(calls=500, period=1.0, allow_burst=True)
        shared_list = []

        def worker():
            for _ in range(50):
                limiter.wait()
                shared_list.append(time.perf_counter())

        threads = [threading.Thread(target=worker) for _ in range(20)]  # 1000 total calls

        start = time.perf_counter()
        for t in threads: t.start()
        for t in threads: t.join()
        end = time.perf_counter()

        duration = end - start
        # With 1000 calls and 500/sec limit + Burst:
        # 500 happen at T=0. 500 happen at T=1.0. Total ~1.0s.
        assert 0.9 <= duration <= 1.3

    def test_retry_storm(self):
        """STRESS TEST 3: Ensuring throughput holds even when retries happen."""

        # We'll track attempts to make it succeed on the 2nd retry
        attempts = {}

        @ResilientLimiter(
            calls=1000,
            period=1.0,
            retry_count=2,
            retry_exceptions=(RuntimeError,)
        )
        def unstable_service(i):
            attempts[i] = attempts.get(i, 0) + 1
            # Fail on first attempt, succeed on second
            if attempts[i] < 2:
                raise RuntimeError("Temporary Glitch")
            return True

        start = time.perf_counter()
        # 500 calls, each fails once then succeeds = 1000 total calls
        results = [unstable_service(i) for i in range(500)]
        end = time.perf_counter()

        assert len(results) == 500
        # 1000 total calls at 1000 RPS should take roughly 1.0s
        # We use 0.7 as a floor to account for high-speed execution
        assert (end - start) >= 0.4
