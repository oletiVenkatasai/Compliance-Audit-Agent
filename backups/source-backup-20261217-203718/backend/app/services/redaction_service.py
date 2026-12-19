"""Credential and secret redaction utilities applied before all Hindsight operations."""

import re
from typing import Any, Dict, Optional

from app.config import _is_real_secret, get_settings

REDACTED_PLACEHOLDER = "[REDACTED]"

_SENSITIVE_KEY_NAMES = {
    "api_key",
    "apikey",
    "password",
    "passwd",
    "pwd",
    "secret",
    "secret_key",
    "access_token",
    "refresh_token",
    "auth_token",
    "token",
    "private_key",
    "client_secret",
    "authorization",
    "credential",
    "credentials",
    "mysql_password",
    "groq_api_key",
    "hindsight_api_key",
    "db_password",
}

_PEM_BLOCK_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
    re.IGNORECASE,
)
_URI_CREDS_RE = re.compile(
    r"([a-zA-Z][a-zA-Z0-9+.-]*://[^\s:/@]+:)([^\s@]+)(@)"
)
_BEARER_RE = re.compile(
    r"\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{6,}",
    re.IGNORECASE,
)
_KNOWN_TOKEN_RE = re.compile(
    r"\b(?:gsk|hsk)_[A-Za-z0-9_-]{6,}\b"
    r"|\bsk-(?:proj-|live-|test-)?[A-Za-z0-9_-]{12,}\b"
    r"|\bgh[pousr]_[A-Za-z0-9]{12,}\b"
    r"|\bAKIA[0-9A-Z]{16}\b"
    r"|\bxox[baprs]-[A-Za-z0-9-]{10,}\b"
)
_JWT_RE = re.compile(
    r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b"
)
_KV_QUOTED_SECRET_RE = re.compile(
    r"(?P<prefix>(?:['\"])?"
    r"[A-Za-z0-9_]*(?:API_KEY|APIKEY|PASSWORD|PASSWD|PWD|SECRET|TOKEN|ACCESS_TOKEN|REFRESH_TOKEN|AUTH_TOKEN|PRIVATE_KEY|CLIENT_SECRET)"
    r"(?:['\"])?\s*(?:=|:)\s*)"
    r"(?P<quote>['\"])(?P<value>.*?)(?P=quote)",
    re.IGNORECASE,
)
_KV_SECRET_RE = re.compile(
    r"(?P<prefix>(?:['\"])?"
    r"[A-Za-z0-9_]*(?:API_KEY|APIKEY|PASSWORD|PASSWD|PWD|SECRET|TOKEN|ACCESS_TOKEN|REFRESH_TOKEN|AUTH_TOKEN|PRIVATE_KEY|CLIENT_SECRET)"
    r"(?:['\"])?\s*(?:=|:)\s*(?:['\"])?)"
    r"(?P<value>[^\s,;'\"}]+)"
    r"(?P<suffix>['\"]?)",
    re.IGNORECASE,
)


def _runtime_secret_values() -> list[str]:
    """Collect active configured secret values so they can never be emitted."""
    settings = get_settings()
    candidates = [
        settings.MYSQL_PASSWORD,
        settings.GROQ_API_KEY,
        settings.HINDSIGHT_API_KEY,
    ]
    values: list[str] = []
    for secret in candidates:
        if _is_real_secret(secret):
            raw = secret.get_secret_value().strip()
            if len(raw) >= 6:
                values.append(raw)
    return values


def redact_credentials(text: Optional[str]) -> str:
    """Redact API keys, passwords, tokens, and connection secrets from text."""
    if not text:
        return ""

    sanitized = _PEM_BLOCK_RE.sub("[REDACTED_PRIVATE_KEY]", text)
    sanitized = _URI_CREDS_RE.sub(rf"\1{REDACTED_PLACEHOLDER}\3", sanitized)
    sanitized = _KV_QUOTED_SECRET_RE.sub(
        lambda m: f"{m.group('prefix')}{m.group('quote')}{REDACTED_PLACEHOLDER}{m.group('quote')}",
        sanitized,
    )
    sanitized = _KV_SECRET_RE.sub(
        lambda m: f"{m.group('prefix')}{REDACTED_PLACEHOLDER}{m.group('suffix')}",
        sanitized,
    )
    sanitized = _BEARER_RE.sub(
        lambda m: f"{m.group(1)} {REDACTED_PLACEHOLDER}",
        sanitized,
    )
    sanitized = _KNOWN_TOKEN_RE.sub(REDACTED_PLACEHOLDER, sanitized)
    sanitized = _JWT_RE.sub(REDACTED_PLACEHOLDER, sanitized)

    for secret_value in _runtime_secret_values():
        if secret_value in sanitized:
            sanitized = sanitized.replace(secret_value, REDACTED_PLACEHOLDER)

    return sanitized


def redact_mapping(metadata: Optional[Dict[str, Any]]) -> Optional[Dict[str, str]]:
    """Return a string-valued metadata dictionary with all secret keys/values redacted."""
    if not metadata:
        return None
    cleaned: Dict[str, str] = {}
    for key, value in metadata.items():
        key_str = str(key)
        normalized = key_str.strip().lower().replace("-", "_")
        if normalized in _SENSITIVE_KEY_NAMES or any(
            token in normalized for token in ("password", "secret", "api_key", "private_key", "token")
        ):
            cleaned[key_str] = REDACTED_PLACEHOLDER
        else:
            cleaned[key_str] = redact_credentials(str(value))
    return cleaned


def redact_sensitive_data(value: Any) -> Any:
    """Recursively redact credential-like values in API response structures."""
    if isinstance(value, str):
        return redact_credentials(value)
    if isinstance(value, dict):
        cleaned: Dict[str, Any] = {}
        for key, item in value.items():
            key_str = str(key)
            normalized = key_str.strip().lower().replace("-", "_")
            if normalized in _SENSITIVE_KEY_NAMES or any(
                token in normalized
                for token in ("password", "secret", "api_key", "private_key", "token")
            ):
                cleaned[key_str] = REDACTED_PLACEHOLDER
            else:
                cleaned[key_str] = redact_sensitive_data(item)
        return cleaned
    if isinstance(value, (list, tuple, set)):
        return [redact_sensitive_data(item) for item in value]
    return value


def contains_sensitive_credentials(text: str) -> bool:
    """Return True if raw unredacted credentials are detected in text."""
    if not text:
        return False
    return redact_credentials(text) != text
