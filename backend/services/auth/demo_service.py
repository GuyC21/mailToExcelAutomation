"""Business service for server-brokered Demo Visitor provisioning and login.

Provides idempotent Supabase Auth + PostgreSQL provisioning for a single
pre-approved, non-administrative Demo Visitor account (``role = USER``,
``status = APPROVED``) and brokers password-grant sessions strictly on the
backend so zero demo credentials are ever exposed to frontend JavaScript.
"""
from dataclasses import dataclass
import logging
from typing import Any, Dict, Optional

import httpx
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from config import get_settings
from models.user import UserProfile, UserRole, UserStatus
import repositories.user_repository as user_repo

logger = logging.getLogger("billingstream.auth.demo")

DEMO_PLACEHOLDER_UUID = "00000000-0000-0000-0000-000000000002"
_SYNTHETIC_USER_IDS = frozenset({"system-api-key", "local-demo-user"})
_BLOCKED_STATUSES = frozenset({UserStatus.SUSPENDED, UserStatus.REJECTED})


class DemoLoginDisabledError(Exception):
    """Raised when Demo Visitor Login is disabled or not safely configured."""


class DemoAccountSuspendedError(Exception):
    """Raised when an administrator has suspended or rejected the demo account."""


class DemoUpstreamAuthError(Exception):
    """Raised when Supabase GoTrue fails to issue a valid demo visitor session."""


@dataclass(frozen=True)
class DemoLoginResult:
    """Authenticated demo session tokens paired with the local UserProfile."""

    access_token: str
    refresh_token: str
    expires_in: int
    token_type: str
    profile: UserProfile


def is_demo_user(user: Optional[UserProfile]) -> bool:
    """Returns True when ``user`` represents the configured Demo Visitor account.

    Explicitly excludes synthetic in-memory test/system identities
    (``local-demo-user`` and ``system-api-key``) so offline test fixtures
    never collide with live demo restrictions.

    Args:
        user: Authenticated ``UserProfile`` instance or ``None``.

    Returns:
        ``True`` if ``user`` is the active Demo Visitor account.
    """
    if user is None or str(user.id) in _SYNTHETIC_USER_IDS:
        return False
    return get_settings().is_demo_email(user.email or "")


def _build_async_client(
    transport: Optional[httpx.AsyncBaseTransport] = None,
    timeout: float = 10.0,
) -> httpx.AsyncClient:
    """Creates an ``httpx.AsyncClient`` honoring optional mock transport for tests."""
    kwargs: Dict[str, Any] = {"timeout": timeout}
    if transport is not None:
        kwargs["transport"] = transport
    return httpx.AsyncClient(**kwargs)


def _service_headers(service_key: str) -> Dict[str, str]:
    """Builds authorization headers carrying the server-side Supabase Service Role key."""
    return {
        "apikey": service_key,
        "Authorization": f"Bearer {service_key}",
        "Content-Type": "application/json",
    }


async def _find_supabase_user_id_by_email(
    client: httpx.AsyncClient,
    base_url: str,
    service_key: str,
    email: str,
) -> Optional[str]:
    """Looks up an existing Supabase GoTrue user UUID by normalized email address.

    Args:
        client: Active ``httpx.AsyncClient``.
        base_url: Normalized Supabase project base URL.
        service_key: Server-side Supabase Service Role secret.
        email: Normalized lowercase email address to match.

    Returns:
        Matching Supabase user UUID string, or ``None`` if not found or errored.
    """
    target = email.strip().lower()
    headers = _service_headers(service_key)
    for page in range(1, 6):
        resp = await client.get(
            f"{base_url}/auth/v1/admin/users",
            params={"page": page, "per_page": 200},
            headers=headers,
        )
        if resp.status_code >= 400:
            logger.warning("Supabase admin user lookup returned HTTP %s", resp.status_code)
            return None
        payload = resp.json()
        users = payload.get("users", []) if isinstance(payload, dict) else (payload if isinstance(payload, list) else [])
        for entry in users:
            if isinstance(entry, dict) and str(entry.get("email") or "").strip().lower() == target:
                uid = entry.get("id")
                return str(uid) if uid else None
        if len(users) < 200:
            break
    return None


async def _ensure_or_reset_supabase_demo_user(
    client: httpx.AsyncClient,
    base_url: str,
    service_key: str,
    email: str,
    password: str,
    full_name: str,
    *,
    reset_password: bool = False,
) -> Optional[str]:
    """Ensures the demo user exists in Supabase GoTrue with pinned non-admin metadata.

    Args:
        client: Active ``httpx.AsyncClient``.
        base_url: Normalized Supabase project base URL.
        service_key: Server-side Supabase Service Role secret.
        email: Normalized demo account email address.
        password: Configured demo account password (never logged).
        full_name: Canonical display name for the demo visitor.
        reset_password: When ``True``, forcefully restores ``password`` on an existing
            account (self-healing recovery after external credential tampering).

    Returns:
        The Supabase Auth UUID if resolved/created, or ``None`` on upstream failure.
    """
    headers = _service_headers(service_key)
    app_meta = {"role": "user", "status": "approved", "is_demo": True}
    user_meta = {"full_name": full_name}

    create_resp = await client.post(
        f"{base_url}/auth/v1/admin/users",
        headers=headers,
        json={
            "email": email,
            "password": password,
            "email_confirm": True,
            "user_metadata": user_meta,
            "app_metadata": app_meta,
        },
    )
    if create_resp.status_code in (200, 201):
        created_id = (create_resp.json() or {}).get("id")
        logger.info("Provisioned Supabase demo visitor account (uid=%s)", created_id or "unknown")
        return str(created_id) if created_id else None

    if create_resp.status_code in (400, 409, 422):
        uid = await _find_supabase_user_id_by_email(client, base_url, service_key, email)
        if not uid:
            logger.warning("Demo account already exists in Supabase but UUID lookup returned no match")
            return None

        update_payload: Dict[str, Any] = {
            "email_confirm": True,
            "user_metadata": user_meta,
            "app_metadata": app_meta,
        }
        if reset_password:
            update_payload["password"] = password

        update_resp = await client.put(
            f"{base_url}/auth/v1/admin/users/{uid}",
            headers=headers,
            json=update_payload,
        )
        if update_resp.status_code >= 400:
            logger.warning(
                "Supabase admin update for demo user %s failed with HTTP %s",
                uid,
                update_resp.status_code,
            )
            return None
        return uid

    logger.warning("Supabase admin user creation returned unexpected HTTP %s", create_resp.status_code)
    return None


async def _sync_local_demo_profile(
    db: AsyncSession,
    *,
    supa_uid: Optional[str],
    email: str,
    full_name: str,
    enforce_approved: bool,
) -> UserProfile:
    """Reconciles the local PostgreSQL/SQLite ``UserProfile`` row for the demo visitor.

    Guarantees ``role == UserRole.USER`` unconditionally and honors existing
    administrator ``SUSPENDED`` / ``REJECTED`` status transitions.

    Args:
        db: Active asynchronous database session.
        supa_uid: Real Supabase Auth UUID when known, else ``None``.
        email: Normalized demo email address.
        full_name: Canonical demo visitor display name.
        enforce_approved: When ``True``, raises ``DemoAccountSuspendedError`` if
            the stored profile is suspended or rejected.

    Returns:
        Synchronized ``UserProfile`` instance.

    Raises:
        DemoAccountSuspendedError: If ``enforce_approved`` is ``True`` and the
            account has been suspended or rejected by an administrator.
    """
    target_id = supa_uid or DEMO_PLACEHOLDER_UUID

    if supa_uid:
        by_id = await user_repo.get_user_by_id(db, supa_uid)
        if by_id:
            if by_id.status in _BLOCKED_STATUSES:
                if enforce_approved:
                    raise DemoAccountSuspendedError("Demo visitor account is suspended or rejected")
                return by_id
            changed = False
            if by_id.role != UserRole.USER:
                by_id.role = UserRole.USER
                changed = True
            if by_id.status != UserStatus.APPROVED:
                by_id.status = UserStatus.APPROVED
                changed = True
            if full_name and by_id.full_name != full_name:
                by_id.full_name = full_name
                changed = True
            if changed:
                await db.commit()
                await db.refresh(by_id)
            return by_id

    existing_by_email = await user_repo.get_user_by_email(db, email)
    if existing_by_email:
        if existing_by_email.status in _BLOCKED_STATUSES:
            if enforce_approved:
                raise DemoAccountSuspendedError("Demo visitor account is suspended or rejected")
            if existing_by_email.role != UserRole.USER:
                existing_by_email.role = UserRole.USER
                await db.commit()
                await db.refresh(existing_by_email)
            return existing_by_email

        if supa_uid and existing_by_email.id != supa_uid:
            await db.delete(existing_by_email)
            await db.flush()
            return await user_repo.upsert_user_profile(
                db=db,
                user_id=supa_uid,
                email=email,
                full_name=full_name,
                role=UserRole.USER,
                status=UserStatus.APPROVED,
            )

        changed = False
        if existing_by_email.role != UserRole.USER:
            existing_by_email.role = UserRole.USER
            changed = True
        if existing_by_email.status != UserStatus.APPROVED:
            existing_by_email.status = UserStatus.APPROVED
            changed = True
        if full_name and existing_by_email.full_name != full_name:
            existing_by_email.full_name = full_name
            changed = True
        if changed:
            await db.commit()
            await db.refresh(existing_by_email)
        return existing_by_email

    try:
        return await user_repo.upsert_user_profile(
            db=db,
            user_id=target_id,
            email=email,
            full_name=full_name,
            role=UserRole.USER,
            status=UserStatus.APPROVED,
        )
    except IntegrityError:
        await db.rollback()
        recovered = await user_repo.get_user_by_id(db, target_id) or await user_repo.get_user_by_email(db, email)
        if not recovered:
            raise
        if recovered.status in _BLOCKED_STATUSES and enforce_approved:
            raise DemoAccountSuspendedError("Demo visitor account is suspended or rejected")
        return recovered


async def ensure_demo_user_provisioned(
    db: AsyncSession,
    *,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> bool:
    """Idempotently provisions the Demo Visitor account in Supabase and local DB.

    Safe to call during FastAPI ``lifespan`` startup and from standalone CLI
    scripts. Never activates if ``DEMO_LOGIN_ENABLED`` is False or misconfigured.

    Args:
        db: Active asynchronous database session.
        transport: Optional ``httpx`` mock transport for deterministic unit tests.

    Returns:
        ``True`` if demo login is enabled and provisioning succeeded, else ``False``.
    """
    settings = get_settings()
    if not settings.demo_login_enabled:
        return False

    if not settings.is_demo_configured:
        logger.warning(
            "DEMO_LOGIN_ENABLED is true, but demo configuration is incomplete or invalid "
            "(verify non-admin DEMO_USER_EMAIL, >=12-char DEMO_USER_PASSWORD, and Supabase keys)."
        )
        return False

    email = settings.normalized_demo_email
    full_name = (settings.demo_user_full_name or "").strip() or "מבקר דמו (Demo Visitor)"
    base_url = settings.supabase_url.strip().rstrip("/")
    service_key = settings.supabase_service_role_key.strip()

    supa_uid: Optional[str] = None
    if service_key:
        async with _build_async_client(transport=transport) as client:
            supa_uid = await _ensure_or_reset_supabase_demo_user(
                client=client,
                base_url=base_url,
                service_key=service_key,
                email=email,
                password=settings.demo_user_password,
                full_name=full_name,
                reset_password=False,
            )

    await _sync_local_demo_profile(
        db,
        supa_uid=supa_uid,
        email=email,
        full_name=full_name,
        enforce_approved=False,
    )
    return True


async def authenticate_demo_visitor(
    db: AsyncSession,
    *,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> DemoLoginResult:
    """Brokers a genuine Supabase session for the pre-approved Demo Visitor account.

    Verifies server configuration and admin suspension state, requests a password
    grant from Supabase GoTrue, self-heals via Admin API if external credential
    tampering caused ``invalid_grant``, pins local ``role = USER``, and returns
    a sanitized ``DemoLoginResult`` without logging credentials or tokens.

    Args:
        db: Active asynchronous database session.
        transport: Optional ``httpx`` mock transport for deterministic unit tests.

    Returns:
        ``DemoLoginResult`` containing session tokens and synchronized profile.

    Raises:
        DemoLoginDisabledError: If demo login is disabled or misconfigured.
        DemoAccountSuspendedError: If an admin suspended or rejected the demo account.
        DemoUpstreamAuthError: If Supabase Auth fails to issue a valid session.
    """
    settings = get_settings()
    if not settings.is_demo_configured:
        raise DemoLoginDisabledError("Demo login is disabled or not safely configured")

    email = settings.normalized_demo_email
    full_name = (settings.demo_user_full_name or "").strip() or "מבקר דמו (Demo Visitor)"

    existing = await user_repo.get_user_by_email(db, email)
    if existing and existing.status in _BLOCKED_STATUSES:
        raise DemoAccountSuspendedError("Demo visitor account has been suspended or rejected")

    base_url = settings.supabase_url.strip().rstrip("/")
    anon_key = settings.supabase_anon_key.strip()
    service_key = settings.supabase_service_role_key.strip()
    token_api_key = anon_key or service_key
    token_url = f"{base_url}/auth/v1/token?grant_type=password"
    token_headers = {
        "apikey": token_api_key,
        "Content-Type": "application/json",
    }
    token_payload = {
        "email": email,
        "password": settings.demo_user_password,
    }

    try:
        async with _build_async_client(transport=transport) as client:
            resp = await client.post(token_url, headers=token_headers, json=token_payload)

            if resp.status_code in (400, 401) and service_key:
                logger.warning(
                    "Demo visitor password grant returned HTTP %s; running self-healing Admin API recovery.",
                    resp.status_code,
                )
                recovered_uid = await _ensure_or_reset_supabase_demo_user(
                    client=client,
                    base_url=base_url,
                    service_key=service_key,
                    email=email,
                    password=settings.demo_user_password,
                    full_name=full_name,
                    reset_password=True,
                )
                if recovered_uid:
                    resp = await client.post(token_url, headers=token_headers, json=token_payload)
    except httpx.HTTPError as exc:
        logger.warning("Upstream HTTP error during demo visitor authentication: %s", type(exc).__name__)
        raise DemoUpstreamAuthError("Upstream authentication service unreachable") from exc

    if resp.status_code != 200:
        logger.warning("Supabase demo visitor password grant failed with HTTP %s", resp.status_code)
        raise DemoUpstreamAuthError(f"Upstream authentication failed (HTTP {resp.status_code})")

    try:
        data = resp.json()
    except ValueError as exc:
        logger.warning("Supabase demo visitor response was not valid JSON")
        raise DemoUpstreamAuthError("Invalid upstream authentication payload") from exc

    access_token = data.get("access_token") if isinstance(data, dict) else None
    refresh_token = data.get("refresh_token") if isinstance(data, dict) else None
    user_obj = data.get("user") if isinstance(data, dict) else None
    supa_uid = user_obj.get("id") if isinstance(user_obj, dict) else None

    if not isinstance(access_token, str) or not access_token or not isinstance(refresh_token, str) or not refresh_token or not isinstance(supa_uid, str) or not supa_uid:
        logger.warning("Supabase demo visitor response omitted required session fields")
        raise DemoUpstreamAuthError("Incomplete upstream session response")

    raw_expires = data.get("expires_in", 3600)
    expires_in = int(raw_expires) if isinstance(raw_expires, (int, float)) else 3600
    raw_token_type = data.get("token_type", "bearer")
    token_type = str(raw_token_type) if isinstance(raw_token_type, str) and raw_token_type else "bearer"

    profile = await _sync_local_demo_profile(
        db,
        supa_uid=supa_uid,
        email=email,
        full_name=full_name,
        enforce_approved=True,
    )

    return DemoLoginResult(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=expires_in,
        token_type=token_type,
        profile=profile,
    )
