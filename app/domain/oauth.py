"""OAuth 2.0 vocabulary: scopes, which role may hold which scope, clients, codes, refresh tokens."""
from dataclasses import dataclass, field

from app.domain.user import ADMIN, STUDENT

# What each scope means (also shown on the consent page).
SCOPES = {
    "profile": "See your own account details",
    "courses:read": "Browse courses",
    "courses:write": "Create, change and delete courses",
    "students:read": "Read student profiles",
    "students:write": "Create, change and delete student profiles",
    "enrollments:read": "See enrollments",
    "enrollments:write": "Enroll in and drop courses",
    "users:read": "List user accounts",
}

# A token can never carry more than the user's role allows, whatever the app asks for.
ROLE_SCOPES = {
    STUDENT: frozenset({"profile", "courses:read", "students:read",
                        "enrollments:read", "enrollments:write"}),
    ADMIN: frozenset(SCOPES),
}

# Tokens issued to an app alone (client_credentials, no user) are read-only.
SERVICE_SCOPES = frozenset({"courses:read"})


@dataclass
class OAuthClient:
    client_id: str
    name: str
    secret_hash: str | None            # None = public client (no secret, relies on PKCE)
    redirect_uris: list = field(default_factory=list)
    grant_types: list = field(default_factory=list)
    scopes: list = field(default_factory=list)

    @property
    def is_confidential(self) -> bool:
        return self.secret_hash is not None

    def allows(self, grant_type: str) -> bool:
        return grant_type in self.grant_types


@dataclass
class AuthorizationCode:
    code_hash: str                     # only a hash is stored, never the code itself
    client_id: str
    user_id: int
    redirect_uri: str
    scopes: list
    code_challenge: str
    expires_at: float
    used: bool = False


@dataclass
class RefreshToken:
    token_hash: str
    family_id: str                     # all tokens descended from one login share this
    client_id: str
    user_id: int
    scopes: list
    expires_at: float
    revoked: bool = False
