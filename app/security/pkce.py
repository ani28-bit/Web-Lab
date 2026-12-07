"""PKCE (RFC 7636), S256 method only."""
import base64
import hashlib
import re

_VERIFIER = re.compile(r"^[A-Za-z0-9\-._~]{43,128}$")
_CHALLENGE = re.compile(r"^[A-Za-z0-9_-]{43}$")


def is_valid_verifier(verifier):
    return bool(verifier) and bool(_VERIFIER.match(verifier))


def is_valid_challenge(challenge):
    return bool(challenge) and bool(_CHALLENGE.match(challenge))


def challenge_for(verifier):
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
