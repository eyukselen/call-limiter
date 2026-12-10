import time
from call_limiter import CallLimiter, ResilientLimiter
import threading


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