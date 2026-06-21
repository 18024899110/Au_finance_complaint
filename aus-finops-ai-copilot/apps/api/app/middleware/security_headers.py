"""
Security response headers middleware.

Adds HTTP security headers required for Australian financial services compliance
(APRA CPS 234, OWASP recommendations) to every API response.

Headers added:
- X-Content-Type-Options: prevents MIME-type sniffing
- X-Frame-Options: blocks clickjacking via iframe embedding
- Strict-Transport-Security: enforces HTTPS (production only)
- Referrer-Policy: limits referrer leakage
- Permissions-Policy: disables unused browser features
- Content-Security-Policy: restricts resource loading for API responses
"""
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.config import get_settings


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)

        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = (
            "geolocation=(), microphone=(), camera=()"
        )
        response.headers["Content-Security-Policy"] = "default-src 'none'"

        settings = get_settings()
        if settings.environment == "production":
            response.headers["Strict-Transport-Security"] = (
                "max-age=63072000; includeSubDomains; preload"
            )

        return response
