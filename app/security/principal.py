from dataclasses import dataclass


@dataclass(frozen=True)
class Principal:
    """Who is calling: a user acting through an app, or an app on its own."""
    client_id: str
    scopes: frozenset
    user: object = None        # None for client_credentials tokens

    @property
    def is_client_only(self):
        return self.user is None
