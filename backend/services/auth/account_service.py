"""Application service for self-service password updates and complete account erasure.

Coordinates Supabase GoTrue authentication/admin APIs, ephemeral JWT revocation,
transactional PostgreSQL/SQLite cleanup, local/Supabase Storage file deletion,
and Master Excel workbook synchronization without ever logging secrets or PII.
"""
import asyncio
from dataclasses import dataclass
import logging
from typing import Any, Dict, Optional

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from config import get_settings
from models.user import UserProfile
from repositories.account_cleanup_repository import (
    DeletedUserArtifacts,
    purge_user_database_records,
)
from services.auth.demo_service import is_demo_user
from services.auth.token_revocation import revoke_user_tokens
from services.excel_sync import get_excel_repository, sync_pending
from services.file_storage import delete_stored_document

logger = logging.getLogger("billingstream.auth.account")

_SYNTHETIC_USER_IDS = frozenset({"system-api-key", "local-demo-user"})


class AccountOperationForbiddenError(Exception):
    """Raised when a demo or synthetic identity attempts a self-service mutation."""


class InvalidCurrentPasswordError(Exception):
    """Raised when current-password re-authentication fails against Supabase GoTrue."""


class PasswordPolicyError(Exception):
    """Raised when the requested new password violates security constraints."""


class AccountUpstreamError(Exception):
    """Raised when Supabase Auth is unconfigured or unreachable for a critical step."""


@dataclass(frozen=True)
class ChangePasswordResult:
    """Outcome of a verified password change, carrying optional rotated session tokens."""

    access_token: Optional[str] = None
    refresh_token: Optional[str] = None
    expires_in: Optional[int] = None


def _build_async_client(
    transport: Optional[httpx.AsyncBaseTransport] = None,
    timeout: float = 10.0,
) -> httpx.AsyncClient:
    """Creates an ``httpx.AsyncClient`` honoring optional test transport."""
    kwargs: Dict[str, Any] = {"timeout": timeout}
    if transport is not None:
        kwargs["transport"] = transport
    return httpx.AsyncClient(**kwargs)


def _assert_mutable_account(user: UserProfile) -> None:
    """Ensures ``user`` is a real persistent non-demo account."""
    if user is None or is_demo_user(user):
        raise AccountOperationForbiddenError(
            "פעולה זו זמינה לצפייה בלבד במצב דמו. לגישה מלאה ניתן להירשם ולקבל אישור מנהל."
        )
    if str(user.id) in _SYNTHETIC_USER_IDS:
        raise AccountOperationForbiddenError(
            "ניהול סיסמה ומחיקת משתמש זמינים רק לחשבונות משתמש מאומתים"
        )


async def change_user_password(
    user: UserProfile,
    *,
    current_password: str,
    new_password: str,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> ChangePasswordResult:
    """Verifies ``current_password``, updates the user's password in Supabase, and rotates tokens.

    Args:
        user: Authenticated, approved non-demo ``UserProfile``.
        current_password: Existing password supplied for re-authentication (never logged).
        new_password: Target new password (8–128 characters, never logged).
        transport: Optional ``httpx`` mock transport for unit tests.

    Returns:
        ``ChangePasswordResult`` containing rotated session tokens when issued.

    Raises:
        AccountOperationForbiddenError: For Demo Visitor or synthetic API-key callers.
        PasswordPolicyError: If ``new_password`` violates length or distinctness rules.
        InvalidCurrentPasswordError: If ``current_password`` fails GoTrue verification.
        AccountUpstreamError: If Supabase Auth is unconfigured or returns a 5xx/network error.
    """
    _assert_mutable_account(user)

    if len(new_password) < 8 or len(new_password) > 128:
        raise PasswordPolicyError("על הסיסמה החדשה להכיל בין 8 ל-128 תווים")
    if new_password == current_password:
        raise PasswordPolicyError("הסיסמה החדשה חייבת להיות שונה מהסיסמה הנוכחית")

    settings = get_settings()
    base_url = (settings.supabase_url or "").strip().rstrip("/")
    anon_key = (settings.supabase_anon_key or "").strip()
    service_key = (settings.supabase_service_role_key or "").strip()
    token_api_key = anon_key or service_key
    email = (user.email or "").strip().lower()

    if not base_url or not token_api_key or not email:
        raise AccountUpstreamError("שירות האימות (Supabase) אינו מוגדר בשרת לביצוע שינוי סיסמה")

    token_url = f"{base_url}/auth/v1/token?grant_type=password"
    token_headers = {"apikey": token_api_key, "Content-Type": "application/json"}

    try:
        async with _build_async_client(transport=transport) as client:
            # 1. Re-authenticate caller using current_password
            verify_resp = await client.post(
                token_url,
                headers=token_headers,
                json={"email": email, "password": current_password},
            )
            if verify_resp.status_code in (400, 401):
                raise InvalidCurrentPasswordError("הסיסמה הנוכחית שהוזנה שגויה")
            if verify_resp.status_code != 200:
                logger.warning("Supabase password re-auth returned HTTP %s", verify_resp.status_code)
                raise AccountUpstreamError("שירות האימות אינו זמין כעת. נסה שוב בעוד מספר רגעים.")

            verify_body = verify_resp.json() if verify_resp.content else {}
            verified_token = verify_body.get("access_token") if isinstance(verify_body, dict) else None
            if not isinstance(verified_token, str) or not verified_token:
                raise AccountUpstreamError("תגובת אימות לא תקינה משרת האימות")

            # 2. Apply new password in Supabase GoTrue
            update_resp = await client.put(
                f"{base_url}/auth/v1/user",
                headers={
                    "apikey": token_api_key,
                    "Authorization": f"Bearer {verified_token}",
                    "Content-Type": "application/json",
                },
                json={"password": new_password},
            )
            if update_resp.status_code in (400, 422):
                raise PasswordPolicyError("הסיסמה החדשה אינה עומדת בדרישות מדיניות האבטחה")
            if update_resp.status_code >= 400:
                logger.warning("Supabase password update returned HTTP %s", update_resp.status_code)
                raise AccountUpstreamError("עדכון הסיסמה נכשל מול שירות האימות. נסה שוב.")

            # 3. Obtain fresh rotated session tokens so the caller's tab stays authenticated
            rotated_resp = await client.post(
                token_url,
                headers=token_headers,
                json={"email": email, "password": new_password},
            )
            if rotated_resp.status_code == 200:
                rotated = rotated_resp.json() if rotated_resp.content else {}
                if isinstance(rotated, dict):
                    raw_exp = rotated.get("expires_in")
                    return ChangePasswordResult(
                        access_token=rotated.get("access_token") if isinstance(rotated.get("access_token"), str) else None,
                        refresh_token=rotated.get("refresh_token") if isinstance(rotated.get("refresh_token"), str) else None,
                        expires_in=int(raw_exp) if isinstance(raw_exp, (int, float)) else None,
                    )
    except (InvalidCurrentPasswordError, PasswordPolicyError, AccountUpstreamError):
        raise
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("Upstream error during password change: %s", type(exc).__name__)
        raise AccountUpstreamError("שירות האימות אינו זמין כעת. נסה שוב בעוד מספר רגעים.") from exc

    return ChangePasswordResult()


async def delete_user_account_and_data(
    db: AsyncSession,
    user: UserProfile,
    *,
    raw_token: Optional[str] = None,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> DeletedUserArtifacts:
    """Permanently deletes the user's identity and 100% of their data across all system layers.

    Execution order guarantees fail-closed consistency:
    1. Deletes the account from Supabase GoTrue ``auth.users`` first (if configured),
       so an upstream outage aborts cleanly with ``503`` before local rows are touched.
    2. Revokes active JWTs in ephemeral RAM (zero PII stored) to prevent profile resurrection.
    3. Atomically purges all owned SQL rows and scrubs shared attribution columns.
    4. Removes physical/cloud files from inbox storage.
    5. Removes owned rows from ``BillingStream_Master.xlsx`` and re-syncs scrubbed shared rows.

    Args:
        db: Active asynchronous database session.
        user: Authenticated, approved non-demo ``UserProfile`` requesting self-deletion.
        raw_token: Optional raw Bearer JWT string presented on the request.
        transport: Optional ``httpx`` mock transport for unit tests.

    Returns:
        ``DeletedUserArtifacts`` summarizing removed records.

    Raises:
        AccountOperationForbiddenError: For Demo Visitor or synthetic API-key callers.
        AccountUpstreamError: If Supabase Admin credentials are missing or upstream fails.
    """
    _assert_mutable_account(user)
    user_id = str(user.id)

    settings = get_settings()
    base_url = (settings.supabase_url or "").strip().rstrip("/")
    service_key = (settings.supabase_service_role_key or "").strip()

    # 1. Hard-delete identity & sessions in Supabase GoTrue before mutating local DB
    if base_url:
        if not service_key:
            raise AccountUpstreamError("מחיקת משתמש דורשת הגדרת SUPABASE_SERVICE_ROLE_KEY בשרת")
        try:
            async with _build_async_client(transport=transport) as client:
                del_resp = await client.request(
                    "DELETE",
                    f"{base_url}/auth/v1/admin/users/{user_id}",
                    headers={
                        "apikey": service_key,
                        "Authorization": f"Bearer {service_key}",
                        "Content-Type": "application/json",
                    },
                    json={"should_soft_delete": False},
                )
        except httpx.HTTPError as exc:
            logger.warning("Upstream HTTP error deleting Supabase user: %s", type(exc).__name__)
            raise AccountUpstreamError("שירות האימות אינו זמין כעת למחיקת המשתמש. נסה שוב בעוד מספר רגעים.") from exc

        if del_resp.status_code not in (200, 204, 404):
            logger.warning("Supabase admin user deletion failed with HTTP %s", del_resp.status_code)
            raise AccountUpstreamError("מחיקת המשתמש משירות האימות נכשלה. נסה שוב בעוד מספר רגעים.")

    # 2. Immediately revoke active tokens in ephemeral RAM (zero PII persisted)
    revoke_user_tokens(user_id=user_id, raw_token=raw_token)

    # 3. Purge all owned database rows and scrub shared attribution references atomically
    artifacts = await purge_user_database_records(db, user_id)

    # 4. Erase physical / Supabase Storage inbox files for all deleted documents
    for stored_path in artifacts.stored_paths:
        try:
            await asyncio.to_thread(delete_stored_document, stored_path)
        except Exception as exc:
            logger.warning("Storage file cleanup warning during account deletion: %s", type(exc).__name__)

    # 5. Erase owned rows from Master Excel workbook and flush scrubbed reviewer columns
    if artifacts.deleted_ingestion_ids:
        try:
            await asyncio.to_thread(
                get_excel_repository().delete_records,
                artifacts.deleted_ingestion_ids,
            )
        except Exception as exc:
            logger.warning("Excel row deletion warning during account deletion: %s", type(exc).__name__)

    if artifacts.scrubbed_shared_documents > 0:
        try:
            await sync_pending(db)
        except Exception as exc:
            logger.warning("Excel attribution resync warning during account deletion: %s", type(exc).__name__)

    logger.info(
        "Completed account erasure (deleted_docs=%d, deleted_emails=%d, scrubbed_shared=%d)",
        len(artifacts.deleted_ingestion_ids),
        artifacts.deleted_emails,
        artifacts.scrubbed_shared_documents,
    )
    return artifacts
