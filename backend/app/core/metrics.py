import os
from pathlib import Path

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    REGISTRY,
    generate_latest,
    multiprocess,
)

_MULTIPROCESS_DIR = os.getenv("PROMETHEUS_MULTIPROC_DIR")
if _MULTIPROCESS_DIR:
    Path(_MULTIPROCESS_DIR).mkdir(parents=True, exist_ok=True)


HTTP_REQUESTS = Counter(
    "api_requests_total",
    "HTTP requests handled by the API, grouped only by bounded dimensions.",
    ("method", "status_class", "decision", "tier", "credential"),
)
HTTP_REQUEST_DURATION = Histogram(
    "api_request_duration_seconds",
    "HTTP request duration in seconds.",
    ("method", "decision", "tier", "credential"),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)
RATE_LIMIT_EVENTS = Counter(
    "rate_limiter_events_total",
    "Rate-limiter failures and degraded-mode events.",
    ("event",),
)
API_KEY_REQUESTS = Counter(
    "api_key_requests_total",
    "Requests authenticated by an API key, aggregated by subscription tier.",
    ("tier",),
)
SUBSCRIPTION_TIER_REQUESTS = Counter(
    "subscription_tier_requests_total",
    "Authenticated requests aggregated by subscription tier.",
    ("tier",),
)
DEPENDENCY_AVAILABILITY = Gauge(
    "service_dependency_available",
    "Whether a checked service dependency is currently available.",
    ("dependency",),
    multiprocess_mode="livemostrecent",
)

_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"})
_TIERS = frozenset({"free", "pro", "enterprise", "anonymous"})
_DECISIONS = frozenset(
    {"allowed", "rejected", "degraded", "unavailable", "invalid_api_key", "other"}
)
_EVENTS = frozenset(
    {"rate_limited", "redis_failure", "degraded_allowed", "database_failure"}
)
_DEPENDENCIES = frozenset({"redis", "postgresql"})


def bounded_method(method: str) -> str:
    return method if method in _METHODS else "OTHER"


def bounded_tier(tier: str | None) -> str:
    return tier if tier in _TIERS else "unknown"


def bounded_decision(decision: str | None) -> str:
    return decision if decision in _DECISIONS else "other"


def record_http_request(
    *,
    method: str,
    status_code: int,
    decision: str | None,
    tier: str | None,
    authenticated_api_key: bool,
    duration_seconds: float,
) -> None:
    method_label = bounded_method(method)
    decision_label = bounded_decision(decision)
    tier_label = bounded_tier(tier)
    credential = "api_key" if authenticated_api_key else "anonymous"
    status_class = f"{status_code // 100}xx"

    HTTP_REQUESTS.labels(
        method_label,
        status_class,
        decision_label,
        tier_label,
        credential,
    ).inc()
    HTTP_REQUEST_DURATION.labels(
        method_label,
        decision_label,
        tier_label,
        credential,
    ).observe(max(duration_seconds, 0))

    if authenticated_api_key and tier_label in {"free", "pro", "enterprise"}:
        API_KEY_REQUESTS.labels(tier_label).inc()
        SUBSCRIPTION_TIER_REQUESTS.labels(tier_label).inc()


def record_rate_limit_event(event: str) -> None:
    if event not in _EVENTS:
        return
    RATE_LIMIT_EVENTS.labels(event).inc()


def set_dependency_availability(dependency: str, available: bool) -> None:
    if dependency not in _DEPENDENCIES:
        return
    DEPENDENCY_AVAILABILITY.labels(dependency).set(1 if available else 0)


def render_prometheus_metrics() -> tuple[bytes, str]:
    multiprocess_dir = os.getenv("PROMETHEUS_MULTIPROC_DIR")
    if multiprocess_dir:
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry, path=multiprocess_dir)
    else:
        registry = REGISTRY
    return generate_latest(registry), CONTENT_TYPE_LATEST
