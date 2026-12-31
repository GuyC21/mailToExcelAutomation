"""Authentication and authorization dependencies for FastAPI endpoints.

Extracts and validates Supabase JWTs, enforces account lifecycle approval
(status == APPROVED), and verifies administrative privileges (role == ADMIN).
"""
import asyncio
from functools import lru_cache
import logging
from typing import Any, Dict, Optional

from fastapi import Depends, Header, HTTPException, Query
import httpx
import jwt
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from api.security import _matches
from config import get_settings
from database import get_db
from models.user import UserProfile, UserRole, UserStatus
import repositories.user_repository as user_repo
from services.auth.demo_service import is_demo_user
from services.auth.token_revocation import is_subject_revoked, is_token_revoked

logger = logging.getLogger("billingstream.auth")


@lru_cache(maxsize=8)
def _get_jwks_client(jwks_url: str) -> jwt.PyJWKClient:
    """Returns a cached PyJWKClient instance for asymmetric token verification."""
    return jwt.PyJWKClient(jwks_url, cache_jwk_set=True, lifespan=3600)


async def get_current_user(
    authorization: Optional[str] = Header(None),
    x_api_key: Optional[str] = Header(None),
    token: Optional[str] = Query(None, include_in_schema=False),
    api_key: Optional[str] = Query(None, include_in_schema=False),
    db: AsyncSession = Depends(get_db),
) -> UserProfile:
    """FastAPI dependency: resolves and authenticates the requesting identity.

    Fail-closed security policy:
    1. Verified Supabase Bearer JWT in the ``Authorization`` header (HMAC secret,
       JWKS asymmetric key, or Supabase ``/auth/v1/user`` API verification).
    2. Legacy ``X-API-Key`` (or ``?api_key=``) when ``BACKOFFICE_API_KEY`` is set.
    3. Test-only bypass when ``settings.auth_disabled_for_tests`` is explicitly True
       and no credentials are configured (offline pytest suites only).

    Note:
        The unused ``token`` query parameter is retained solely for Python unit-test
        call-site compatibility; query-string JWTs are never accepted.

    Raises:
        HTTPException: 401 on missing/invalid tokens, or 503 if server auth is unconfigured.
    """
    settings = get_settings()

    # 1. Backwards-compatibility for automated scripts holding BACKOFFICE_API_KEY
    if settings.backoffice_api_key and (
        _matches(settings.backoffice_api_key, x_api_key)
        or _matches(settings.backoffice_api_key, api_key)
    ):
        return UserProfile(
            id="system-api-key",
            email="system@billingstream.local",
            full_name="System API Key",
            role=UserRole.ADMIN,
            status=UserStatus.APPROVED,
        )

    # 2. Extract Bearer JWT strictly from Authorization header (never query string)
    _ = token  # Query-string JWTs are disallowed to prevent URL/Referrer token leaks.
    raw_token: Optional[str] = None
    if isinstance(authorization, str) and authorization.lower().startswith("bearer "):
        raw_token = authorization[7:].strip()

    if raw_token and is_token_revoked(raw_token):
        raise HTTPException(
            status_code=401,
            detail="פג תוקף החיבור למערכת, נא להתחבר מחדש",
            headers={"WWW-Authenticate": "Bearer"},
        )

    secret = (settings.supabase_jwt_secret or "").strip()
    supabase_url = (settings.supabase_url or "").strip().rstrip("/")
    backoffice_key = (settings.backoffice_api_key or "").strip()
    auth_configured = bool(secret or supabase_url or backoffice_key)

    if not raw_token:
        if not auth_configured:
            if settings.auth_disabled_for_tests:
                return UserProfile(
                    id="local-demo-user",
                    email="demo@billingstream.local",
                    full_name="Local Demo User",
                    role=UserRole.ADMIN,
                    status=UserStatus.APPROVED,
                )
            raise HTTPException(
                status_code=503,
                detail="שירות האימות אינו מוגדר בשרת",
            )
        raise HTTPException(
            status_code=401,
            detail="נדרשת התחברות למערכת (נא להזין טוקן תקף)",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # 3. Decode & Verify Supabase JWT
    payload: Optional[Dict[str, Any]] = None
    anon_key = (settings.supabase_anon_key or "").strip()
    service_role_key = (settings.supabase_service_role_key or "").strip()

    # Determine token algorithm from header
    token_alg = "HS256"
    try:
        unverified_header = jwt.get_unverified_header(raw_token)
        token_alg = unverified_header.get("alg", "HS256")
    except Exception:
        token_alg = "HS256"

    # Strategy A: Symmetric HMAC decode (only if token algorithm is HS256/HS384/HS512)
    if secret and token_alg.startswith("HS"):
        try:
            payload = jwt.decode(
                raw_token,
                secret,
                algorithms=["HS256", "HS384", "HS512"],
                options={"verify_aud": False, "verify_signature": True},
            )
        except jwt.ExpiredSignatureError:
            raise HTTPException(status_code=401, detail="פג תוקף החיבור למערכת, נא להתחבר מחדש")
        except (jwt.PyJWTError, ValueError) as exc:
            if not supabase_url:
                raise HTTPException(status_code=401, detail="טוקן התחברות לא תקין") from exc
            logger.info("HMAC signature verification fallback needed (%s). Checking Supabase endpoint...", exc)

    # Strategy B: Asymmetric RS256/ES256 verification via Supabase JWKS endpoint
    if payload is None and supabase_url and token_alg.startswith(("RS", "ES")):
        try:
            jwks_url = f"{supabase_url}/auth/v1/.well-known/jwks.json"
            jwks_client = _get_jwks_client(jwks_url)
            signing_key = await asyncio.to_thread(jwks_client.get_signing_key_from_jwt, raw_token)
            payload = jwt.decode(
                raw_token,
                signing_key.key,
                algorithms=["RS256", "RS384", "RS512", "ES256", "ES384", "ES512"],
                options={"verify_aud": False, "verify_signature": True},
            )
        except jwt.ExpiredSignatureError:
            raise HTTPException(status_code=401, detail="פג תוקף החיבור למערכת, נא להתחבר מחדש")
        except Exception as exc:
            logger.info("JWKS verification fallback needed (%s). Checking with Supabase user API...", exc)

    # Strategy C: Remote Supabase API verification (/auth/v1/user)
    if payload is None and supabase_url:
        try:
            api_key_header = service_role_key or anon_key or secret
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.get(
                    f"{supabase_url}/auth/v1/user",
                    headers={
                        "Authorization": f"Bearer {raw_token}",
                        "apikey": api_key_header,
                    },
                )
                if resp.status_code == 200:
                    user_data = resp.json()
                    payload = {
                        "sub": user_data.get("id"),
                        "email": user_data.get("email", ""),
                        "user_metadata": user_data.get("user_metadata", {}),
                        "app_metadata": user_data.get("app_metadata", {}),
                    }
                elif resp.status_code == 401:
                    raise HTTPException(status_code=401, detail="פג תוקף החיבור למערכת, נא להתחבר מחדש")
                else:
                    logger.warning("Supabase /auth/v1/user returned %s: %s", resp.status_code, resp.text)
        except HTTPException:
            raise
        except Exception as exc:
            logger.warning("Supabase API user verification network error: %s", exc)

    if payload is None:
        raise HTTPException(status_code=401, detail="טוקן התחברות לא תקין")

    user_id = payload.get("sub")
    email = (payload.get("email") or "").strip().lower()
    if not user_id:
        raise HTTPException(status_code=401, detail="מבנה טוקן לא תקין (חסר מזהה משתמש)")
    if is_subject_revoked(str(user_id)):
        raise HTTPException(
            status_code=401,
            detail="פג תוקף החיבור למערכת, נא להתחבר מחדש",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # 4. Resolve or initialize local user profile + Auto-promote Initial Admin
    admin_email = (settings.initial_admin_email or "").strip().lower()
    is_initial_admin = bool(admin_email and email == admin_email)
    is_demo = settings.is_demo_email(email)

    # If INITIAL_ADMIN_EMAIL is not explicitly set, or no admin exists, bootstrap first user
    # (never auto-promote the shared Demo Visitor account).
    if not is_initial_admin and not is_demo:
        has_any_admin = await user_repo.has_approved_admin(db)
        if not has_any_admin:
            logger.info("No approved admin found in system. Designating first registered user %s (%s) as APPROVED ADMIN", user_id, email)
            is_initial_admin = True

    user = await user_repo.get_user_by_id(db, user_id)
    if not user:
        try:
            # Check if an existing profile exists with this email (e.g. seeded initial admin placeholder)
            existing_by_email = await user_repo.get_user_by_email(db, email)
            if existing_by_email:
                if is_demo:
                    role_to_set = UserRole.USER
                    status_to_set = (
                        existing_by_email.status
                        if existing_by_email.status in {UserStatus.SUSPENDED, UserStatus.REJECTED}
                        else UserStatus.APPROVED
                    )
                    meta_name = (settings.demo_user_full_name or "").strip() or existing_by_email.full_name
                else:
                    role_to_set = UserRole.ADMIN if (is_initial_admin or existing_by_email.role == UserRole.ADMIN) else existing_by_email.role
                    status_to_set = UserStatus.APPROVED if (is_initial_admin or existing_by_email.status == UserStatus.APPROVED) else existing_by_email.status
                    meta_name = (payload.get("user_metadata") or {}).get("full_name") or existing_by_email.full_name

                await db.delete(existing_by_email)
                await db.flush()

                user = await user_repo.upsert_user_profile(
                    db=db,
                    user_id=user_id,
                    email=email,
                    full_name=meta_name,
                    role=role_to_set,
                    status=status_to_set,
                )
                logger.info("Bound seeded email %s to real Supabase user ID %s (role=%s, status=%s)", email, user_id, role_to_set.value, status_to_set.value)
            else:
                user_metadata = payload.get("user_metadata") or {}
                raw_meta_name = user_metadata.get("full_name", "")
                full_name = ((settings.demo_user_full_name or "").strip() or raw_meta_name) if is_demo else raw_meta_name

                user = await user_repo.upsert_user_profile(
                    db=db,
                    user_id=user_id,
                    email=email,
                    full_name=full_name,
                    role=UserRole.USER if is_demo else (UserRole.ADMIN if is_initial_admin else UserRole.USER),
                    status=UserStatus.APPROVED if (is_demo or is_initial_admin) else UserStatus.PENDING,
                )
                if is_initial_admin and not is_demo:
                    logger.info("Created initial bootstrap admin user %s (%s)", user_id, email)
        except IntegrityError:
            await db.rollback()
            user = await user_repo.get_user_by_id(db, user_id) or await user_repo.get_user_by_email(db, email)
            if not user:
                raise
    else:
        if is_demo:
            if user.role != UserRole.USER:
                logger.warning("Reverting drifted role on demo visitor profile %s back to USER", user_id)
                user.role = UserRole.USER
                await db.commit()
                await db.refresh(user)
        # If this existing user matches INITIAL_ADMIN_EMAIL, promote them immediately
        elif is_initial_admin and (user.role != UserRole.ADMIN or user.status != UserStatus.APPROVED):
            logger.info("Auto-promoting existing user %s (%s) to APPROVED ADMIN based on INITIAL_ADMIN_EMAIL", user_id, email)
            user.role = UserRole.ADMIN
            user.status = UserStatus.APPROVED
            await db.commit()
            await db.refresh(user)
        elif user.role == UserRole.ADMIN and user.status != UserStatus.APPROVED:
            user.status = UserStatus.APPROVED
            await db.commit()
            await db.refresh(user)

    return user


async def require_approved_user(
    current_user: UserProfile = Depends(get_current_user),
) -> UserProfile:
    """FastAPI dependency: verifies that the authenticated user is APPROVED.

    Raises:
        HTTPException: 403 Forbidden with specific Hebrew status messages.
    """
    if current_user.status == UserStatus.APPROVED:
        return current_user

    if current_user.status == UserStatus.PENDING:
        raise HTTPException(
            status_code=403,
            detail="החשבון נוצר בהצלחה אך ממתין לאישור מנהל מערכת לפני שתוכל להשתמש במערכת",
        )
    if current_user.status == UserStatus.REJECTED:
        raise HTTPException(
            status_code=403,
            detail="החשבון נדחה על ידי מנהל המערכת. פנה למנהל לפרטים נוספים",
        )
    if current_user.status == UserStatus.SUSPENDED:
        raise HTTPException(
            status_code=403,
            detail="החשבון הוקפא זמנית על ידי מנהל המערכת",
        )

    raise HTTPException(status_code=403, detail="אין הרשאת גישה למערכת")


async def require_admin(
    current_user: UserProfile = Depends(require_approved_user),
) -> UserProfile:
    """FastAPI dependency: verifies that the requesting user has ADMIN privileges.

    Raises:
        HTTPException: 403 Forbidden if user is not an administrator.
    """
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=403,
            detail="פעולה זו מוגבלת למנהלי מערכת בלבד",
        )
    return current_user


async def require_non_demo_user(
    current_user: UserProfile = Depends(require_approved_user),
) -> UserProfile:
    """FastAPI dependency: blocks shared-state mutations for the Demo Visitor account.

    Args:
        current_user: Verified and approved ``UserProfile``.

    Returns:
        The authenticated non-demo ``UserProfile``.

    Raises:
        HTTPException: 403 Forbidden when authenticated as the Demo Visitor account.
    """
    if is_demo_user(current_user):
        raise HTTPException(
            status_code=403,
            detail="פעולה זו זמינה לצפייה בלבד במצב דמו. לגישה מלאה ניתן להירשם ולקבל אישור מנהל.",
        )
    return current_user
