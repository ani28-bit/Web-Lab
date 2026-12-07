"""Access tokens: signed JWTs in the RFC 9068 style (header typ 'at+jwt')."""
import uuid
from datetime import datetime, timedelta, timezone

import jwt

from app.errors import Unauthorized

ISSUER = "enrollment-api"
AUDIENCE = "enrollment-api"
ALGORITHM = "HS256"        # fixed list on decode: a token cannot choose its own algorithm
CLIENT_SUBJECT_PREFIX = "client:"   # sub of a token that belongs to an app, not a user
REQUIRED_CLAIMS = ["exp", "iat", "sub", "iss", "aud", "client_id", "scope"]


class TokenService:
    def __init__(self, secret, access_minutes=15):
        self.secret = secret
        self.access_lifetime = timedelta(minutes=access_minutes)

    @property
    def access_expires_in(self):
        return int(self.access_lifetime.total_seconds())

    def issue_access(self, subject, client_id, scopes):
        now = datetime.now(timezone.utc)
        claims = {
            "iss": ISSUER, "aud": AUDIENCE, "sub": subject, "client_id": client_id,
            "scope": " ".join(scopes), "iat": now, "exp": now + self.access_lifetime,
            "jti": uuid.uuid4().hex,
        }
        return jwt.encode(claims, self.secret, algorithm=ALGORITHM, headers={"typ": "at+jwt"})

    def decode_access(self, token):
        """Return the claims, or raise Unauthorized (expired, forged, wrong audience...)."""
        try:
            header = jwt.get_unverified_header(token)
            if str(header.get("typ", "")).lower() != "at+jwt":
                raise jwt.InvalidTokenError("not an access token")
            return jwt.decode(
                token, self.secret, algorithms=[ALGORITHM], issuer=ISSUER, audience=AUDIENCE,
                options={"require": REQUIRED_CLAIMS},
            )
        except jwt.ExpiredSignatureError:
            raise Unauthorized("The access token has expired", bearer_error="invalid_token") from None
        except jwt.InvalidTokenError:
            raise Unauthorized("The access token is invalid", bearer_error="invalid_token") from None
