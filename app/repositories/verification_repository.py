"""In-memory storage for emailed one-time codes (one live code per purpose and email)."""
from copy import deepcopy


class OneTimeCodeRepository:
    def __init__(self):
        self._rows = {}

    def get(self, purpose, email):
        row = self._rows.get((purpose, email))
        return deepcopy(row) if row else None

    def put(self, code):
        """Insert, or replace the live code for this purpose and email."""
        self._rows[(code.purpose, code.email)] = deepcopy(code)

    def delete(self, purpose, email):
        self._rows.pop((purpose, email), None)
