from __future__ import annotations

import bcrypt


MIN_PASSWORD_CHARS = 12
MAX_PASSWORD_CHARS = 128


def validate_password(password: str) -> str:
    if len(password) < MIN_PASSWORD_CHARS:
        raise ValueError("password must contain at least 12 characters")
    if len(password) > MAX_PASSWORD_CHARS:
        raise ValueError("password must not exceed 128 characters")
    encoded = password.encode("utf-8")
    if len(encoded) > 72:
        raise ValueError("password exceeds the bcrypt UTF-8 byte limit")
    if "\x00" in password:
        raise ValueError("password must not contain NUL")
    return password


def hash_password(password: str) -> str:
    encoded = validate_password(password).encode("utf-8")
    return bcrypt.hashpw(encoded, bcrypt.gensalt(rounds=12)).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    if not password_hash or password_hash.startswith("!"):
        return False
    try:
        return bcrypt.checkpw(
            password.encode("utf-8"),
            password_hash.encode("ascii"),
        )
    except (ValueError, TypeError, UnicodeError):
        return False

