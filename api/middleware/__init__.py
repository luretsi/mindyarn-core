"""API middleware package.

Middleware is applied in ``api.main.create_app`` in the following order
(outermost → innermost, i.e. the first listed wraps all others):

1. TrustedHostMiddleware  (FastAPI built-in, non-dev only)
2. CORSMiddleware          (FastAPI built-in)
3. RequestLoggingMiddleware (logs every request/response with trace IDs)
4. AuthMiddleware           (validates JWT bearer tokens on protected routes)

Public re-exports
-----------------
- :class:`AuthMiddleware`
- :class:`RequestLoggingMiddleware`
"""

from __future__ import annotations

from api.middleware.auth import AuthMiddleware
from api.middleware.logging import RequestLoggingMiddleware

__all__ = ["AuthMiddleware", "RequestLoggingMiddleware"]
