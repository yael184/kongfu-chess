"""Password hashing: a stored (salt, hash) verifies the right password, rejects the wrong one, uses a
fresh salt each time, and never keeps the password in the clear. Low iteration count for fast tests."""
from kongfuchess.persistence.passwords import hash_password, verify_password

ITER = 1000
SALT_BYTES = 16


def test_the_right_password_verifies():
    salt, digest = hash_password("hunter2", ITER, SALT_BYTES)
    assert verify_password("hunter2", salt, digest, ITER)


def test_the_wrong_password_is_rejected():
    salt, digest = hash_password("hunter2", ITER, SALT_BYTES)
    assert not verify_password("hunter3", salt, digest, ITER)


def test_each_hash_uses_a_fresh_salt_so_the_digests_differ():
    salt1, digest1 = hash_password("same", ITER, SALT_BYTES)
    salt2, digest2 = hash_password("same", ITER, SALT_BYTES)
    assert salt1 != salt2 and digest1 != digest2


def test_the_password_is_not_stored_in_the_clear():
    salt, digest = hash_password("secretpw", ITER, SALT_BYTES)
    assert "secretpw" not in salt and "secretpw" not in digest
