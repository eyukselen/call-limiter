"""Public interface for the call_limiter package."""

from importlib.metadata import PackageNotFoundError, version
from .limiter import CallLimiter, CallRetry, ResilientLimiter

try:
    __version__ = version("call-limiter")
except PackageNotFoundError:
    __version__ = "0.0.0.dev0"

__all__ = ['CallLimiter', 'CallRetry', 'ResilientLimiter']
