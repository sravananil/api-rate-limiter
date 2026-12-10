import logging
import time
import uuid

from app.core.logging_config import request_id_context
from app.core.metrics import record_http_request


logger = logging.getLogger("api.request")


class ObservabilityMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        request_id = uuid.uuid4().hex
        state = scope.setdefault("state", {})
        state["request_id"] = request_id
        request_token = request_id_context.set(request_id)
        status_code = 500
        started = time.perf_counter()

        async def send_with_request_id(message):
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", request_id.encode("ascii")))
                message = {**message, "headers": headers}
            await send(message)

        failed = False
        try:
            await self.app(scope, receive, send_with_request_id)
        except Exception as exc:
            failed = True
            logger.error(
                "http_request_failed",
                extra={
                    "event_fields": {
                        "method": scope.get("method", "OTHER"),
                        "exception_type": type(exc).__name__,
                    }
                },
            )
            raise
        finally:
            duration_seconds = time.perf_counter() - started
            decision = state.get("rate_limit_decision")
            if failed and decision is None:
                decision = "other"
            tier = state.get("api_key_tier")
            authenticated_api_key = bool(state.get("api_key_authenticated"))

            if path != "/metrics":
                record_http_request(
                    method=scope.get("method", "OTHER"),
                    status_code=status_code,
                    decision=decision,
                    tier=tier,
                    authenticated_api_key=authenticated_api_key,
                    duration_seconds=duration_seconds,
                )
                logger.info(
                    "http_request_complete",
                    extra={
                        "event_fields": {
                            "method": scope.get("method", "OTHER"),
                            "status_code": status_code,
                            "decision": decision or "other",
                            "tier": tier or "unknown",
                            "duration_ms": round(duration_seconds * 1000, 3),
                        }
                    },
                )
            request_id_context.reset(request_token)
