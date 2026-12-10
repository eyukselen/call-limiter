import pytest
from call_limiter import CallRetry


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
