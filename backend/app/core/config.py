import ipaddress
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import List, Optional

from dotenv import load_dotenv
from sqlalchemy.engine import URL


load_dotenv()


def _csv(value: str) -> List[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def _secret(name: str) -> Optional[str]:
    secret_file = os.getenv(f"{name}_FILE")
    if secret_file:
        try:
            return Path(secret_file).read_text(encoding="utf-8").strip()
        except OSError:
            raise ValueError(f"Unable to read required secret file for {name}.") from None
    return os.getenv(name)


@dataclass(frozen=True)
class Settings:
    app_env: str
    redis_host: str
    redis_port: int
    redis_db: int
    redis_password: Optional[str]
    redis_fail_mode: str
    database_url: str
    postgres_host: str
    cors_origins: List[str]
    trusted_proxies: List[str]
    valid_api_key_hashes: frozenset[str]
    admin_reset_token: Optional[str]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    app_env = os.getenv("APP_ENV", "development").strip().lower()
    if app_env not in {"development", "test", "production"}:
        raise ValueError("APP_ENV must be development, test, or production.")

    postgres_password = _secret("POSTGRES_PASSWORD")
    redis_password = _secret("REDIS_PASSWORD")
    admin_reset_token = _secret("ADMIN_RESET_TOKEN")
    required_secrets = {
        "POSTGRES_PASSWORD": postgres_password,
        "REDIS_PASSWORD": redis_password,
        "ADMIN_RESET_TOKEN": admin_reset_token,
    }
    if app_env == "production":
        missing = [name for name, value in required_secrets.items() if not value]
        if missing:
            raise ValueError(
                "Missing required production environment variables: "
                + ", ".join(missing)
            )
        if len(admin_reset_token or "") < 32:
            raise ValueError("ADMIN_RESET_TOKEN must contain at least 32 characters.")

    fail_mode = os.getenv("REDIS_FAIL_MODE", "open").strip().lower()
    if fail_mode not in {"open", "closed"}:
        raise ValueError("REDIS_FAIL_MODE must be either 'open' or 'closed'.")

    postgres_host = os.getenv("POSTGRES_HOST", "127.0.0.1")
    postgres_port = int(os.getenv("POSTGRES_PORT", "5432"))
    postgres_db = os.getenv("POSTGRES_DB", "rate_limiter")
    postgres_user = os.getenv("POSTGRES_USER", "ratelimiter")
    database_url = os.getenv("DATABASE_URL") or URL.create(
        "postgresql+psycopg2",
        username=postgres_user,
        password=postgres_password or None,
        host=postgres_host,
        port=postgres_port,
        database=postgres_db,
    ).render_as_string(hide_password=False)

    proxy_value = os.getenv("TRUSTED_PROXIES", "")
    configured_hashes = _csv(os.getenv("VALID_API_KEY_HASHES", ""))
    if any(not re.fullmatch(r"[0-9a-fA-F]{64}", value) for value in configured_hashes):
        raise ValueError(
            "VALID_API_KEY_HASHES must contain comma-separated SHA-256 hex digests."
        )
    valid_hashes = frozenset(value.lower() for value in configured_hashes)
    cors_value = os.getenv("CORS_ORIGINS", "http://localhost:3000")

    return Settings(
        app_env=app_env,
        redis_host=os.getenv("REDIS_HOST", "127.0.0.1"),
        redis_port=int(os.getenv("REDIS_PORT", "6379")),
        redis_db=int(os.getenv("REDIS_DB", "0")),
        redis_password=redis_password or None,
        redis_fail_mode=fail_mode,
        database_url=database_url,
        postgres_host=postgres_host,
        cors_origins=_csv(cors_value),
        trusted_proxies=_csv(proxy_value),
        valid_api_key_hashes=valid_hashes,
        admin_reset_token=admin_reset_token or None,
    )


def clear_settings_cache() -> None:
    get_settings.cache_clear()


def ip_matches_trusted_proxy(address: str, trusted_proxies: List[str]) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False

    for entry in trusted_proxies:
        try:
            network = ipaddress.ip_network(entry, strict=False)
            if ip in network:
                return True
        except ValueError:
            continue

    return False