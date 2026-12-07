"""One place that turns every failure into a response.
- Normal API errors: RFC 9457 application/problem+json.
- /oauth/token and /oauth/revoke errors: RFC 6749 format {"error", "error_description"},
  because OAuth clients and libraries expect exactly that.
- 401/403 for access tokens carry RFC 6750 WWW-Authenticate headers."""
import logging

from flask import g, jsonify
from werkzeug.exceptions import HTTPException

from app.errors import AppError, InsufficientScope, OAuthError, Unauthorized

log = logging.getLogger(__name__)
REALM = "enrollment-api"


def problem(status, title, detail, code, errors=None):
    body = {
        "type": "/problems/" + code.replace("_", "-"),
        "title": title,
        "status": status,
        "detail": detail,
        "requestId": getattr(g, "request_id", None),
    }
    if errors:
        body["errors"] = errors
    response = jsonify(body)
    response.status_code = status
    response.mimetype = "application/problem+json"
    return response


def _bearer_challenge(e):
    if isinstance(e, InsufficientScope):
        return f'Bearer realm="{REALM}", error="insufficient_scope", scope="{e.scope}"'
    if isinstance(e, Unauthorized):
        challenge = f'Bearer realm="{REALM}"'
        if e.bearer_error:  # only when a token was sent and was bad (RFC 6750)
            challenge += f', error="{e.bearer_error}", error_description="{e.detail}"'
        return challenge
    return None


def register_error_handlers(app):
    @app.errorhandler(OAuthError)
    def handle_oauth_error(e):
        response = jsonify({"error": e.error, "error_description": e.detail,
                            "requestId": getattr(g, "request_id", None)})
        response.status_code = e.status
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
        if e.status == 401:
            response.headers["WWW-Authenticate"] = f'Basic realm="{REALM}"'
        return response

    @app.errorhandler(AppError)
    def handle_app_error(e):
        response = problem(e.status, e.title, e.detail, e.code, e.errors)
        challenge = _bearer_challenge(e)
        if challenge:
            response.headers["WWW-Authenticate"] = challenge
        return response

    @app.errorhandler(HTTPException)
    def handle_http_error(e):  # unknown URL, wrong method, body too large...
        return problem(e.code, e.name, e.description, e.name.lower().replace(" ", "_"))

    @app.errorhandler(Exception)
    def handle_unexpected(e):
        log.exception("unhandled error")  # full stack trace goes to the log only
        return problem(500, "Internal server error", "Something went wrong", "internal_error")
