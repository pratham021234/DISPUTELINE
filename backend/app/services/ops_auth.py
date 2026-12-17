from __future__ import annotations

import hashlib
import hmac

from fastapi import Depends, Request, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import Settings, get_settings
from app.services.exceptions import OpsConfigurationError, OpsUnauthorizedError

_ops_bearer_scheme = HTTPBearer(
    bearerFormat="API Key",
    description="Operations Console Bearer API key configured via OPS_API_KEY.",
    auto_error=False,
)


def extract_bearer_token(authorization_header: str | None) -> str | None:
    """Parse a strict 'Bearer <token>' Authorization header without leaking header content."""
    if not authorization_header:
        return None
    parts = authorization_header.split(" ")
    if len(parts) != 2:
        return None
    scheme, token = parts
    if scheme.lower() != "bearer":
        return None
    if not token or token != token.strip() or any(ch.isspace() for ch in token):
        return None
    return token


def verify_ops_bearer_token(
    *,
    authorization_header: str | None,
    configured_key: str | None,
) -> None:
    """Verify the Operations API key using fail-closed config and constant-time comparison.

    Security note: This shared API-key boundary is an initial development-stage access gate,
    not an enterprise IAM/SSO/RBAC system. Always keep OPS_API_KEY configured only on the
    backend environment.
    """
    expected = (configured_key or "").strip()
    if not expected:
        raise OpsConfigurationError()

    provided = extract_bearer_token(authorization_header)
    # Hash both inputs to fixed-width SHA-256 digests so hmac.compare_digest runs
    # deterministically even for malformed, empty, or varying-length headers.
    candidate_digest = hashlib.sha256((provided or "").encode("utf-8")).digest()
    expected_digest = hashlib.sha256(expected.encode("utf-8")).digest()
    digest_matches = hmac.compare_digest(candidate_digest, expected_digest)
    if provided is None or not digest_matches:
        raise OpsUnauthorizedError()


def require_ops_auth(
    request: Request,
    _bearer_credentials: HTTPAuthorizationCredentials | None = Security(_ops_bearer_scheme),
    app_settings: Settings = Depends(get_settings),
) -> None:
    """FastAPI dependency protecting all read-only Operations Console endpoints."""
    configured_secret = (
        app_settings.ops_api_key.get_secret_value()
        if app_settings.ops_api_key is not None
        else None
    )
    verify_ops_bearer_token(
        authorization_header=request.headers.get("authorization"),
        configured_key=configured_secret,
    )
