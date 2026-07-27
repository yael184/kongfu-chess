# persistence/passwords.py
"""Password hashing — salt + PBKDF2-HMAC-SHA256, with the cost injected from config (never a literal).

A password is never stored or compared in the clear: `hash_password` returns a fresh random salt and
the derived hash (both hex), and `verify_password` re-derives with the stored salt and compares in
constant time. Swapping the algorithm later is a change here alone.
"""
import hashlib
import hmac
import os


def hash_password(password, iterations, salt_bytes):
    """Return (salt_hex, hash_hex) for a new password, with a fresh random salt of `salt_bytes`."""
    salt = os.urandom(salt_bytes)
    return salt.hex(), _derive(password, salt, iterations).hex()


def verify_password(password, salt_hex, hash_hex, iterations) -> bool:
    """Whether `password` matches a stored (salt_hex, hash_hex), compared in constant time."""
    derived = _derive(password, bytes.fromhex(salt_hex), iterations).hex()
    return hmac.compare_digest(derived, hash_hex)


def _derive(password, salt, iterations):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
