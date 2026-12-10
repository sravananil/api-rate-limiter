import hashlib
import hmac
import secrets
from typing import Iterable


def hash_api_key(api_key: str) -> str:
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


def generate_api_key() -> str:
    return "rl_" + secrets.token_urlsafe(32)


class ApiKeyValidator:
    def __init__(self, valid_hashes: Iterable[str]):
        self.valid_hashes = frozenset(
            value.lower() for value in valid_hashes if len(value) == 64
        )

    def validate(self, api_key: str) -> bool:
        if not api_key or not self.valid_hashes:
            return False

        candidate = hash_api_key(api_key)
        return any(
            hmac.compare_digest(candidate, valid_hash)
            for valid_hash in self.valid_hashes
        )

    def identifier(self, api_key: str) -> str:
        return f"api_key:{hash_api_key(api_key)[:32]}"
