"""Application errors. No web-framework imports: any layer may raise these."""


class AppError(Exception):
    status = 500
    title = "Application error"
    code = "app_error"

    def __init__(self, detail=None, errors=None):
        self.detail = detail or self.title
        self.errors = errors or []
        super().__init__(self.detail)


class ValidationFailed(AppError):
    status = 422
    title = "Validation failed"
    code = "validation_failed"


class NotFound(AppError):
    status = 404
    title = "Resource not found"
    code = "not_found"


class Conflict(AppError):
    status = 409
    title = "Request conflicts with current state"
    code = "conflict"


class InvalidCode(AppError):
    """A verification or reset code that is wrong, expired, used up or never issued (400).
    One message for every reason, so a caller learns nothing about which."""
    status = 400
    title = "Invalid or expired code"
    code = "invalid_code"


class Unauthorized(AppError):
    """No valid access token (401). `bearer_error` becomes the RFC 6750 error code."""
    status = 401
    title = "Authentication required"
    code = "unauthorized"

    def __init__(self, detail=None, errors=None, bearer_error=None):
        super().__init__(detail, errors)
        self.bearer_error = bearer_error  # None when no token was sent at all


class Forbidden(AppError):
    """Logged in, but not allowed to do this (403)."""
    status = 403
    title = "Forbidden"
    code = "forbidden"


class InsufficientScope(Forbidden):
    """The token is valid but does not carry the scope this endpoint needs (403)."""
    title = "Insufficient scope"
    code = "insufficient_scope"

    def __init__(self, scope):
        super().__init__(f"This request needs the '{scope}' scope")
        self.scope = scope


class OAuthError(AppError):
    """An error from the token or revocation endpoint, in RFC 6749 section 5.2 format."""
    code = "oauth_error"

    def __init__(self, error, description, status=400):
        super().__init__(description)
        self.error = error
        self.status = status


class AuthorizeRequestError(Exception):
    """Bad /oauth/authorize request. With a redirect_uri the client is sent back
    with the error; without one the error page is shown (never redirect to an
    unverified address)."""

    def __init__(self, error, description, redirect_uri=None, state=None):
        super().__init__(description)
        self.error = error
        self.description = description
        self.redirect_uri = redirect_uri
        self.state = state
