"""Singleton Prometheus metrics registry helpers for Docketeer."""

from __future__ import annotations

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    REGISTRY,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

HTTP_REQUESTS_TOTAL = Counter(
    "docketeer_http_requests_total",
    "Total HTTP requests handled by Docketeer API.",
    labelnames=("method", "route", "status_code"),
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "docketeer_http_request_duration_seconds",
    "HTTP request latency in seconds.",
    labelnames=("method", "route"),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0),
)

SSE_ACTIVE_CONNECTIONS = Gauge(
    "docketeer_sse_active_connections",
    "Active Server-Sent Events streams.",
    labelnames=("endpoint",),
)

RATE_LIMIT_REJECTED_TOTAL = Counter(
    "docketeer_rate_limit_rejected_total",
    "Total HTTP requests rejected due to rate limiting.",
    labelnames=("bucket",),
)

RAG_QUERIES_TOTAL = Counter(
    "docketeer_rag_queries_total",
    "Total RAG query requests processed by mode and HTTP status class.",
    labelnames=("mode", "status"),
)

RAG_QUERY_DURATION_SECONDS = Histogram(
    "docketeer_rag_query_duration_seconds",
    "End-to-end RAG query duration in seconds.",
    labelnames=("mode",),
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0),
)


def render_prometheus_metrics() -> tuple[bytes, str]:
    """Serialize all registered Prometheus metrics in text exposition format."""
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST
