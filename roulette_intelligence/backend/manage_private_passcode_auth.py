import base64
import hashlib
import hmac
import json
import re
import time
from typing import Any

from configure_app_paths_and_settings import (
    get_access_passcode,
    get_auth_signing_secret,
    is_passcode_auth_enabled,
)


TOKEN_TTL_SECONDS = 30 * 24 * 60 * 60

PUBLIC_API_PATHS: set[str] = {
    "/api/health",
    "/api/auth/status",
    "/api/auth/login",
    "/api/auth/logout",
}


def _encode_base64url(raw_bytes: bytes) -> str:
    return base64.urlsafe_b64encode(raw_bytes).rstrip(b"=").decode("ascii")


def _decode_base64url(encoded_text: str) -> bytes:
    padding_needed = (-len(encoded_text)) % 4
    padded_text = encoded_text + ("=" * padding_needed)
    return base64.urlsafe_b64decode(padded_text.encode("ascii"))


def sanitize_display_name(display_name: str | None, default_name: str = "team_member") -> str:
    if not display_name:
        return default_name
    cleaned_name = re.sub(r"\s+", " ", str(display_name)).strip()
    if not cleaned_name:
        return default_name
    return cleaned_name[:64]


def verify_team_passcode(provided_passcode: str) -> bool:
    expected_passcode = get_access_passcode()
    if not expected_passcode:
        return True
    provided_text = str(provided_passcode or "")
    return hmac.compare_digest(
        provided_text.encode("utf-8"),
        expected_passcode.encode("utf-8"),
    )


def create_signed_auth_token(
    username: str,
    ttl_seconds: int = TOKEN_TTL_SECONDS,
) -> tuple[str, int, int]:
    issued_at = int(time.time())
    expires_at = issued_at + max(60, int(ttl_seconds))
    payload = {
        "username": sanitize_display_name(username),
        "issued_at": issued_at,
        "expires_at": expires_at,
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_segment = _encode_base64url(payload_bytes)

    signing_secret = get_auth_signing_secret().encode("utf-8")
    signature_bytes = hmac.new(
        signing_secret,
        payload_segment.encode("ascii"),
        hashlib.sha256,
    ).digest()
    signature_segment = _encode_base64url(signature_bytes)
    return f"{payload_segment}.{signature_segment}", issued_at, expires_at


def verify_signed_auth_token(token: str | None) -> dict[str, Any] | None:
    if not token or not isinstance(token, str):
        return None
    token_text = token.strip()
    if "." not in token_text:
        return None

    parts = token_text.split(".", 1)
    if len(parts) != 2 or not parts[0] or not parts[1]:
        return None
    payload_segment, provided_signature_segment = parts

    signing_secret = get_auth_signing_secret().encode("utf-8")
    expected_signature_bytes = hmac.new(
        signing_secret,
        payload_segment.encode("ascii"),
        hashlib.sha256,
    ).digest()
    expected_signature_segment = _encode_base64url(expected_signature_bytes)

    if not hmac.compare_digest(
        provided_signature_segment.encode("ascii"),
        expected_signature_segment.encode("ascii"),
    ):
        return None

    try:
        payload_bytes = _decode_base64url(payload_segment)
        payload = json.loads(payload_bytes.decode("utf-8"))
    except Exception:
        return None

    if not isinstance(payload, dict):
        return None

    username = payload.get("username")
    issued_at = payload.get("issued_at")
    expires_at = payload.get("expires_at")
    if (
        not isinstance(username, str)
        or not username.strip()
        or not isinstance(issued_at, int)
        or not isinstance(expires_at, int)
    ):
        return None

    if int(time.time()) > expires_at:
        return None

    return {
        "username": username,
        "issued_at": issued_at,
        "expires_at": expires_at,
    }


def extract_token_from_headers_or_query(
    authorization_header: str | None,
    query_token: str | None,
) -> str | None:
    if authorization_header and isinstance(authorization_header, str):
        header_text = authorization_header.strip()
        if header_text.lower().startswith("bearer "):
            bearer_token = header_text[7:].strip()
            if bearer_token:
                return bearer_token

    if query_token and isinstance(query_token, str):
        cleaned_query_token = query_token.strip()
        if cleaned_query_token:
            return cleaned_query_token

    return None


def is_public_api_path(request_path: str) -> bool:
    normalized_path = request_path.rstrip("/") or "/"
    return normalized_path in PUBLIC_API_PATHS


def check_request_auth_payload(
    authorization_header: str | None,
    query_token: str | None,
) -> tuple[bool, dict[str, Any] | None]:
    if not is_passcode_auth_enabled():
        return True, {"username": "local_operator", "issued_at": 0, "expires_at": 0}

    extracted_token = extract_token_from_headers_or_query(authorization_header, query_token)
    verified_payload = verify_signed_auth_token(extracted_token)
    if verified_payload is None:
        return False, None
    return True, verified_payload
