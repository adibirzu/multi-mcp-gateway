"""
Resilience Patterns for MCP Infrastructure

Provides circuit breaker, retry with exponential backoff, timeout handling,
and bulkhead patterns for robust tool invocation.

These patterns ensure the MCP infrastructure degrades gracefully under failure
conditions and recovers automatically when services become healthy again.

Usage:
    # Circuit breaker for a specific tool
    breaker = CircuitBreaker("oci-cost/healthcheck")
    result = await breaker.call(lambda: call_tool(...))

    # Retry with exponential backoff
    result = await retry_with_backoff(
        lambda: call_tool(...),
        max_retries=3,
        initial_delay=1.0
    )

    # Rate limiter
    limiter = RateLimiter(max_requests=10, period=1.0)
    async with limiter:
        result = await call_tool(...)
"""
import asyncio
import functools
import logging
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Callable, Coroutine, Dict, List, Optional, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar('T')


class CircuitState(Enum):
    """Circuit breaker states"""
    CLOSED = "closed"      # Normal operation
    OPEN = "open"          # Failing, rejecting calls
    HALF_OPEN = "half_open"  # Testing if service recovered


@dataclass
class CircuitStats:
    """Statistics for circuit breaker"""
    total_calls: int = 0
    successful_calls: int = 0
    failed_calls: int = 0
    rejected_calls: int = 0
    last_failure_time: Optional[datetime] = None
    last_success_time: Optional[datetime] = None
    consecutive_failures: int = 0
    consecutive_successes: int = 0


@dataclass
class CircuitBreakerConfig:
    """Configuration for circuit breaker"""
    failure_threshold: int = 5          # Failures before opening
    success_threshold: int = 3          # Successes in half-open before closing
    timeout: float = 30.0               # Time before trying half-open
    half_open_max_calls: int = 3        # Max concurrent calls in half-open


class CircuitBreaker:
    """
    Circuit breaker pattern implementation.

    Prevents cascading failures by temporarily stopping calls to
    a failing service, allowing it time to recover.

    States:
    - CLOSED: Normal operation, calls pass through
    - OPEN: Service failing, calls rejected immediately
    - HALF_OPEN: Testing recovery, limited calls allowed
    """

    def __init__(
        self,
        name: str,
        config: Optional[CircuitBreakerConfig] = None
    ):
        self.name = name
        self.config = config or CircuitBreakerConfig()
        self._state = CircuitState.CLOSED
        self._stats = CircuitStats()
        self._opened_at: Optional[datetime] = None
        self._half_open_calls = 0
        self._lock = asyncio.Lock()

    @property
    def state(self) -> CircuitState:
        return self._state

    @property
    def stats(self) -> CircuitStats:
        return self._stats

    def _should_allow_call(self) -> bool:
        """Check if a call should be allowed"""
        if self._state == CircuitState.CLOSED:
            return True

        if self._state == CircuitState.OPEN:
            # Check if timeout has passed
            if self._opened_at:
                elapsed = (datetime.now() - self._opened_at).total_seconds()
                if elapsed >= self.config.timeout:
                    self._state = CircuitState.HALF_OPEN
                    self._half_open_calls = 0
                    logger.info(f"Circuit {self.name}: OPEN -> HALF_OPEN after {elapsed:.1f}s")
                    return True
            return False

        if self._state == CircuitState.HALF_OPEN:
            return self._half_open_calls < self.config.half_open_max_calls

        return False

    def _record_success(self) -> None:
        """Record a successful call"""
        self._stats.total_calls += 1
        self._stats.successful_calls += 1
        self._stats.last_success_time = datetime.now()
        self._stats.consecutive_successes += 1
        self._stats.consecutive_failures = 0

        if self._state == CircuitState.HALF_OPEN:
            if self._stats.consecutive_successes >= self.config.success_threshold:
                self._state = CircuitState.CLOSED
                logger.info(f"Circuit {self.name}: HALF_OPEN -> CLOSED after {self._stats.consecutive_successes} successes")

    def _record_failure(self, error: Exception) -> None:
        """Record a failed call"""
        self._stats.total_calls += 1
        self._stats.failed_calls += 1
        self._stats.last_failure_time = datetime.now()
        self._stats.consecutive_failures += 1
        self._stats.consecutive_successes = 0

        if self._state == CircuitState.CLOSED:
            if self._stats.consecutive_failures >= self.config.failure_threshold:
                self._state = CircuitState.OPEN
                self._opened_at = datetime.now()
                logger.warning(
                    f"Circuit {self.name}: CLOSED -> OPEN after {self._stats.consecutive_failures} failures"
                )

        elif self._state == CircuitState.HALF_OPEN:
            self._state = CircuitState.OPEN
            self._opened_at = datetime.now()
            logger.warning(f"Circuit {self.name}: HALF_OPEN -> OPEN after failure: {error}")

    async def call(
        self,
        func: Callable[[], Coroutine[Any, Any, T]],
        fallback: Optional[Callable[[], T]] = None
    ) -> T:
        """
        Execute function with circuit breaker protection.

        Args:
            func: Async function to execute
            fallback: Optional fallback function if circuit is open

        Returns:
            Result from func or fallback

        Raises:
            CircuitOpenError: If circuit is open and no fallback provided
        """
        async with self._lock:
            if not self._should_allow_call():
                self._stats.rejected_calls += 1
                if fallback:
                    return fallback()
                raise CircuitOpenError(f"Circuit {self.name} is OPEN")

            if self._state == CircuitState.HALF_OPEN:
                self._half_open_calls += 1

        try:
            result = await func()
            async with self._lock:
                self._record_success()
            return result

        except Exception as e:
            async with self._lock:
                self._record_failure(e)
            raise

    def reset(self) -> None:
        """Manually reset the circuit breaker"""
        self._state = CircuitState.CLOSED
        self._stats = CircuitStats()
        self._opened_at = None
        self._half_open_calls = 0
        logger.info(f"Circuit {self.name}: Manually reset to CLOSED")


class CircuitOpenError(Exception):
    """Raised when circuit breaker is open"""
    pass


class CircuitBreakerRegistry:
    """Registry for managing multiple circuit breakers"""

    def __init__(self):
        self._breakers: Dict[str, CircuitBreaker] = {}
        self._default_config = CircuitBreakerConfig()

    def get_or_create(
        self,
        name: str,
        config: Optional[CircuitBreakerConfig] = None
    ) -> CircuitBreaker:
        """Get existing or create new circuit breaker"""
        if name not in self._breakers:
            self._breakers[name] = CircuitBreaker(
                name=name,
                config=config or self._default_config
            )
        return self._breakers[name]

    def get_stats(self) -> Dict[str, Dict[str, Any]]:
        """Get stats for all circuit breakers"""
        return {
            name: {
                "state": breaker.state.value,
                "total_calls": breaker.stats.total_calls,
                "successful_calls": breaker.stats.successful_calls,
                "failed_calls": breaker.stats.failed_calls,
                "rejected_calls": breaker.stats.rejected_calls,
                "consecutive_failures": breaker.stats.consecutive_failures,
            }
            for name, breaker in self._breakers.items()
        }

    def reset_all(self) -> None:
        """Reset all circuit breakers"""
        for breaker in self._breakers.values():
            breaker.reset()


# Global registry
_circuit_registry = CircuitBreakerRegistry()


def get_circuit_breaker(name: str, config: Optional[CircuitBreakerConfig] = None) -> CircuitBreaker:
    """Get or create a circuit breaker from the global registry"""
    return _circuit_registry.get_or_create(name, config)


async def retry_with_backoff(
    func: Callable[[], Coroutine[Any, Any, T]],
    max_retries: int = 3,
    initial_delay: float = 1.0,
    max_delay: float = 30.0,
    exponential_base: float = 2.0,
    jitter: bool = True,
    retryable_exceptions: tuple = (Exception,),
    on_retry: Optional[Callable[[int, Exception, float], None]] = None,
) -> T:
    """
    Retry an async function with exponential backoff.

    Args:
        func: Async function to execute
        max_retries: Maximum number of retry attempts
        initial_delay: Initial delay in seconds
        max_delay: Maximum delay between retries
        exponential_base: Base for exponential calculation
        jitter: Add randomness to delay
        retryable_exceptions: Exceptions that trigger retry
        on_retry: Callback(attempt, exception, delay) called before each retry

    Returns:
        Result from successful func call

    Raises:
        Last exception if all retries fail
    """
    import random

    last_exception = None

    for attempt in range(max_retries + 1):
        try:
            return await func()
        except retryable_exceptions as e:
            last_exception = e

            if attempt == max_retries:
                logger.error(f"All {max_retries + 1} attempts failed: {e}")
                raise

            # Calculate delay
            delay = min(initial_delay * (exponential_base ** attempt), max_delay)
            if jitter:
                delay = delay * (0.5 + random.random())

            if on_retry:
                on_retry(attempt + 1, e, delay)

            logger.warning(f"Attempt {attempt + 1} failed: {e}. Retrying in {delay:.2f}s...")
            await asyncio.sleep(delay)

    raise last_exception


def with_retry(
    max_retries: int = 3,
    initial_delay: float = 1.0,
    retryable_exceptions: tuple = (Exception,)
):
    """Decorator version of retry_with_backoff"""
    def decorator(func: Callable[..., Coroutine[Any, Any, T]]):
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            return await retry_with_backoff(
                lambda: func(*args, **kwargs),
                max_retries=max_retries,
                initial_delay=initial_delay,
                retryable_exceptions=retryable_exceptions
            )
        return wrapper
    return decorator


class RateLimiter:
    """
    Token bucket rate limiter.

    Limits the number of operations within a time period.
    """

    def __init__(
        self,
        max_requests: int,
        period: float = 1.0,  # seconds
        burst_size: Optional[int] = None
    ):
        self.max_requests = max_requests
        self.period = period
        self.burst_size = burst_size or max_requests
        self._tokens = float(self.burst_size)
        self._last_update = time.time()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        """Acquire a token, waiting if necessary"""
        async with self._lock:
            while True:
                now = time.time()
                elapsed = now - self._last_update
                self._tokens = min(
                    self.burst_size,
                    self._tokens + elapsed * (self.max_requests / self.period)
                )
                self._last_update = now

                if self._tokens >= 1:
                    self._tokens -= 1
                    return

                # Wait for token
                wait_time = (1 - self._tokens) * (self.period / self.max_requests)
                await asyncio.sleep(wait_time)

    async def __aenter__(self):
        await self.acquire()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        pass


class Bulkhead:
    """
    Bulkhead pattern implementation.

    Limits concurrent executions to prevent resource exhaustion.
    """

    def __init__(
        self,
        max_concurrent: int,
        max_waiting: int = 100,
        timeout: Optional[float] = None
    ):
        self.max_concurrent = max_concurrent
        self.max_waiting = max_waiting
        self.timeout = timeout
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self._waiting = 0
        self._lock = asyncio.Lock()

    async def execute(
        self,
        func: Callable[[], Coroutine[Any, Any, T]]
    ) -> T:
        """Execute function with bulkhead protection"""
        async with self._lock:
            if self._waiting >= self.max_waiting:
                raise BulkheadFullError(
                    f"Bulkhead queue full ({self._waiting} waiting)"
                )
            self._waiting += 1

        try:
            if self.timeout:
                acquired = await asyncio.wait_for(
                    self._semaphore.acquire(),
                    timeout=self.timeout
                )
            else:
                await self._semaphore.acquire()

            try:
                return await func()
            finally:
                self._semaphore.release()
        finally:
            async with self._lock:
                self._waiting -= 1

    async def __aenter__(self):
        await self._semaphore.acquire()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        self._semaphore.release()


class BulkheadFullError(Exception):
    """Raised when bulkhead queue is full"""
    pass


@dataclass
class ToolInvocationContext:
    """Context for tool invocation with resilience patterns"""
    server: str
    tool: str
    start_time: float = field(default_factory=time.time)
    attempt: int = 1
    circuit_state: Optional[CircuitState] = None
    rate_limited: bool = False

    @property
    def duration_ms(self) -> float:
        return (time.time() - self.start_time) * 1000

    @property
    def full_name(self) -> str:
        return f"{self.server}/{self.tool}"


class ResilientToolInvoker:
    """
    Combines all resilience patterns for tool invocation.

    Provides:
    - Circuit breaking per tool
    - Retry with exponential backoff
    - Rate limiting per server
    - Bulkhead for concurrency control
    """

    def __init__(
        self,
        circuit_config: Optional[CircuitBreakerConfig] = None,
        max_retries: int = 3,
        rate_limit: int = 100,  # requests per second
        max_concurrent: int = 50,
    ):
        self._circuit_registry = CircuitBreakerRegistry()
        if circuit_config:
            self._circuit_registry._default_config = circuit_config

        self._max_retries = max_retries
        self._rate_limiters: Dict[str, RateLimiter] = {}
        self._rate_limit = rate_limit
        self._bulkhead = Bulkhead(max_concurrent=max_concurrent)
        self._stats: Dict[str, Dict[str, int]] = {}

    def _get_rate_limiter(self, server: str) -> RateLimiter:
        """Get or create rate limiter for server"""
        if server not in self._rate_limiters:
            self._rate_limiters[server] = RateLimiter(
                max_requests=self._rate_limit
            )
        return self._rate_limiters[server]

    async def invoke(
        self,
        server: str,
        tool: str,
        func: Callable[[], Coroutine[Any, Any, T]],
        skip_circuit_breaker: bool = False,
        skip_retry: bool = False,
        skip_rate_limit: bool = False,
    ) -> T:
        """
        Invoke a tool with all resilience patterns.

        Args:
            server: Server name
            tool: Tool name
            func: Async function to execute the tool
            skip_circuit_breaker: Skip circuit breaker check
            skip_retry: Skip retry logic
            skip_rate_limit: Skip rate limiting

        Returns:
            Tool result
        """
        ctx = ToolInvocationContext(server=server, tool=tool)

        # Rate limiting
        if not skip_rate_limit:
            limiter = self._get_rate_limiter(server)
            await limiter.acquire()
            ctx.rate_limited = True

        # Circuit breaker
        breaker = self._circuit_registry.get_or_create(ctx.full_name)
        ctx.circuit_state = breaker.state

        async def _execute():
            if skip_circuit_breaker:
                return await self._bulkhead.execute(func)
            return await breaker.call(lambda: self._bulkhead.execute(func))

        # Retry logic
        if skip_retry:
            return await _execute()

        return await retry_with_backoff(
            _execute,
            max_retries=self._max_retries,
            retryable_exceptions=(Exception,),
            on_retry=lambda attempt, error, delay: logger.warning(
                f"Tool {ctx.full_name} attempt {attempt} failed, retrying in {delay:.2f}s"
            )
        )

    def get_stats(self) -> Dict[str, Any]:
        """Get resilience statistics"""
        return {
            "circuits": self._circuit_registry.get_stats(),
            "rate_limiters": list(self._rate_limiters.keys()),
            "bulkhead_capacity": self._bulkhead.max_concurrent,
        }


# Global resilient invoker
_resilient_invoker: Optional[ResilientToolInvoker] = None


def get_resilient_invoker() -> ResilientToolInvoker:
    """Get or create the global resilient invoker"""
    global _resilient_invoker
    if _resilient_invoker is None:
        _resilient_invoker = ResilientToolInvoker()
    return _resilient_invoker
