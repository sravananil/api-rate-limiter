import asyncio
import json
import logging

from app.core.logging_config import JsonFormatter
from app.core.metrics import render_prometheus_metrics
from app.main import app
from app.middleware.observability import ObservabilityMiddleware


async def invoke_asgi(*, request_id="sensitive-api-key-value"):
    messages = []
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/api/keys/sensitive-api-key-value",
        "raw_path": b"/api/keys/sensitive-api-key-value",
        "query_string": b"",
        "headers": [(b"x-request-id", request_id.encode("ascii"))],
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 8000),
        "state": {
            "api_key_authenticated": True,
            "api_key_tier": "pro",
            "rate_limit_decision": "rejected",
        },
    }

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        messages.append(message)

    async def application(inner_scope, inner_receive, inner_send):
        await inner_send(
            {"type": "http.response.start", "status": 429, "headers": []}
        )
        await inner_send(
            {"type": "http.response.body", "body": b"rate limited"}
        )

    await ObservabilityMiddleware(application)(scope, receive, send)
    return messages


def test_metrics_use_bounded_labels_and_do_not_expose_identifiers():
    asyncio.run(invoke_asgi())

    metrics, _ = render_prometheus_metrics()
    text = metrics.decode("utf-8")

    assert 'decision="rejected"' in text
    assert 'tier="pro"' in text
    assert 'credential="api_key"' in text
    assert "api_request_duration_seconds_bucket" in text
    assert "sensitive-api-key-value" not in text
    assert "owner_id" not in text
    assert "identifier" not in text


def test_request_id_is_generated_and_not_taken_from_untrusted_header(caplog):
    caplog.set_level(logging.INFO, logger="api.request")
    messages = asyncio.run(invoke_asgi())

    start = next(message for message in messages if message["type"] == "http.response.start")
    response_headers = dict(start["headers"])
    request_id = response_headers[b"x-request-id"].decode("ascii")

    assert len(request_id) == 32
    assert request_id != "sensitive-api-key-value"
    assert "sensitive-api-key-value" not in caplog.text
    assert "http_request_complete" in caplog.text


def test_json_formatter_emits_structured_context_without_exception_text():
    record = logging.LogRecord(
        name="api.request",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="request_failed",
        args=(),
        exc_info=None,
    )
    record.event_fields = {"status_code": 500, "method": "GET"}

    payload = json.loads(JsonFormatter().format(record))

    assert payload["event"] == "request_failed"
    assert payload["status_code"] == 500
    assert payload["method"] == "GET"
    assert payload["request_id"] == "-"


def test_api_data_route_is_registered_once():
    matching_routes = [
        route for route in app.routes if getattr(route, "path", None) == "/api/data"
    ]

    assert len(matching_routes) == 1
