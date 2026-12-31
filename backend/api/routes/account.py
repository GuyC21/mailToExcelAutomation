"""Self-service account settings endpoints (password change and full user deletion).

All endpoints in this router enforce ``require_non_demo_user`` (verified JWT,
``status == APPROVED``, and non-demo identity) plus sliding-window rate limits
and ``Cache-Control: no-store`` anti-caching headers.
"""
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from sqlalchemy.ext.asyncio import AsyncSession

from api.dependencies.auth import require_non_demo_user
from api.rate_limit import RateLimiter
from database import get_db
from models.user import UserProfile
from schemas.account import (
    ChangePasswordRequest,
    ChangePasswordResponse,
    DeleteAccountResponse,
)
from services.auth.account_service import (
    AccountOperationForbiddenError,
    AccountUpstreamError,
    InvalidCurrentPasswordError,
    PasswordPolicyError,
    change_user_password,
    delete_user_account_and_data,
)

router = APIRouter()
_password_rate_limit = RateLimiter(max_requests=8, window_seconds=60)
_delete_account_rate_limit = RateLimiter(max_requests=5, window_seconds=60)


def _extract_raw_bearer(authorization: Optional[str]) -> Optional[str]:
    """Extracts the raw JWT string from an ``Authorization: Bearer ...`` header."""
    if isinstance(authorization, str) and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        return token or None
    return None


@router.post(
    "/password",
    response_model=ChangePasswordResponse,
    summary="Change the authenticated user's password after current-password verification",
    dependencies=[Depends(_password_rate_limit)],
)
async def update_password(
    payload: ChangePasswordRequest,
    response: Response,
    current_user: UserProfile = Depends(require_non_demo_user),
) -> ChangePasswordResponse:
    """Changes the caller's password after verifying their current password.

    Locked (``HTTP 403``) for the Demo Visitor account and unapproved accounts.

    Args:
        payload: Validated current and new passwords (never logged).
        response: FastAPI response object used to set anti-caching headers.
        current_user: Verified, approved, non-demo ``UserProfile``.

    Returns:
        ``ChangePasswordResponse`` with confirmation copy and rotated tokens.

    Raises:
        HTTPException: 400 on wrong current password or policy violation,
            403 for demo/synthetic users, or 503 if Supabase Auth is unavailable.
    """
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    try:
        result = await change_user_password(
            current_user,
            current_password=payload.current_password,
            new_password=payload.new_password,
        )
    except AccountOperationForbiddenError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except (InvalidCurrentPasswordError, PasswordPolicyError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except AccountUpstreamError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error

    return ChangePasswordResponse(
        status="ok",
        message="הסיסמה עודכנה בהצלחה.",
        access_token=result.access_token,
        refresh_token=result.refresh_token,
        expires_in=result.expires_in,
    )


@router.delete(
    "",
    response_model=DeleteAccountResponse,
    summary="Permanently delete the authenticated user and 100% of their system data",
    dependencies=[Depends(_delete_account_rate_limit)],
)
async def delete_account(
    response: Response,
    authorization: Optional[str] = Header(None),
    current_user: UserProfile = Depends(require_non_demo_user),
    db: AsyncSession = Depends(get_db),
) -> DeleteAccountResponse:
    """Permanently erases the caller's user account and all associated data.

    Deletes the identity from Supabase Auth, revokes active JWTs, purges all
    owned Sandbox documents, files, simulated emails, and Excel rows, scrubs
    personal attribution from shared operational records, and deletes the
    caller's ``UserProfile``.

    Args:
        response: FastAPI response object used to set anti-caching headers.
        authorization: Raw ``Authorization`` header used for immediate JWT revocation.
        current_user: Verified, approved, non-demo ``UserProfile``.
        db: Active asynchronous database session.

    Returns:
        ``DeleteAccountResponse`` summarizing completion.

    Raises:
        HTTPException: 403 for demo/unapproved users, or 503 if Supabase Admin API fails.
    """
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    try:
        artifacts = await delete_user_account_and_data(
            db,
            current_user,
            raw_token=_extract_raw_bearer(authorization),
        )
    except AccountOperationForbiddenError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except AccountUpstreamError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error

    return DeleteAccountResponse(
        status="ok",
        message="המשתמש וכל הנתונים המשויכים אליו נמחקו לצמיתות.",
        deleted_documents=len(artifacts.deleted_ingestion_ids),
    )
