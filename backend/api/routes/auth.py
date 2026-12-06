"""API endpoints for user authentication introspection and administrator approvals."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from api.dependencies.auth import get_current_user, require_admin
from api.rate_limit import RateLimiter
from config import get_settings
from database import get_db
from models.user import UserProfile, UserStatus
from schemas.auth import (
    AdminUserListResponse,
    DemoLoginResponse,
    DemoStatusResponse,
    SyncProfileRequest,
    UpdateUserStatusRequest,
    UserProfileResponse,
)
from services.auth.demo_service import (
    DemoAccountSuspendedError,
    DemoLoginDisabledError,
    DemoUpstreamAuthError,
    authenticate_demo_visitor,
    is_demo_user,
)
import services.auth.user_service as user_svc

router = APIRouter()
_demo_login_ip_limit = RateLimiter(max_requests=10, window_seconds=60, use_credentials=False)
_demo_login_global_limit = RateLimiter(max_requests=60, window_seconds=60, use_credentials=False, global_scope=True)


def _to_profile_response(user: UserProfile) -> UserProfileResponse:
    """Serializes a ``UserProfile`` model and attaches the computed ``is_demo`` flag.

    Args:
        user: Resolved ``UserProfile`` record.

    Returns:
        Validated ``UserProfileResponse`` with ``is_demo`` populated.
    """
    base = UserProfileResponse.model_validate(user)
    return base.model_copy(update={"is_demo": is_demo_user(user)})


@router.post(
    "/auth/sync-profile",
    response_model=UserProfileResponse,
    summary="Synchronize user profile upon registration",
)
async def sync_profile(
    payload: SyncProfileRequest,
    current_user: UserProfile = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserProfileResponse:
    """Synchronizes or updates the caller's display name after registration.

    Called by the frontend immediately after a successful Supabase signUp call
    to store full_name and ensure a local UserProfile record exists with PENDING status.

    Args:
        payload: Metadata payload containing the user's full name.
        current_user: The authenticated UserProfile resolved from the JWT.
        db: Active asynchronous database session.

    Returns:
        The synchronized UserProfileResponse.
    """
    updated = await user_svc.sync_user_display_name(db=db, user=current_user, full_name=payload.full_name)
    return _to_profile_response(updated)


@router.get(
    "/auth/me",
    response_model=UserProfileResponse,
    summary="Get current authenticated user profile and approval status",
)
async def get_me(
    current_user: UserProfile = Depends(get_current_user),
) -> UserProfileResponse:
    """Returns the caller's authenticated profile and current lifecycle approval status.

    Does not require APPROVED status so that pending or rejected users can inspect
    their state and be redirected to appropriate waiting screens.

    Args:
        current_user: The authenticated UserProfile resolved from the JWT.

    Returns:
        The caller's UserProfileResponse.
    """
    return _to_profile_response(current_user)


@router.get(
    "/auth/demo-status",
    response_model=DemoStatusResponse,
    summary="Check whether one-click Demo Visitor Login is enabled",
)
async def get_demo_status(response: Response) -> DemoStatusResponse:
    """Advertises whether server-brokered Demo Visitor Login is available.

    Args:
        response: FastAPI response object used to set ``Cache-Control: no-store``.

    Returns:
        ``DemoStatusResponse`` indicating whether demo login is configured and enabled.
    """
    response.headers["Cache-Control"] = "no-store"
    return DemoStatusResponse(enabled=get_settings().is_demo_configured)


@router.post(
    "/auth/demo-login",
    response_model=DemoLoginResponse,
    summary="Obtain a pre-approved non-admin Demo Visitor session",
    dependencies=[Depends(_demo_login_ip_limit), Depends(_demo_login_global_limit)],
)
async def demo_login(
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> DemoLoginResponse:
    """Brokers a genuine Supabase session for the pre-approved Demo Visitor account.

    Enforces IP-only and global sliding-window throttling to protect Supabase Auth
    quotas, keeps all demo credentials strictly server-side, and returns a non-admin
    (``role = USER``) approved session.

    Args:
        response: FastAPI response object used to set anti-caching headers.
        db: Active asynchronous database session.

    Returns:
        ``DemoLoginResponse`` carrying Supabase tokens and the Demo Visitor profile.

    Raises:
        HTTPException: 404 when disabled, 403 when suspended by admin, or 503 on
            upstream authentication failure.
    """
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    try:
        result = await authenticate_demo_visitor(db)
    except DemoLoginDisabledError as error:
        raise HTTPException(status_code=404, detail="כניסת דמו אינה פעילה בסביבה זו") from error
    except DemoAccountSuspendedError as error:
        raise HTTPException(status_code=403, detail="חשבון הדמו מושהה כעת על ידי מנהל המערכת") from error
    except DemoUpstreamAuthError as error:
        raise HTTPException(
            status_code=503,
            detail="שירות האימות לדמו אינו זמין כעת. נסה שוב בעוד מספר רגעים.",
        ) from error

    return DemoLoginResponse(
        access_token=result.access_token,
        refresh_token=result.refresh_token,
        expires_in=result.expires_in,
        token_type=result.token_type,
        profile=_to_profile_response(result.profile),
    )


@router.get(
    "/admin/users",
    response_model=AdminUserListResponse,
    summary="List users for administrator review and approvals",
)
async def list_users(
    status: Optional[UserStatus] = Query(None, description="Filter by approval status"),
    _admin: UserProfile = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminUserListResponse:
    """Returns all registered users with their approval status.

    Restricted to system administrators.

    Args:
        status: Optional UserStatus filter (PENDING, APPROVED, REJECTED, SUSPENDED).
        _admin: Verifies that caller has role == ADMIN.
        db: Active asynchronous database session.

    Returns:
        AdminUserListResponse containing the list of user profiles.
    """
    users = await user_svc.list_users(db=db, status_filter=status)
    items = [_to_profile_response(u) for u in users]
    return AdminUserListResponse(users=items, total=len(items))


@router.patch(
    "/admin/users/{user_id}/status",
    response_model=UserProfileResponse,
    summary="Update a user's approval status (Approve, Reject, Suspend)",
)
async def update_status(
    user_id: str,
    payload: UpdateUserStatusRequest,
    admin: UserProfile = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> UserProfileResponse:
    """Updates a user's approval status and synchronizes metadata with Supabase.

    Restricted to system administrators.

    Args:
        user_id: Unique UUID of the target user.
        payload: Target status (APPROVED, REJECTED, SUSPENDED) and optional notes.
        admin: Verifies that caller has role == ADMIN.
        db: Active asynchronous database session.

    Returns:
        The updated UserProfileResponse.

    Raises:
        HTTPException: 400 if an admin attempts to lock themselves out, 404 if
            the target user was not found.
    """
    try:
        if payload.status == UserStatus.APPROVED:
            updated = await user_svc.approve_user(db=db, user_id=user_id, approver_id=admin.id)
        elif payload.status == UserStatus.REJECTED:
            updated = await user_svc.reject_user(db=db, user_id=user_id, approver_id=admin.id)
        else:
            updated = await user_svc.change_user_status(
                db=db,
                user_id=user_id,
                status=payload.status,
                approver_id=admin.id,
            )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    if not updated:
        raise HTTPException(status_code=404, detail="המשתמש המבוקש לא נמצא")

    return _to_profile_response(updated)
