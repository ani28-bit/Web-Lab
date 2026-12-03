"""JWT creation and checking (HS256, signed with JWT_SECRET)."""
import uuid
from datetime import datetime, timedelta, timezone

import jwt

from app.errors import Unauthorized

ISSUER = "enrollment-api"
ALGORITHM = "HS256"  # fixed list on decode: a token cannot choose its own algorithm


class TokenService:
    def __init__(self, secret, access_minutes=15, refresh_days=7):
        self.secret = secret
        self.access_lifetime = timedelta(minutes=access_minutes)
        self.refresh_lifetime = timedelta(days=refresh_days)

    @property
    def access_expires_in(self):
        return int(self.access_lifetime.total_seconds())

    def issue_access(self, user):
        return self._issue(user, "access", self.access_lifetime)

    def issue_refresh(self, user):
        return self._issue(user, "refresh", self.refresh_lifetime)

    def _issue(self, user, token_type, lifetime):
        now = datetime.now(timezone.utc)
        claims = {
            "iss": ISSUER,
            "sub": str(user.id),
            "type": token_type,
            "role": user.role,  # informational only: the server re-reads the user's role
            "iat": now,
            "exp": now + lifetime,
            "jti": uuid.uuid4().hex,
        }
        return jwt.encode(claims, self.secret, algorithm=ALGORITHM)

    def decode(self, token, expected_type):
        """Return the claims, or raise Unauthorized (expired, forged, wrong type...)."""
        try:
            claims = jwt.decode(
                token, self.secret, algorithms=[ALGORITHM], issuer=ISSUER,
                options={"require": ["exp", "iat", "sub", "type", "iss"]},
            )
        except jwt.ExpiredSignatureError:
            raise Unauthorized("Token has expired") from None
        except jwt.InvalidTokenError:
            raise Unauthorized("Invalid token") from None
        if claims["type"] != expected_type:
            raise Unauthorized(f"Wrong token type: a {expected_type} token is required")
        return claims
