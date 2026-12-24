"""Password hashing (Argon2id), opaque token generation and CSRF token signing."""

from __future__ import annotations

import hashlib
import hmac
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

# OWASP-recommended Argon2id parameters (m=19 MiB, t=2, p=1) raised slightly.
_hasher = PasswordHasher(time_cost=3, memory_cost=19456, parallelism=1, hash_len=32, salt_len=16)

# A real hash used to equalise timing when the user does not exist.
_DUMMY_HASH = _hasher.hash("timing-equalisation-dummy-password")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    """Tokens are stored only as SHA-256 digests (high-entropy, so no salt needed)."""
    return hashlib.sha256(token.encode()).hexdigest()


def sign_csrf(secret: str, binding: str) -> str:
    nonce = secrets.token_urlsafe(18)
    mac = hmac.new(secret.encode(), f"{nonce}|{binding}".encode(), hashlib.sha256).hexdigest()
    return f"{nonce}.{mac}"


def verify_csrf(secret: str, token: str | None, binding: str) -> bool:
    if not token or token.count(".") != 1:
        return False
    nonce, mac = token.split(".", 1)
    expected = hmac.new(secret.encode(), f"{nonce}|{binding}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(mac, expected)


def validate_password_strength(password: str, email: str | None = None) -> list[str]:
    problems = []
    if len(password) < 12:
        problems.append("Password must be at least 12 characters.")
    if len(password) > 256:
        problems.append("Password must be at most 256 characters.")
    classes = sum(
        [
            any(c.islower() for c in password),
            any(c.isupper() for c in password),
            any(c.isdigit() for c in password),
            any(not c.isalnum() for c in password),
        ]
    )
    if classes < 3:
        problems.append("Use at least three of: lowercase, uppercase, digits, symbols.")
    if email and email.split("@")[0].lower() in password.lower() and len(email.split("@")[0]) >= 4:
        problems.append("Password must not contain your email name.")
    if password.lower() in {"password1234", "qwertyuiop12", "123456789012"}:
        problems.append("Password is too common.")
    return problems
