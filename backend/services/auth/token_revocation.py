"""Ephemeral in-memory JWT revocation store for deleted user accounts.

Because Supabase JWT access tokens are stateless until expiration, deleting a
user from ``auth.users`` and ``user_profiles`` does not cryptographically
expire an already-issued token. Without an explicit short-lived revocation
guard, a stale request carrying that JWT could trigger ``get_current_user``'s
first-login profile bootstrap and resurrect a ghost ``UserProfile`` row.

To preserve the strict "delete EVERY data about that user" guarantee, this
module stores **zero PII and zero persistent data**:
- All entries live exclusively in volatile process RAM with a bounded TTL.
- Identifiers are hashed with an unrecoverable random per-process 256-bit HMAC
  secret generated at startup, so neither raw tokens nor user UUIDs are kept.
"""
import hashlib
import hmac
import secrets
import threading
import time
from typing import Dict, Optional

_PROCESS_HMAC_KEY: bytes = secrets.token_bytes(32)
_DEFAULT_TTL_SECONDS: int = 7200
_MAX_ENTRIES: int = 4096

_lock = threading.Lock()
_revoked_digests: Dict[str, float] = {}


def _digest(namespace: str, value: str) -> str:
    """Computes a one-way per-process HMAC-SHA256 digest for ``value``."""
    message = f"{namespace}:{value}".encode("utf-8")
    return hmac.new(_PROCESS_HMAC_KEY, message, hashlib.sha256).hexdigest()


def _prune_expired_locked(now: float) -> None:
    """Removes expired digests and enforces ``_MAX_ENTRIES``; caller holds ``_lock``."""
    expired = [key for key, exp in _revoked_digests.items() if exp <= now]
    for key in expired:
        _revoked_digests.pop(key, None)

    if len(_revoked_digests) > _MAX_ENTRIES:
        overflow = len(_revoked_digests) - _MAX_ENTRIES
        oldest = sorted(_revoked_digests.items(), key=lambda item: item[1])[:overflow]
        for key, _ in oldest:
            _revoked_digests.pop(key, None)


def revoke_user_tokens(
    *,
    user_id: Optional[str] = None,
    raw_token: Optional[str] = None,
    ttl_seconds: int = _DEFAULT_TTL_SECONDS,
) -> None:
    """Marks a deleted user's active JWT and subject identifier as revoked in RAM.

    Args:
        user_id: Deleted user's UUID subject claim (hashed via per-process HMAC).
        raw_token: Exact Bearer JWT string presented during deletion (hashed).
        ttl_seconds: Ephemeral retention window covering remaining JWT lifetime.
    """
    ttl = max(1, int(ttl_seconds))
    now = time.monotonic()
    expires_at = now + ttl
    with _lock:
        _prune_expired_locked(now)
        if raw_token and raw_token.strip():
            _revoked_digests[_digest("tok", raw_token.strip())] = expires_at
        if user_id and user_id.strip():
            _revoked_digests[_digest("sub", user_id.strip())] = expires_at


def is_token_revoked(raw_token: Optional[str]) -> bool:
    """Returns ``True`` if ``raw_token`` was explicitly revoked during deletion.

    Args:
        raw_token: Bearer JWT string from the ``Authorization`` header.

    Returns:
        ``True`` when the token digest is active in the ephemeral revocation map.
    """
    if not raw_token or not raw_token.strip():
        return False
    now = time.monotonic()
    key = _digest("tok", raw_token.strip())
    with _lock:
        exp = _revoked_digests.get(key)
        if exp is None:
            return False
        if exp <= now:
            _revoked_digests.pop(key, None)
            return False
        return True


def is_subject_revoked(user_id: Optional[str]) -> bool:
    """Returns ``True`` if ``user_id`` belongs to a recently deleted account.

    Blocks concurrent browser tabs or secondary devices holding a different
    unexpired JWT for the same deleted account from resurrecting a profile.

    Args:
        user_id: Decoded ``sub`` claim from a verified JWT.

    Returns:
        ``True`` when the subject digest is active in the ephemeral revocation map.
    """
    if not user_id or not user_id.strip():
        return False
    now = time.monotonic()
    key = _digest("sub", user_id.strip())
    with _lock:
        exp = _revoked_digests.get(key)
        if exp is None:
            return False
        if exp <= now:
            _revoked_digests.pop(key, None)
            return False
        return True


def clear_revoked_tokens() -> None:
    """Clears all in-memory revocation digests (intended for isolated unit tests)."""
    with _lock:
        _revoked_digests.clear()
