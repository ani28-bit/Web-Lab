"""Flask decorator for protected endpoints: Bearer token, scope, role."""
from functools import wraps

from flask import current_app, g, request

from app.errors import Forbidden, InsufficientScope, Unauthorized


def _bearer_token():
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise Unauthorized("Send an 'Authorization: Bearer <access token>' header")
    return token.strip()


def protected(scope, roles=None, allow_client=False):
    """401 without a valid token, 403 without the scope or role.

    scope        the OAuth scope the token must carry
    roles        if given, the user must also have one of these roles
    allow_client let an app-only token (client_credentials) through
    """
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            principal = current_app.extensions["oauth_service"].authenticate_access_token(_bearer_token())
            g.principal = principal
            if scope not in principal.scopes:
                raise InsufficientScope(scope)
            if principal.is_client_only and not allow_client:
                raise Forbidden("This endpoint needs a token issued for a user")
            if roles and principal.user and principal.user.role not in roles:
                raise Forbidden("You do not have permission to perform this action")
            return view(*args, **kwargs)
        return wrapper
    return decorator


def current_user():
    return g.principal.user
