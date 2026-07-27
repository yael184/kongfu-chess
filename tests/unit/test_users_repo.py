"""The SQLite users repository, against an in-memory database: create, look up, update rating, and
reject a duplicate username. It returns immutable UserRecords, never rows or the connection."""
import pytest

from kongfuchess.persistence.users_repo import DuplicateUserError, UserRecord, UsersRepo


def _repo():
    return UsersRepo(":memory:")


def test_create_then_find_returns_the_record():
    repo = _repo()
    created = repo.create_user("alice", "salt", "hash", 1200)
    assert isinstance(created, UserRecord)
    assert created.username == "alice" and created.elo == 1200 and created.id > 0
    assert repo.find_by_username("alice") == created


def test_find_missing_user_returns_none():
    assert _repo().find_by_username("nobody") is None


def test_a_duplicate_username_is_rejected():
    repo = _repo()
    repo.create_user("alice", "s", "h", 1200)
    with pytest.raises(DuplicateUserError):
        repo.create_user("alice", "s2", "h2", 1300)


def test_update_elo_persists():
    repo = _repo()
    created = repo.create_user("alice", "s", "h", 1200)
    repo.update_elo(created.id, 1255)
    assert repo.find_by_username("alice").elo == 1255
