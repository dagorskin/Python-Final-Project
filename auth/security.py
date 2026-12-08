import asyncio
import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from models import AuthSession

_password_hasher = PasswordHasher()
ACCESS_LIFETIME = timedelta(minutes=15)
REFRESH_LIFETIME = timedelta(days=7)


async def hash_password(password: str) -> str:
    return await asyncio.to_thread(_password_hasher.hash, password)


async def verify_password(password: str, password_hash: str | None) -> bool:
    if password_hash is None:
        # Unknown logins should cost about as much as an incorrect password.
        await hash_password(password)
        return False
    try:
        return await asyncio.to_thread(_password_hasher.verify, password_hash, password)
    except InvalidHashError, VerificationError:
        return False


def token_digest(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def issue_tokens(auth_session: AuthSession) -> tuple[str, str]:
    now = datetime.now(UTC)
    access_token = secrets.token_urlsafe(32)
    refresh_token = secrets.token_urlsafe(32)
    auth_session.access_token_hash = token_digest(access_token)
    auth_session.refresh_token_hash = token_digest(refresh_token)
    auth_session.access_expires_at = now + ACCESS_LIFETIME
    auth_session.refresh_expires_at = now + REFRESH_LIFETIME
    return access_token, refresh_token
