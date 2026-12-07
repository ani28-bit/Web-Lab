"""OAuth 2.0 endpoints: /oauth/authorize, /oauth/token, /oauth/revoke, and discovery metadata."""
import base64
import binascii
from urllib.parse import parse_qsl, unquote_plus, urlencode, urlparse, urlunparse

from flask import Blueprint, current_app, jsonify, make_response, redirect, render_template, request
from itsdangerous import BadSignature, SignatureExpired

from app.domain.oauth import SCOPES
from app.errors import AuthorizeRequestError, OAuthError
from app.services.oauth_service import GRANT_CLIENT, GRANT_CODE, GRANT_PASSWORD, GRANT_REFRESH

import logging

log = logging.getLogger(__name__)

bp = Blueprint("oauth", __name__, url_prefix="/oauth")
meta_bp = Blueprint("oauth_metadata", __name__)

FORM_MAX_AGE = 600  # seconds a login form stays valid


def _service():
    return current_app.extensions["oauth_service"]


def _signer():
    return current_app.extensions["form_signer"]


# ------------------------------------------------------------------ client authentication
def _client_credentials(form):
    """HTTP Basic (client_secret_basic) first, then client_id/client_secret in the body."""
    header = request.headers.get("Authorization", "")
    if header.lower().startswith("basic "):
        try:
            decoded = base64.b64decode(header[6:].strip(), validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError):
            raise OAuthError("invalid_client", "Malformed Basic authorization header", 401) from None
        client_id, _, secret = decoded.partition(":")
        return unquote_plus(client_id), unquote_plus(secret)
    return form.get("client_id"), form.get("client_secret")


# ------------------------------------------------------------------ /oauth/token
@bp.post("/token")
def token():
    form = request.form  # RFC 6749: application/x-www-form-urlencoded
    client = _service().authenticate_client(*_client_credentials(form))
    result = _service().token(client, form.to_dict())
    response = jsonify(result)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return response


# ------------------------------------------------------------------ /oauth/revoke (RFC 7009)
@bp.post("/revoke")
def revoke():
    form = request.form
    client = _service().authenticate_client(*_client_credentials(form))
    _service().revoke(client, form.get("token"))
    return "", 200  # always 200: the caller learns nothing about whether the token existed


# ------------------------------------------------------------------ /oauth/authorize
def _page(template, status=200, **context):
    response = make_response(render_template(template, **context), status)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Frame-Options"] = "DENY"  # nobody may frame the login page
    response.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def _redirect_with(uri, **params):
    parts = urlparse(uri)
    query = parse_qsl(parts.query, keep_blank_values=True) + [(k, v) for k, v in params.items() if v is not None]
    return redirect(urlunparse(parts._replace(query=urlencode(query))), 302)


def _authorize_error(error):
    """Redirect back to the client only when its redirect_uri was verified."""
    if error.redirect_uri:
        return _redirect_with(error.redirect_uri, error=error.error,
                              error_description=error.description, state=error.state)
    return _page("oauth_error.html", 400, error=error.error, description=error.description)


def _form_page(req, status=200, error=None):
    signed = _signer().dumps({
        "client_id": req.client.client_id, "redirect_uri": req.redirect_uri,
        "scope": " ".join(req.scopes), "state": req.state,
        "code_challenge": req.code_challenge, "code_challenge_method": "S256", "response_type": "code",
    })
    return _page("authorize.html", status, client_name=req.client.name, error=error,
                 scopes=[(s, SCOPES[s]) for s in req.scopes], request_token=signed)


@bp.get("/authorize")
def authorize_form():
    try:
        req = _service().validate_authorization_request(request.args)
    except AuthorizeRequestError as e:
        return _authorize_error(e)
    return _form_page(req)


@bp.post("/authorize")
def authorize_submit():
    # The request is read from the signed token, never from loose form fields,
    # so nobody can swap in another redirect_uri or scope at this step.
    try:
        args = _signer().loads(request.form.get("request_token", ""), max_age=FORM_MAX_AGE)
        req = _service().validate_authorization_request(args)
    except (BadSignature, SignatureExpired):
        return _page("oauth_error.html", 400, error="invalid_request",
                     description="This sign-in form is invalid or has expired. Start again from the application.")
    except AuthorizeRequestError as e:
        return _authorize_error(e)

    if request.form.get("action") == "deny":
        return _authorize_error(AuthorizeRequestError(
            "access_denied", "The user denied the request", req.redirect_uri, req.state))

    user = current_app.extensions["auth_service"].verify_credentials(
        request.form.get("email", ""), request.form.get("password", ""))
    if user is None:
        log.warning("authorization form login failed client=%s", req.client.client_id)
        return _form_page(req, 401, error="Invalid email or password")

    if not user.email_verified:
        return _form_page(req, 403, error="Your email address is not verified yet. "
                                          "Verify it with the 6-digit code we emailed you, then sign in.")

    code = _service().create_authorization_code(req, user)
    if code is None:
        return _authorize_error(AuthorizeRequestError(
            "access_denied", "Your account may not grant any of the requested access", req.redirect_uri, req.state))
    return _redirect_with(req.redirect_uri, code=code, state=req.state)


# ------------------------------------------------------------------ discovery (RFC 8414)
@meta_bp.get("/.well-known/oauth-authorization-server")
def metadata():
    base = request.url_root.rstrip("/")
    return jsonify({
        "issuer": base,
        "authorization_endpoint": f"{base}/oauth/authorize",
        "token_endpoint": f"{base}/oauth/token",
        "revocation_endpoint": f"{base}/oauth/revoke",
        "response_types_supported": ["code"],
        "grant_types_supported": [GRANT_CODE, GRANT_REFRESH, GRANT_PASSWORD, GRANT_CLIENT],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post", "none"],
        "scopes_supported": list(SCOPES),
    })
