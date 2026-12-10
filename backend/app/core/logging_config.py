import contextvars
import json
import logging
import logging.config
from datetime import datetime, timezone


request_id_context: contextvars.ContextVar[str] = contextvars.ContextVar(
    "request_id",
    default="-",
)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
            "request_id": request_id_context.get(),
        }

        fields = getattr(record, "event_fields", None)
        if isinstance(fields, dict):
            payload.update(fields)
        if record.exc_info:
            payload["exception_type"] = record.exc_info[0].__name__
        return json.dumps(payload, separators=(",", ":"), default=str)


def configure_logging() -> None:
    handler = {
        "class": "logging.StreamHandler",
        "level": "INFO",
        "formatter": "structured",
        "stream": "ext://sys.stdout",
    }
    logging.config.dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "formatters": {
                "structured": {"()": "app.core.logging_config.JsonFormatter"},
            },
            "handlers": {"structured": handler},
            "root": {"handlers": ["structured"], "level": "INFO"},
            "loggers": {
                "uvicorn": {
                    "handlers": ["structured"],
                    "level": "INFO",
                    "propagate": False,
                },
                "uvicorn.error": {
                    "handlers": ["structured"],
                    "level": "INFO",
                    "propagate": False,
                },
                "uvicorn.access": {
                    "handlers": ["structured"],
                    "level": "WARNING",
                    "propagate": False,
                },
            },
        }
    )
