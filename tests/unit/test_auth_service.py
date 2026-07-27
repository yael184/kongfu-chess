"""AuthService over an in-memory user store: a first-seen username registers at the initial rating, a
known username logs in when the password matches, and a wrong password is rejected. Low iteration
count for speed."""
from kongfuchess.persistence.users_repo import UsersRepo
from kongfuchess.protocol.errors import UNAUTHENTICATED
from kongfuchess.server.auth.auth_service import AuthService

INITIAL_ELO = 1200


def _service():
    return AuthService(UsersRepo(":memory:"), hash_iterations=1000, salt_bytes=16,
                       initial_elo=INITIAL_ELO)


def test_a_first_login_registers_the_user_at_the_initial_rating():
    result = _service().login_or_register("alice", "pw")
    assert result.ok and result.username == "alice"
    assert result.elo == INITIAL_ELO and result.user_id is not None


def test_a_known_user_with_the_right_password_logs_in():
    service = _service()
    first = service.login_or_register("alice", "pw")
    again = service.login_or_register("alice", "pw")
    assert again.ok and again.user_id == first.user_id and again.elo == INITIAL_ELO


def test_a_wrong_password_is_rejected():
    service = _service()
    service.login_or_register("alice", "pw")
    result = service.login_or_register("alice", "wrong")
    assert not result.ok and result.reason == UNAUTHENTICATED
    assert result.user_id is None      # nothing about the account leaks on failure
