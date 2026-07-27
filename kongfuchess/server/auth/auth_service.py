# server/auth/auth_service.py
"""Authentication: log an existing user in, or register a new one — the single place that decides
whether a (username, password) is allowed in.

It owns the *decision*, not the storage (the UsersRepo) or the hashing primitive (persistence
.passwords): a first-seen username is registered with a freshly hashed password and the configured
starting rating; a known username must match its stored hash. It returns a plain AuthResult and never
leaks the password or the hash.
"""
from dataclasses import dataclass

from kongfuchess.persistence import passwords
from kongfuchess.persistence.users_repo import DuplicateUserError
from kongfuchess.protocol.errors import UNAUTHENTICATED


@dataclass(frozen=True)
class AuthResult:
    """The outcome of a login/register attempt. On success it carries the user's id, name and rating;
    on failure, a protocol error `reason` and nothing else."""
    ok: bool
    user_id: int = None
    username: str = None
    elo: int = None
    reason: str = None


class AuthService:
    def __init__(self, users_repo, hash_iterations, salt_bytes, initial_elo):
        self._repo = users_repo
        self._iterations = hash_iterations
        self._salt_bytes = salt_bytes
        self._initial_elo = initial_elo

    def login_or_register(self, username, password) -> AuthResult:
        existing = self._repo.find_by_username(username)
        if existing is None:
            return self._register(username, password)
        if passwords.verify_password(password, existing.salt, existing.password_hash,
                                     self._iterations):
            return AuthResult(True, existing.id, existing.username, existing.elo)
        return AuthResult(False, reason=UNAUTHENTICATED)

    def _register(self, username, password) -> AuthResult:
        salt, password_hash = passwords.hash_password(password, self._iterations, self._salt_bytes)
        try:
            record = self._repo.create_user(username, salt, password_hash, self._initial_elo)
        except DuplicateUserError:
            # A race seated the name between the lookup and the insert; treat it as a login attempt.
            return self.login_or_register(username, password)
        return AuthResult(True, record.id, record.username, record.elo)
