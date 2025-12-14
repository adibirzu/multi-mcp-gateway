"""
Observability Module for MCP Infrastructure

Provides structured logging, metrics collection, and tracing for
MCP servers, tools, and agent interactions.

Features:
- Structured JSON logging with context
- Metrics collection (counters, histograms, gauges)
- Request/response tracing
- Performance monitoring
- Health aggregation

Usage:
    from observability import get_logger, metrics, trace_request

    logger = get_logger("oci-cost")
    logger.info("Processing request", tool="get_costs", compartment="root")

    with trace_request("tool_call", tool="healthcheck"):
        result = await call_tool()

    metrics.increment("tool.calls", tags={"server": "oci-cost"})
"""
import asyncio
import functools
import json
import logging
import sys
import time
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, TypeVar
import threading

T = TypeVar('T')


class LogLevel(Enum):
    """Log levels"""
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


@dataclass
class LogContext:
    """Context for structured logging"""
    server: Optional[str] = None
    tool: Optional[str] = None
    session_id: Optional[str] = None
    request_id: Optional[str] = None
    user_id: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary, excluding None values"""
        result = {}
        if self.server:
            result["server"] = self.server
        if self.tool:
            result["tool"] = self.tool
        if self.session_id:
            result["session_id"] = self.session_id
        if self.request_id:
            result["request_id"] = self.request_id
        if self.user_id:
            result["user_id"] = self.user_id
        result.update(self.extra)
        return result


class StructuredFormatter(logging.Formatter):
    """JSON formatter for structured logging"""

    def format(self, record: logging.LogRecord) -> str:
        log_data = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }

        # Add exception info if present
        if record.exc_info:
            log_data["exception"] = self.formatException(record.exc_info)

        # Add extra fields from record
        for key, value in record.__dict__.items():
            if key not in {
                "name", "msg", "args", "created", "filename", "funcName",
                "levelname", "levelno", "lineno", "module", "msecs",
                "pathname", "process", "processName", "relativeCreated",
                "stack_info", "exc_info", "exc_text", "thread", "threadName",
                "message", "taskName"
            }:
                log_data[key] = value

        return json.dumps(log_data)


class StructuredLogger:
    """Logger with structured context support"""

    def __init__(self, name: str, context: Optional[LogContext] = None):
        self._logger = logging.getLogger(name)
        self._context = context or LogContext()

    def _log(self, level: int, msg: str, **kwargs) -> None:
        """Log with context"""
        extra = {**self._context.to_dict(), **kwargs}
        self._logger.log(level, msg, extra=extra)

    def debug(self, msg: str, **kwargs) -> None:
        self._log(logging.DEBUG, msg, **kwargs)

    def info(self, msg: str, **kwargs) -> None:
        self._log(logging.INFO, msg, **kwargs)

    def warning(self, msg: str, **kwargs) -> None:
        self._log(logging.WARNING, msg, **kwargs)

    def error(self, msg: str, **kwargs) -> None:
        self._log(logging.ERROR, msg, **kwargs)

    def critical(self, msg: str, **kwargs) -> None:
        self._log(logging.CRITICAL, msg, **kwargs)

    def with_context(self, **kwargs) -> "StructuredLogger":
        """Create a new logger with additional context"""
        new_context = LogContext(
            server=kwargs.get("server", self._context.server),
            tool=kwargs.get("tool", self._context.tool),
            session_id=kwargs.get("session_id", self._context.session_id),
            request_id=kwargs.get("request_id", self._context.request_id),
            user_id=kwargs.get("user_id", self._context.user_id),
            extra={**self._context.extra, **{k: v for k, v in kwargs.items()
                   if k not in {"server", "tool", "session_id", "request_id", "user_id"}}}
        )
        return StructuredLogger(self._logger.name, new_context)


def setup_logging(
    level: str = "INFO",
    json_format: bool = True,
    stream: Any = None
) -> None:
    """Configure logging for the application"""
    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, level.upper()))

    # Remove existing handlers
    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)

    # Add new handler
    handler = logging.StreamHandler(stream or sys.stderr)
    if json_format:
        handler.setFormatter(StructuredFormatter())
    else:
        handler.setFormatter(logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
        ))
    root_logger.addHandler(handler)


def get_logger(name: str, **context_kwargs) -> StructuredLogger:
    """Get a structured logger with optional context"""
    context = LogContext(**context_kwargs) if context_kwargs else None
    return StructuredLogger(name, context)


@dataclass
class MetricPoint:
    """Single metric data point"""
    name: str
    value: float
    timestamp: float
    tags: Dict[str, str]
    metric_type: str


class MetricsCollector:
    """
    Thread-safe metrics collection.

    Supports:
    - Counters: Monotonically increasing values
    - Gauges: Point-in-time values
    - Histograms: Distribution of values
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._counters: Dict[str, Dict[str, float]] = defaultdict(lambda: defaultdict(float))
        self._gauges: Dict[str, Dict[str, float]] = defaultdict(dict)
        self._histograms: Dict[str, Dict[str, List[float]]] = defaultdict(lambda: defaultdict(list))
        self._history: List[MetricPoint] = []
        self._max_history = 10000

    def _tags_key(self, tags: Optional[Dict[str, str]]) -> str:
        """Convert tags to a hashable key"""
        if not tags:
            return ""
        return "|".join(f"{k}={v}" for k, v in sorted(tags.items()))

    def increment(self, name: str, value: float = 1.0, tags: Optional[Dict[str, str]] = None) -> None:
        """Increment a counter"""
        key = self._tags_key(tags)
        with self._lock:
            self._counters[name][key] += value
            self._add_history(MetricPoint(
                name=name,
                value=value,
                timestamp=time.time(),
                tags=tags or {},
                metric_type="counter"
            ))

    def gauge(self, name: str, value: float, tags: Optional[Dict[str, str]] = None) -> None:
        """Set a gauge value"""
        key = self._tags_key(tags)
        with self._lock:
            self._gauges[name][key] = value
            self._add_history(MetricPoint(
                name=name,
                value=value,
                timestamp=time.time(),
                tags=tags or {},
                metric_type="gauge"
            ))

    def histogram(self, name: str, value: float, tags: Optional[Dict[str, str]] = None) -> None:
        """Record a histogram value"""
        key = self._tags_key(tags)
        with self._lock:
            self._histograms[name][key].append(value)
            # Keep only last 1000 values per histogram
            if len(self._histograms[name][key]) > 1000:
                self._histograms[name][key] = self._histograms[name][key][-1000:]
            self._add_history(MetricPoint(
                name=name,
                value=value,
                timestamp=time.time(),
                tags=tags or {},
                metric_type="histogram"
            ))

    def _add_history(self, point: MetricPoint) -> None:
        """Add to history, maintaining max size"""
        self._history.append(point)
        if len(self._history) > self._max_history:
            self._history = self._history[-self._max_history:]

    def get_counter(self, name: str, tags: Optional[Dict[str, str]] = None) -> float:
        """Get counter value"""
        key = self._tags_key(tags)
        with self._lock:
            return self._counters[name].get(key, 0.0)

    def get_gauge(self, name: str, tags: Optional[Dict[str, str]] = None) -> Optional[float]:
        """Get gauge value"""
        key = self._tags_key(tags)
        with self._lock:
            return self._gauges[name].get(key)

    def get_histogram_stats(self, name: str, tags: Optional[Dict[str, str]] = None) -> Dict[str, float]:
        """Get histogram statistics"""
        key = self._tags_key(tags)
        with self._lock:
            values = self._histograms[name].get(key, [])
            if not values:
                return {}

            sorted_values = sorted(values)
            count = len(sorted_values)
            return {
                "count": count,
                "min": sorted_values[0],
                "max": sorted_values[-1],
                "avg": sum(sorted_values) / count,
                "p50": sorted_values[int(count * 0.5)],
                "p95": sorted_values[int(count * 0.95)] if count >= 20 else sorted_values[-1],
                "p99": sorted_values[int(count * 0.99)] if count >= 100 else sorted_values[-1],
            }

    def get_all_metrics(self) -> Dict[str, Any]:
        """Get all metrics as a dictionary"""
        with self._lock:
            return {
                "counters": dict(self._counters),
                "gauges": dict(self._gauges),
                "histograms": {
                    name: {
                        key: self.get_histogram_stats(name,
                            dict(pair.split("=") for pair in key.split("|")) if key else None)
                        for key in values.keys()
                    }
                    for name, values in self._histograms.items()
                }
            }

    def reset(self) -> None:
        """Reset all metrics"""
        with self._lock:
            self._counters.clear()
            self._gauges.clear()
            self._histograms.clear()
            self._history.clear()

    @contextmanager
    def timer(self, name: str, tags: Optional[Dict[str, str]] = None):
        """Context manager to time operations"""
        start = time.time()
        try:
            yield
        finally:
            duration_ms = (time.time() - start) * 1000
            self.histogram(name, duration_ms, tags)


# Global metrics instance
metrics = MetricsCollector()


@dataclass
class TraceSpan:
    """Represents a trace span"""
    trace_id: str
    span_id: str
    parent_span_id: Optional[str]
    operation: str
    start_time: float
    end_time: Optional[float] = None
    status: str = "ok"
    tags: Dict[str, str] = field(default_factory=dict)
    events: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def duration_ms(self) -> Optional[float]:
        if self.end_time:
            return (self.end_time - self.start_time) * 1000
        return None

    def add_event(self, name: str, **attributes) -> None:
        """Add an event to the span"""
        self.events.append({
            "name": name,
            "timestamp": time.time(),
            "attributes": attributes
        })

    def set_status(self, status: str, error: Optional[str] = None) -> None:
        """Set span status"""
        self.status = status
        if error:
            self.tags["error"] = error

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary"""
        return {
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "parent_span_id": self.parent_span_id,
            "operation": self.operation,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "duration_ms": self.duration_ms,
            "status": self.status,
            "tags": self.tags,
            "events": self.events
        }


class Tracer:
    """Simple tracing for request flows"""

    def __init__(self):
        self._spans: Dict[str, List[TraceSpan]] = defaultdict(list)
        self._current_trace = threading.local()
        self._lock = threading.Lock()

    def _generate_id(self) -> str:
        """Generate a random ID"""
        import secrets
        return secrets.token_hex(8)

    def start_trace(self, operation: str, **tags) -> TraceSpan:
        """Start a new trace"""
        trace_id = self._generate_id()
        span = TraceSpan(
            trace_id=trace_id,
            span_id=self._generate_id(),
            parent_span_id=None,
            operation=operation,
            start_time=time.time(),
            tags=tags
        )
        self._current_trace.span = span
        return span

    def start_span(self, operation: str, **tags) -> TraceSpan:
        """Start a child span under the current trace"""
        parent = getattr(self._current_trace, 'span', None)
        span = TraceSpan(
            trace_id=parent.trace_id if parent else self._generate_id(),
            span_id=self._generate_id(),
            parent_span_id=parent.span_id if parent else None,
            operation=operation,
            start_time=time.time(),
            tags=tags
        )
        self._current_trace.span = span
        return span

    def end_span(self, span: TraceSpan) -> None:
        """End a span and record it"""
        span.end_time = time.time()
        with self._lock:
            self._spans[span.trace_id].append(span)
            # Keep only last 100 traces
            if len(self._spans) > 100:
                oldest = list(self._spans.keys())[0]
                del self._spans[oldest]

    @contextmanager
    def trace(self, operation: str, **tags):
        """Context manager for tracing"""
        span = self.start_span(operation, **tags)
        try:
            yield span
        except Exception as e:
            span.set_status("error", str(e))
            raise
        finally:
            self.end_span(span)

    def get_trace(self, trace_id: str) -> List[Dict[str, Any]]:
        """Get all spans for a trace"""
        with self._lock:
            return [span.to_dict() for span in self._spans.get(trace_id, [])]

    def get_recent_traces(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Get recent traces"""
        with self._lock:
            traces = []
            for trace_id, spans in list(self._spans.items())[-limit:]:
                traces.append({
                    "trace_id": trace_id,
                    "spans": [s.to_dict() for s in spans],
                    "total_duration_ms": sum(s.duration_ms or 0 for s in spans)
                })
            return traces


# Global tracer instance
tracer = Tracer()


@contextmanager
def trace_request(operation: str, **tags):
    """Convenience context manager for tracing requests"""
    with tracer.trace(operation, **tags) as span:
        yield span


def trace_tool(func: Callable) -> Callable:
    """Decorator to trace tool calls"""
    @functools.wraps(func)
    async def async_wrapper(*args, **kwargs):
        tool_name = func.__name__
        with trace_request("tool_call", tool=tool_name) as span:
            metrics.increment("tool.calls", tags={"tool": tool_name})
            start = time.time()
            try:
                result = await func(*args, **kwargs)
                span.set_status("ok")
                return result
            except Exception as e:
                span.set_status("error", str(e))
                metrics.increment("tool.errors", tags={"tool": tool_name})
                raise
            finally:
                duration_ms = (time.time() - start) * 1000
                metrics.histogram("tool.duration_ms", duration_ms, tags={"tool": tool_name})

    @functools.wraps(func)
    def sync_wrapper(*args, **kwargs):
        tool_name = func.__name__
        with trace_request("tool_call", tool=tool_name) as span:
            metrics.increment("tool.calls", tags={"tool": tool_name})
            start = time.time()
            try:
                result = func(*args, **kwargs)
                span.set_status("ok")
                return result
            except Exception as e:
                span.set_status("error", str(e))
                metrics.increment("tool.errors", tags={"tool": tool_name})
                raise
            finally:
                duration_ms = (time.time() - start) * 1000
                metrics.histogram("tool.duration_ms", duration_ms, tags={"tool": tool_name})

    if asyncio.iscoroutinefunction(func):
        return async_wrapper
    return sync_wrapper


@dataclass
class HealthStatus:
    """Health status for a component"""
    name: str
    status: str  # healthy, degraded, unhealthy
    message: Optional[str] = None
    latency_ms: Optional[float] = None
    last_check: Optional[datetime] = None
    details: Dict[str, Any] = field(default_factory=dict)


class HealthAggregator:
    """Aggregates health status from multiple components"""

    def __init__(self):
        self._components: Dict[str, HealthStatus] = {}
        self._lock = threading.Lock()

    def register(self, name: str) -> None:
        """Register a component for health tracking"""
        with self._lock:
            self._components[name] = HealthStatus(
                name=name,
                status="unknown",
                message="Not yet checked"
            )

    def update(self, name: str, status: str, message: Optional[str] = None,
               latency_ms: Optional[float] = None, **details) -> None:
        """Update component health status"""
        with self._lock:
            self._components[name] = HealthStatus(
                name=name,
                status=status,
                message=message,
                latency_ms=latency_ms,
                last_check=datetime.now(),
                details=details
            )

    def get_status(self, name: str) -> Optional[HealthStatus]:
        """Get status for a specific component"""
        with self._lock:
            return self._components.get(name)

    def get_overall_health(self) -> Dict[str, Any]:
        """Get aggregated health status"""
        with self._lock:
            statuses = list(self._components.values())

        if not statuses:
            return {"status": "unknown", "message": "No components registered"}

        unhealthy = [s for s in statuses if s.status == "unhealthy"]
        degraded = [s for s in statuses if s.status == "degraded"]
        healthy = [s for s in statuses if s.status == "healthy"]

        if unhealthy:
            overall_status = "unhealthy"
        elif degraded:
            overall_status = "degraded"
        elif healthy:
            overall_status = "healthy"
        else:
            overall_status = "unknown"

        return {
            "status": overall_status,
            "timestamp": datetime.now().isoformat(),
            "summary": {
                "healthy": len(healthy),
                "degraded": len(degraded),
                "unhealthy": len(unhealthy),
                "total": len(statuses)
            },
            "components": {
                s.name: {
                    "status": s.status,
                    "message": s.message,
                    "latency_ms": s.latency_ms,
                    "last_check": s.last_check.isoformat() if s.last_check else None,
                    **s.details
                }
                for s in statuses
            }
        }


# Global health aggregator
health = HealthAggregator()


def get_observability_report() -> Dict[str, Any]:
    """Get a complete observability report"""
    return {
        "timestamp": datetime.now().isoformat(),
        "health": health.get_overall_health(),
        "metrics": metrics.get_all_metrics(),
        "traces": tracer.get_recent_traces(10)
    }
