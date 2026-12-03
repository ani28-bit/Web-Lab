"""Flask decorators: read the Bearer token, load the user, check the role."""
from functools import wraps

from flask import current_app, g, request

from app.errors import Forbidden, Unauthorized


def _bearer_token():
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise Unauthorized("Send an 'Authorization: Bearer <token>' header")
    return token.strip()


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        g.current_user = current_app.extensions["auth_service"].authenticate(_bearer_token())
        return view(*args, **kwargs)
    return wrapper


def roles_required(*roles):
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapper(*args, **kwargs):
            if g.current_user.role not in roles:
                raise Forbidden("You do not have permission to perform this action")
            return view(*args, **kwargs)
        return wrapper
    return decorator


def current_user():
    return g.current_user
