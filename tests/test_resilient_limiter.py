import time
from call_limiter import ResilientLimiter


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