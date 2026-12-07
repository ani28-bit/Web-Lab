"""The OAuth 2.0 authorization server: clients, scopes, grants, tokens.
No Flask here: the routes translate HTTP to these calls and back."""
import hashlib
import hmac
import logging
import secrets
import time
import uuid
from dataclasses import dataclass

from app.domain.oauth import (
    ROLE_SCOPES, SCOPES, SERVICE_SCOPES, AuthorizationCode, OAuthClient, RefreshToken,
)
from app.errors import AuthorizeRequestError, OAuthError, Unauthorized
from app.security.pkce import challenge_for, is_valid_challenge, is_valid_verifier
from app.security.principal import Principal
from app.security.tokens import CLIENT_SUBJECT_PREFIX

log = logging.getLogger(__name__)

GRANT_PASSWORD = "password"
GRANT_CODE = "authorization_code"
GRANT_REFRESH = "refresh_token"
GRANT_CLIENT = "client_credentials"


def hash_token(raw):
    """Codes and refresh tokens are random secrets: store only their SHA-256."""
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass
class AuthorizationRequest:
    client: OAuthClient
    redirect_uri: str
    scopes: list
    state: str | None
    code_challenge: str


class OAuthService:
    def __init__(self, clients, codes, refresh_tokens, auth, tokens, hasher,
                 refresh_days=7, code_seconds=60, clock=time.time):
        self.clients = clients
        self.codes = codes
        self.refresh_tokens = refresh_tokens
        self.auth = auth
        self.tokens = tokens
        self.hasher = hasher
        self.refresh_seconds = refresh_days * 86400
        self.code_seconds = code_seconds
        self.clock = clock

    # ------------------------------------------------------------ clients
    def register_client(self, client_id, name, secret, redirect_uris, grant_types, scopes):
        """Create or update a pre-registered client (called at startup from settings)."""
        self.clients.upsert(OAuthClient(
            client_id=client_id, name=name, redirect_uris=list(redirect_uris),
            grant_types=list(grant_types), scopes=list(scopes),
            secret_hash=self.hasher.hash(secret) if secret else None))

    def authenticate_client(self, client_id, client_secret):
        """Confidential clients must present a correct secret; public clients only an id."""
        client = self.clients.get(client_id) if client_id else None
        if client is None:
            self.hasher.verify_unknown_user(client_secret or "")
            log.warning("client authentication failed")
            raise OAuthError("invalid_client", "Client authentication failed", 401)
        if client.is_confidential and not (
                client_secret and self.hasher.verify(client.secret_hash, client_secret)):
            log.warning("client authentication failed client=%s", client.client_id)
            raise OAuthError("invalid_client", "Client authentication failed", 401)
        return client

    # ------------------------------------------------------------ token endpoint
    def token(self, client, params):
        grant = params.get("grant_type")
        if not grant:
            raise OAuthError("invalid_request", "grant_type is required")
        handlers = {GRANT_PASSWORD: self._password_grant, GRANT_CODE: self._code_grant,
                    GRANT_REFRESH: self._refresh_grant, GRANT_CLIENT: self._client_credentials_grant}
        handler = handlers.get(grant)
        if handler is None:
            raise OAuthError("unsupported_grant_type", f"Grant type '{grant[:40]}' is not supported")
        if not client.allows(grant):
            raise OAuthError("unauthorized_client", "This client may not use this grant type")
        result = handler(client, params)
        log.info("token issued grant=%s client=%s", grant, client.client_id)
        return result

    def _password_grant(self, client, params):
        # Deprecated by OAuth 2.1: the app sees the user's password. Kept for trusted
        # first-party clients and for teaching; authorization_code + PKCE is the safe flow.
        username, password = params.get("username"), params.get("password")
        if not username or not password:
            raise OAuthError("invalid_request", "username and password are required")
        user = self.auth.verify_credentials(username, password)
        if user is None:
            log.warning("password grant failed client=%s", client.client_id)
            raise OAuthError("invalid_grant", "Invalid username or password")
        if not user.email_verified:  # only said after the correct password, so it leaks nothing to guessers
            raise OAuthError("invalid_grant", "Email address is not verified. Send the emailed code to POST /auth/verify-email")
        scopes = self._user_scopes(params.get("scope"), client, user)
        return self._issue_user_tokens(client, user, scopes)

    def _code_grant(self, client, params):
        code, verifier = params.get("code"), params.get("code_verifier")
        if not code:
            raise OAuthError("invalid_request", "code is required")
        if not verifier:
            raise OAuthError("invalid_request", "code_verifier is required (PKCE)")
        if not is_valid_verifier(verifier):
            raise OAuthError("invalid_request", "code_verifier must be 43-128 characters of A-Z a-z 0-9 - . _ ~")
        code_hash = hash_token(code)
        record = self.codes.get(code_hash)
        if record is None:
            raise OAuthError("invalid_grant", "Invalid authorization code")
        self.codes.mark_used(code_hash)  # single use: burned on the first attempt, right or wrong
        if record.used:
            log.warning("authorization code reuse attempt client=%s", client.client_id)
            raise OAuthError("invalid_grant", "Authorization code was already used")
        if record.expires_at <= self.clock():
            raise OAuthError("invalid_grant", "Authorization code has expired")
        if record.client_id != client.client_id:
            raise OAuthError("invalid_grant", "Authorization code was issued to another client")
        if params.get("redirect_uri") != record.redirect_uri:
            raise OAuthError("invalid_grant", "redirect_uri does not match the authorization request")
        if not hmac.compare_digest(challenge_for(verifier), record.code_challenge):
            raise OAuthError("invalid_grant", "PKCE verification failed")
        user = self.auth.users.get(record.user_id)
        if user is None:
            raise OAuthError("invalid_grant", "The user no longer exists")
        return self._issue_user_tokens(client, user, record.scopes)

    def _refresh_grant(self, client, params):
        raw = params.get("refresh_token")
        if not raw:
            raise OAuthError("invalid_request", "refresh_token is required")
        record = self.refresh_tokens.get(hash_token(raw))
        if record is None or record.client_id != client.client_id:
            raise OAuthError("invalid_grant", "Invalid refresh token")
        if record.revoked:
            # A used-up token came back: someone may have stolen it. Kill the whole family.
            self.refresh_tokens.revoke_family(record.family_id)
            log.warning("refresh token reuse detected family=%s", record.family_id)
            raise OAuthError("invalid_grant", "Invalid refresh token")
        if record.expires_at <= self.clock():
            raise OAuthError("invalid_grant", "Refresh token has expired")
        user = self.auth.users.get(record.user_id)
        if user is None:
            raise OAuthError("invalid_grant", "The user no longer exists")
        scopes = record.scopes
        if params.get("scope"):  # may ask for less, never for more
            requested = self._parse_scopes(params["scope"])
            if not set(requested) <= set(record.scopes):
                raise OAuthError("invalid_scope", "Cannot widen the scope of a refresh token")
            scopes = requested
        self.refresh_tokens.revoke(record.token_hash)  # rotation: each refresh token works once
        return self._issue_user_tokens(client, user, scopes, family_id=record.family_id)

    def _client_credentials_grant(self, client, params):
        if not client.is_confidential:
            raise OAuthError("unauthorized_client", "Only confidential clients may use this grant type")
        allowed = [s for s in SCOPES if s in SERVICE_SCOPES and s in client.scopes]
        if params.get("scope"):
            requested = self._parse_scopes(params["scope"])
            scopes = [s for s in requested if s in allowed]
            if len(scopes) != len(requested):
                raise OAuthError("invalid_scope", "Only read-only service scopes can be granted to an app on its own")
        else:
            scopes = allowed
        if not scopes:
            raise OAuthError("invalid_scope", "No scope can be granted")
        access = self.tokens.issue_access(CLIENT_SUBJECT_PREFIX + client.client_id, client.client_id, scopes)
        return {"access_token": access, "token_type": "Bearer",
                "expires_in": self.tokens.access_expires_in, "scope": " ".join(scopes)}

    # ------------------------------------------------------------ revocation (RFC 7009)
    def revoke(self, client, raw_token):
        """Revoke a refresh token (and its whole family). Never says whether it existed."""
        record = self.refresh_tokens.get(hash_token(raw_token)) if raw_token else None
        if record and record.client_id == client.client_id:
            self.refresh_tokens.revoke_family(record.family_id)
            log.info("refresh token revoked family=%s", record.family_id)

    # ------------------------------------------------------------ authorization endpoint
    def validate_authorization_request(self, args):
        client = self.clients.get(args.get("client_id") or "")
        if client is None:
            raise AuthorizeRequestError("invalid_request", "Unknown client")
        redirect_uri = args.get("redirect_uri")
        if not redirect_uri or redirect_uri not in client.redirect_uris:  # exact match only
            raise AuthorizeRequestError("invalid_request", "redirect_uri is missing or not registered for this client")
        state = args.get("state") or None

        def fail(error, description):
            raise AuthorizeRequestError(error, description, redirect_uri=redirect_uri, state=state)

        if state and len(state) > 512:
            fail("invalid_request", "state is too long")
        if not client.allows(GRANT_CODE):
            fail("unauthorized_client", "This client may not use the authorization code flow")
        if args.get("response_type") != "code":
            fail("unsupported_response_type", "Only response_type=code is supported")
        challenge = args.get("code_challenge")
        if not challenge:
            fail("invalid_request", "code_challenge is required (PKCE)")
        if not is_valid_challenge(challenge):
            fail("invalid_request", "code_challenge must be a base64url SHA-256 value")
        if args.get("code_challenge_method") != "S256":
            fail("invalid_request", "code_challenge_method must be S256")
        try:
            requested = self._parse_scopes(args.get("scope"))
        except OAuthError as e:
            fail("invalid_scope", e.detail)
        scopes = [s for s in requested if s in client.scopes] if requested else list(client.scopes)
        if not scopes:
            fail("invalid_scope", "None of the requested scopes is available to this client")
        return AuthorizationRequest(client, redirect_uri, scopes, state, challenge)

    def create_authorization_code(self, request, user):
        """Return a one-time code for this user, or None if the role allows none of the scopes."""
        scopes = [s for s in request.scopes if s in ROLE_SCOPES[user.role]]
        if not scopes:
            return None
        raw = secrets.token_urlsafe(32)
        self.codes.add(AuthorizationCode(
            code_hash=hash_token(raw), client_id=request.client.client_id, user_id=user.id,
            redirect_uri=request.redirect_uri, scopes=scopes, code_challenge=request.code_challenge,
            expires_at=self.clock() + self.code_seconds))
        log.info("authorization code issued client=%s user=%s", request.client.client_id, user.id)
        return raw

    # ------------------------------------------------------------ resource server side
    def authenticate_access_token(self, token):
        claims = self.tokens.decode_access(token)
        subject = claims["sub"]
        granted = set(claims["scope"].split())
        if subject.startswith(CLIENT_SUBJECT_PREFIX):
            return Principal(client_id=claims["client_id"], scopes=frozenset(granted & SERVICE_SCOPES))
        try:
            user = self.auth.users.get(int(subject))
        except ValueError:
            raise Unauthorized("The access token is invalid", bearer_error="invalid_token") from None
        if user is None:  # account deleted after the token was issued
            raise Unauthorized("The access token is invalid", bearer_error="invalid_token")
        # Even a validly signed token never exceeds what the user's role allows today.
        return Principal(client_id=claims["client_id"], user=user,
                         scopes=frozenset(granted & ROLE_SCOPES[user.role]))

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _parse_scopes(raw):
        requested = list(dict.fromkeys((raw or "").split()))  # drop duplicates, keep order
        unknown = [s for s in requested if s not in SCOPES]
        if unknown:
            raise OAuthError("invalid_scope", f"Unknown scope: {unknown[0][:40]}")
        return requested

    def _user_scopes(self, raw, client, user):
        """requested, limited to what the client may ask for AND what the user's role allows."""
        requested = self._parse_scopes(raw) or list(client.scopes)
        scopes = [s for s in requested if s in client.scopes and s in ROLE_SCOPES[user.role]]
        if not scopes:
            raise OAuthError("invalid_scope", "None of the requested scopes can be granted")
        return scopes

    def _issue_user_tokens(self, client, user, scopes, family_id=None):
        access = self.tokens.issue_access(str(user.id), client.client_id, scopes)
        refresh = secrets.token_urlsafe(48)
        self.refresh_tokens.add(RefreshToken(
            token_hash=hash_token(refresh), family_id=family_id or uuid.uuid4().hex,
            client_id=client.client_id, user_id=user.id, scopes=list(scopes),
            expires_at=self.clock() + self.refresh_seconds))
        return {"access_token": access, "token_type": "Bearer", "expires_in": self.tokens.access_expires_in,
                "refresh_token": refresh, "scope": " ".join(scopes)}
