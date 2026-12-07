from dataclasses import dataclass


@dataclass
class Student:
    name: str
    email: str
    id: int | None = None
    password_hash: str | None = None
    is_verified: bool = True
