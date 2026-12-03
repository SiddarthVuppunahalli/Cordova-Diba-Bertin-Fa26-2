"""Replaceable authentication port with environment-backed bootstrap credentials."""

from dataclasses import dataclass
from hashlib import sha256
from hmac import compare_digest
import os
from typing import Optional, Protocol

from insync.contracts.routing import _text

PERMISSIONS = frozenset(("routing:submit", "routing:read", "delivery:read", "delivery:retry"))


@dataclass(frozen=True)
class Principal:
    subject_id: str
    repositories: frozenset[str]
    permissions: frozenset[str]

    def __post_init__(self):
        _text(self.subject_id)
        if (type(self.repositories) is not frozenset or not self.repositories
                or type(self.permissions) is not frozenset or not self.permissions
                or not self.permissions.issubset(PERMISSIONS)):
            raise ValueError("Invalid principal grants")
        for repository_id in self.repositories:
            _text(repository_id)


class AuthenticationPort(Protocol):
    def authenticate(self, bearer_token: str) -> Optional[Principal]: ...


def valid_token(token):
    return (type(token) is str and 32 <= len(token) <= 1024 and token.isascii()
            and token.isprintable() and not any(char.isspace() for char in token))


class EnvironmentTokenAuthenticator:
    """Retain only token hashes; never log credentials or include them in repr."""

    def __init__(self, entries, *, environment=None):
        environment = os.environ if environment is None else environment
        self._credentials = []
        subjects, digests = set(), set()
        if type(entries) is not list or not entries:
            raise ValueError("Explicit auth principals are required")
        for entry in entries:
            if type(entry) is not dict or set(entry) != {
                "subject_id", "repositories", "permissions", "token_env"
            }:
                raise ValueError("Invalid auth principal configuration")
            if type(entry["repositories"]) is not list or type(entry["permissions"]) is not list:
                raise ValueError("Invalid auth principal grants")
            principal = Principal(entry["subject_id"], frozenset(entry["repositories"]),
                                  frozenset(entry["permissions"]))
            variable = _text(entry["token_env"])
            token = environment.get(variable)
            if not valid_token(token):
                raise ValueError("Missing or invalid service credential")
            digest = sha256(token.encode("ascii")).digest()
            if principal.subject_id in subjects or digest in digests:
                raise ValueError("Duplicate service principal or credential")
            subjects.add(principal.subject_id)
            digests.add(digest)
            self._credentials.append((digest, principal))

    def authenticate(self, bearer_token):
        if not valid_token(bearer_token):
            return None
        candidate = sha256(bearer_token.encode("ascii")).digest()
        result = None
        for digest, principal in self._credentials:
            if compare_digest(candidate, digest):
                result = principal
        return result
