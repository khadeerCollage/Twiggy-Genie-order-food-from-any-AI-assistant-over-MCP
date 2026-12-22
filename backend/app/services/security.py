"""Passwords and tokens."""

import asyncio
import hashlib
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

# OWASP's minimum for Argon2id. Render's free machine is slow, so we don't go higher.
_hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)

# Checked when the email doesn't exist, so a wrong email takes as long as a
# wrong password and nobody can find out which emails have accounts.
_NO_USER_HASH = _hasher.hash(secrets.token_urlsafe(16))


# Hashing is slow on purpose. A thread keeps it from freezing every other request.
async def hash_password(password: str) -> str:
    return await asyncio.to_thread(_hasher.hash, password)


async def password_matches(password_hash: str | None, password: str) -> bool:
    try:
        await asyncio.to_thread(_hasher.verify, password_hash or _NO_USER_HASH, password)
    except VerifyMismatchError:
        return False
    return password_hash is not None


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    # Plain SHA-256 is enough here: a token is 32 random bytes, so unlike a
    # password it can't be guessed.
    return hashlib.sha256(token.encode()).hexdigest()
