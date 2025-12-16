"""
OAuth 2.0 Security Module for MCP HTTP Gateway

Provides OAuth 2.0 / OpenID Connect authentication with support for:
- OCI Identity Domains (IDCS) - Primary
- Any OAuth 2.0 / OIDC provider with JWKS support

Features:
- JWT token validation with JWKS (JSON Web Key Set)
- Token caching and refresh
- Scope-based authorization
- Client credentials flow for machine-to-machine
- Optional bypass for local development

Environment Variables:
    MCP_OAUTH_ENABLED      - Enable/disable OAuth (default: false)
    IDCS_URL               - OCI Identity Domains URL
    OAUTH_CLIENT_ID        - OAuth client ID
    OAUTH_CLIENT_SECRET    - OAuth client secret (for client credentials)
    OAUTH_SCOPE            - Required scopes (space-separated)
    OAUTH_AUDIENCE         - Expected audience claim
    OAUTH_ISSUER           - Expected issuer (auto-detected from IDCS_URL if not set)

Usage:
    from oauth_security import oauth_middleware, get_current_user, require_scope

    # Add middleware to FastAPI
    app.middleware("http")(oauth_middleware)

    # Protect endpoints
    @app.get("/protected")
    async def protected_endpoint(user: dict = Depends(get_current_user)):
        return {"user": user}

    # Scope-based authorization
    @app.get("/admin")
    async def admin_endpoint(user: dict = Depends(require_scope("admin"))):
        return {"admin": True}
"""

from __future__ import annotations

import os
import time
import logging
import httpx
from functools import lru_cache
from typing import Optional, Dict, Any, List, Callable
from dataclasses import dataclass, field

from fastapi import HTTPException, Request, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

logger = logging.getLogger(__name__)


# =============================================================================
# Configuration
# =============================================================================

@dataclass
class OAuthConfig:
    """OAuth 2.0 configuration from environment variables"""
    enabled: bool = False
    idcs_url: Optional[str] = None
    client_id: Optional[str] = None
    client_secret: Optional[str] = None
    scope: str = ""
    audience: Optional[str] = None
    issuer: Optional[str] = None

    # JWKS caching
    jwks_cache_ttl: int = 3600  # 1 hour

    # Endpoints to exclude from auth (health checks, etc.)
    public_paths: List[str] = field(default_factory=lambda: [
        "/",
        "/health",
        "/docs",
        "/openapi.json",
        "/redoc",
    ])

    @classmethod
    def from_env(cls) -> "OAuthConfig":
        """Load configuration from environment variables"""
        idcs_url = os.getenv("IDCS_URL", "").rstrip("/")
        issuer = os.getenv("OAUTH_ISSUER") or (idcs_url if idcs_url else None)

        return cls(
            enabled=os.getenv("MCP_OAUTH_ENABLED", "false").lower() == "true",
            idcs_url=idcs_url or None,
            client_id=os.getenv("OAUTH_CLIENT_ID"),
            client_secret=os.getenv("OAUTH_CLIENT_SECRET"),
            scope=os.getenv("OAUTH_SCOPE", ""),
            audience=os.getenv("OAUTH_AUDIENCE", os.getenv("OAUTH_CLIENT_ID")),
            issuer=issuer,
            jwks_cache_ttl=int(os.getenv("OAUTH_JWKS_TTL", "3600")),
        )

    @property
    def jwks_uri(self) -> Optional[str]:
        """Get JWKS URI for OCI Identity Domains"""
        if self.idcs_url:
            return f"{self.idcs_url}/admin/v1/SigningCert/jwk"
        return None

    @property
    def token_endpoint(self) -> Optional[str]:
        """Get token endpoint for OCI Identity Domains"""
        if self.idcs_url:
            return f"{self.idcs_url}/oauth2/v1/token"
        return None

    @property
    def userinfo_endpoint(self) -> Optional[str]:
        """Get userinfo endpoint"""
        if self.idcs_url:
            return f"{self.idcs_url}/oauth2/v1/userinfo"
        return None


@lru_cache()
def get_oauth_config() -> OAuthConfig:
    """Get cached OAuth configuration"""
    config = OAuthConfig.from_env()
    if config.enabled:
        logger.info(f"OAuth enabled: issuer={config.issuer}, audience={config.audience}")
    else:
        logger.info("OAuth disabled - all requests allowed")
    return config


# =============================================================================
# JWKS (JSON Web Key Set) Management
# =============================================================================

class JWKSManager:
    """Manages JWKS fetching and caching"""

    def __init__(self, config: OAuthConfig):
        self.config = config
        self._keys: Dict[str, Any] = {}
        self._last_fetch: float = 0

    async def get_key(self, kid: str) -> Optional[Dict[str, Any]]:
        """Get a signing key by key ID"""
        # Check if cache is stale
        if time.time() - self._last_fetch > self.config.jwks_cache_ttl:
            await self._refresh_keys()

        return self._keys.get(kid)

    async def _refresh_keys(self) -> None:
        """Fetch JWKS from identity provider"""
        if not self.config.jwks_uri:
            logger.warning("No JWKS URI configured")
            return

        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(
                    self.config.jwks_uri,
                    timeout=10.0
                )
                response.raise_for_status()
                jwks = response.json()

            # Index keys by kid
            self._keys = {}
            for key in jwks.get("keys", []):
                if "kid" in key:
                    self._keys[key["kid"]] = key

            self._last_fetch = time.time()
            logger.info(f"Refreshed JWKS: {len(self._keys)} keys loaded")

        except Exception as e:
            logger.error(f"Failed to fetch JWKS: {e}")
            # Keep using old keys if available
            if not self._keys:
                raise HTTPException(
                    status_code=503,
                    detail="Unable to fetch signing keys from identity provider"
                )


# Global JWKS manager
_jwks_manager: Optional[JWKSManager] = None


def get_jwks_manager() -> JWKSManager:
    """Get global JWKS manager"""
    global _jwks_manager
    if _jwks_manager is None:
        _jwks_manager = JWKSManager(get_oauth_config())
    return _jwks_manager


# =============================================================================
# Token Validation
# =============================================================================

async def validate_token(token: str) -> Dict[str, Any]:
    """
    Validate a JWT token and return the claims.

    Validates:
    - Signature using JWKS
    - Expiration time
    - Issuer (if configured)
    - Audience (if configured)
    """
    config = get_oauth_config()

    try:
        # Import JWT library
        import jwt
        from jwt import PyJWKClient
    except ImportError:
        # Fallback: basic token introspection without local validation
        logger.warning("PyJWT not installed, using token introspection")
        return await introspect_token(token)

    try:
        # Decode header to get key ID
        unverified_header = jwt.get_unverified_header(token)
        kid = unverified_header.get("kid")

        if not kid:
            raise HTTPException(status_code=401, detail="Token missing key ID")

        # Get signing key
        jwks_manager = get_jwks_manager()
        key_data = await jwks_manager.get_key(kid)

        if not key_data:
            # Try refreshing keys
            await jwks_manager._refresh_keys()
            key_data = await jwks_manager.get_key(kid)

        if not key_data:
            raise HTTPException(status_code=401, detail="Unknown signing key")

        # Build public key
        from jwt.algorithms import RSAAlgorithm
        public_key = RSAAlgorithm.from_jwk(key_data)

        # Validate and decode token
        options = {
            "verify_signature": True,
            "verify_exp": True,
            "verify_iat": True,
        }

        # Add issuer validation if configured
        if config.issuer:
            options["verify_iss"] = True
        else:
            options["verify_iss"] = False

        # Add audience validation if configured
        if config.audience:
            options["verify_aud"] = True
        else:
            options["verify_aud"] = False

        claims = jwt.decode(
            token,
            public_key,
            algorithms=["RS256"],
            options=options,
            issuer=config.issuer,
            audience=config.audience,
        )

        return claims

    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidIssuerError:
        raise HTTPException(status_code=401, detail="Invalid token issuer")
    except jwt.InvalidAudienceError:
        raise HTTPException(status_code=401, detail="Invalid token audience")
    except jwt.InvalidSignatureError:
        raise HTTPException(status_code=401, detail="Invalid token signature")
    except jwt.DecodeError as e:
        raise HTTPException(status_code=401, detail=f"Invalid token format: {e}")
    except Exception as e:
        logger.error(f"Token validation error: {e}")
        raise HTTPException(status_code=401, detail="Token validation failed")


async def introspect_token(token: str) -> Dict[str, Any]:
    """
    Validate token using OAuth 2.0 token introspection.
    Fallback when local JWT validation is not possible.
    """
    config = get_oauth_config()

    if not config.idcs_url:
        raise HTTPException(status_code=503, detail="Token introspection not configured")

    introspect_url = f"{config.idcs_url}/oauth2/v1/introspect"

    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                introspect_url,
                data={"token": token},
                auth=(config.client_id, config.client_secret),
                timeout=10.0
            )
            response.raise_for_status()
            result = response.json()

        if not result.get("active", False):
            raise HTTPException(status_code=401, detail="Token is not active")

        return result

    except httpx.HTTPError as e:
        logger.error(f"Token introspection failed: {e}")
        raise HTTPException(status_code=503, detail="Token validation service unavailable")


# =============================================================================
# FastAPI Security Dependencies
# =============================================================================

# HTTP Bearer token extractor
security = HTTPBearer(auto_error=False)


async def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security)
) -> Optional[Dict[str, Any]]:
    """
    Get the current authenticated user from the request.

    Returns None if OAuth is disabled or request is to a public path.
    Raises HTTPException if OAuth is enabled and token is invalid.
    """
    config = get_oauth_config()

    # Check if OAuth is disabled
    if not config.enabled:
        return None

    # Check if path is public
    if request.url.path in config.public_paths:
        return None

    # Also allow /servers endpoints for health checks
    if request.url.path.startswith("/servers") and request.method == "GET":
        # Allow listing servers without auth
        if request.url.path == "/servers":
            return None

    # Require authentication
    if not credentials:
        raise HTTPException(
            status_code=401,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"}
        )

    # Validate token
    claims = await validate_token(credentials.credentials)

    # Add request metadata
    claims["_token_type"] = credentials.scheme
    claims["_request_path"] = request.url.path

    return claims


def require_scope(*required_scopes: str) -> Callable:
    """
    Dependency that requires specific OAuth scopes.

    Usage:
        @app.get("/admin")
        async def admin_endpoint(user: dict = Depends(require_scope("admin", "write"))):
            ...
    """
    async def scope_checker(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        if user is None:
            # OAuth disabled
            return {}

        # Get scopes from token
        token_scopes = set()

        # OCI Identity Domains uses 'scope' claim
        scope_claim = user.get("scope", user.get("scp", ""))
        if isinstance(scope_claim, str):
            token_scopes = set(scope_claim.split())
        elif isinstance(scope_claim, list):
            token_scopes = set(scope_claim)

        # Check required scopes
        required = set(required_scopes)
        if not required.issubset(token_scopes):
            missing = required - token_scopes
            raise HTTPException(
                status_code=403,
                detail=f"Missing required scopes: {', '.join(missing)}"
            )

        return user

    return scope_checker


# =============================================================================
# FastAPI Middleware
# =============================================================================

async def oauth_middleware(request: Request, call_next):
    """
    OAuth 2.0 middleware for FastAPI.

    Validates Bearer tokens on protected endpoints.
    """
    config = get_oauth_config()

    # Skip if OAuth disabled
    if not config.enabled:
        return await call_next(request)

    # Skip public paths
    if request.url.path in config.public_paths:
        return await call_next(request)

    # Skip if path starts with public prefix
    public_prefixes = ["/docs", "/openapi", "/redoc"]
    if any(request.url.path.startswith(p) for p in public_prefixes):
        return await call_next(request)

    # Continue to endpoint (let Depends handle auth)
    return await call_next(request)


# =============================================================================
# Client Credentials Flow (Machine-to-Machine)
# =============================================================================

class OAuth2ClientCredentials:
    """
    OAuth 2.0 Client Credentials flow for machine-to-machine communication.

    Used by MCP clients to obtain access tokens for calling the gateway.
    """

    def __init__(self, config: Optional[OAuthConfig] = None):
        self.config = config or get_oauth_config()
        self._access_token: Optional[str] = None
        self._token_expiry: float = 0

    async def get_token(self) -> str:
        """Get a valid access token, refreshing if needed"""
        # Check if current token is still valid (with 60s buffer)
        if self._access_token and time.time() < self._token_expiry - 60:
            return self._access_token

        # Get new token
        await self._refresh_token()
        return self._access_token

    async def _refresh_token(self) -> None:
        """Fetch a new access token using client credentials"""
        if not self.config.token_endpoint:
            raise ValueError("Token endpoint not configured")

        if not self.config.client_id or not self.config.client_secret:
            raise ValueError("Client credentials not configured")

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    self.config.token_endpoint,
                    data={
                        "grant_type": "client_credentials",
                        "scope": self.config.scope,
                    },
                    auth=(self.config.client_id, self.config.client_secret),
                    timeout=10.0
                )
                response.raise_for_status()
                token_data = response.json()

            self._access_token = token_data["access_token"]
            # Calculate expiry (default 1 hour if not specified)
            expires_in = token_data.get("expires_in", 3600)
            self._token_expiry = time.time() + expires_in

            logger.info(f"Obtained new access token, expires in {expires_in}s")

        except Exception as e:
            logger.error(f"Failed to obtain access token: {e}")
            raise HTTPException(
                status_code=503,
                detail="Failed to obtain access token from identity provider"
            )

    def get_auth_header(self) -> Dict[str, str]:
        """Get Authorization header for HTTP requests (sync version)"""
        if self._access_token and time.time() < self._token_expiry - 60:
            return {"Authorization": f"Bearer {self._access_token}"}
        return {}


# Global client credentials handler
_client_credentials: Optional[OAuth2ClientCredentials] = None


def get_client_credentials() -> OAuth2ClientCredentials:
    """Get global client credentials handler"""
    global _client_credentials
    if _client_credentials is None:
        _client_credentials = OAuth2ClientCredentials()
    return _client_credentials


# =============================================================================
# Status and Diagnostics
# =============================================================================

def get_oauth_status() -> Dict[str, Any]:
    """Get OAuth 2.0 configuration status"""
    config = get_oauth_config()

    return {
        "enabled": config.enabled,
        "provider": "OCI Identity Domains" if config.idcs_url else "Not configured",
        "issuer": config.issuer,
        "audience": config.audience,
        "jwks_uri": config.jwks_uri,
        "has_client_id": bool(config.client_id),
        "has_client_secret": bool(config.client_secret),
        "required_scopes": config.scope.split() if config.scope else [],
        "public_paths": config.public_paths,
    }


async def test_oauth_connectivity() -> Dict[str, Any]:
    """Test OAuth provider connectivity"""
    config = get_oauth_config()

    if not config.enabled:
        return {"status": "disabled", "message": "OAuth is not enabled"}

    results = {
        "status": "ok",
        "tests": {}
    }

    # Test JWKS endpoint
    if config.jwks_uri:
        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(config.jwks_uri, timeout=5.0)
                results["tests"]["jwks"] = {
                    "status": "ok" if response.status_code == 200 else "error",
                    "status_code": response.status_code,
                }
        except Exception as e:
            results["tests"]["jwks"] = {"status": "error", "error": str(e)}
            results["status"] = "degraded"

    # Test token endpoint (if client credentials configured)
    if config.token_endpoint and config.client_id and config.client_secret:
        try:
            creds = get_client_credentials()
            await creds.get_token()
            results["tests"]["token_endpoint"] = {"status": "ok"}
        except Exception as e:
            results["tests"]["token_endpoint"] = {"status": "error", "error": str(e)}
            results["status"] = "degraded"

    return results
