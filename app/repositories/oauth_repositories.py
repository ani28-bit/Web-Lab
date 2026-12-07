"""In-memory storage for OAuth clients, authorization codes and refresh tokens.
Rows are copied in and out, like a database would."""
from copy import deepcopy


class OAuthClientRepository:
    def __init__(self):
        self._rows = {}

    def upsert(self, client):
        self._rows[client.client_id] = deepcopy(client)

    def get(self, client_id):
        row = self._rows.get(client_id)
        return deepcopy(row) if row else None


class AuthorizationCodeRepository:
    def __init__(self):
        self._rows = {}

    def add(self, code):
        self._rows[code.code_hash] = deepcopy(code)

    def get(self, code_hash):
        row = self._rows.get(code_hash)
        return deepcopy(row) if row else None

    def mark_used(self, code_hash):
        if code_hash in self._rows:
            self._rows[code_hash].used = True


class RefreshTokenRepository:
    def __init__(self):
        self._rows = {}

    def add(self, token):
        self._rows[token.token_hash] = deepcopy(token)

    def get(self, token_hash):
        row = self._rows.get(token_hash)
        return deepcopy(row) if row else None

    def revoke(self, token_hash):
        if token_hash in self._rows:
            self._rows[token_hash].revoked = True

    def revoke_family(self, family_id):
        for row in self._rows.values():
            if row.family_id == family_id:
                row.revoked = True

    def revoke_all_for_user(self, user_id):
        for row in self._rows.values():
            if row.user_id == user_id:
                row.revoked = True

    def list_for_user(self, user_id):
        return [deepcopy(r) for r in self._rows.values() if r.user_id == user_id]
