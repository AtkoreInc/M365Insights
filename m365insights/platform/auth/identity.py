"""Authentication services.

ADR-0004 mandates two separate identities with two separate flows:
  1. Portal sign-in  - delegated, authorization code + PKCE, user-scoped.
  2. Data collection - application, client credentials, unattended, read-only.

The portal sign-in identity is never used to read reporting data.

MSAL is imported lazily so that storage, reporting and export layers remain
importable and testable without the dependency present.
"""
from __future__ import annotations

import logging
import threading
from typing import Any

log = logging.getLogger(__name__)

GRAPH_DEFAULT_SCOPE = ["https://graph.microsoft.com/.default"]


def _msal():
    try:
        import msal  # noqa: WPS433
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError(
            "msal is required for authentication. Install with: pip install msal"
        ) from exc
    return msal


class CollectionIdentity:
    """Identity 2 - client credentials for unattended collection.

    Certificate credentials are preferred over client secrets (ADR-0004).
    Tokens are held in memory only and never persisted or logged.
    """

    def __init__(self, tenant_id: str, client_id: str, *,
                 certificate: dict[str, Any] | None = None,
                 client_secret: str | None = None) -> None:
        if not certificate and not client_secret:
            raise ValueError("A certificate or client secret is required")
        if client_secret and not certificate:
            log.warning(
                "Using a client secret. ADR-0004 requires migration to "
                "certificate credentials before production use."
            )
        self.tenant_id = tenant_id
        self.client_id = client_id
        self._certificate = certificate
        self._client_secret = client_secret
        self._app = None
        self._lock = threading.Lock()

    @property
    def authority(self) -> str:
        return f"https://login.microsoftonline.com/{self.tenant_id}"

    def _application(self):
        if self._app is None:
            with self._lock:
                if self._app is None:
                    self._app = _msal().ConfidentialClientApplication(
                        client_id=self.client_id,
                        authority=self.authority,
                        client_credential=self._certificate or self._client_secret,
                    )
        return self._app

    def token(self) -> str:
        """Acquire a token, using MSAL's in-memory cache."""
        result = self._application().acquire_token_for_client(scopes=GRAPH_DEFAULT_SCOPE)
        if "access_token" not in result:
            # Never log the raw result; it can carry sensitive material.
            raise RuntimeError(
                f"Token acquisition failed: {result.get('error', 'unknown_error')}"
            )
        return result["access_token"]


class PortalIdentity:
    """Identity 1 - delegated sign-in. Establishes who the user is, nothing more.

    Uses MSAL's auth code flow helpers rather than assembling the request by
    hand: MSAL owns the state, nonce and PKCE verifier together, which removes
    a class of mismatch errors between the authorization and token requests.

    Graph permissions are deliberately minimal: sign-in and basic profile.
    """

    MINIMAL_SCOPES = ["User.Read"]

    def __init__(self, tenant_id: str, client_id: str, client_secret: str,
                 redirect_uri: str) -> None:
        self.tenant_id = tenant_id
        self.client_id = client_id
        self._client_secret = client_secret
        self.redirect_uri = redirect_uri

    @property
    def authority(self) -> str:
        return f"https://login.microsoftonline.com/{self.tenant_id}"

    def _application(self):
        return _msal().ConfidentialClientApplication(
            client_id=self.client_id,
            authority=self.authority,
            client_credential=self._client_secret,
        )

    def begin_flow(self) -> dict:
        """Start sign-in. Returns the flow dict, which the caller stores in
        the session and hands back to `redeem_flow`."""
        return self._application().initiate_auth_code_flow(
            scopes=self.MINIMAL_SCOPES,
            redirect_uri=self.redirect_uri,
        )

    def redeem_flow(self, flow: dict, auth_response: dict) -> dict:
        """Complete sign-in and return the ID token claims."""
        result = self._application().acquire_token_by_auth_code_flow(
            flow, auth_response
        )
        if "id_token_claims" not in result:
            # Never log the raw result; it can carry tokens.
            raise RuntimeError(
                f"Sign-in failed: {result.get('error', 'unknown_error')} - "
                f"{str(result.get('error_description', ''))[:200]}"
            )
        return result["id_token_claims"]
