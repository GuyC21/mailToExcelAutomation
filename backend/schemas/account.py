"""Pydantic request and response schemas for self-service account settings."""
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class ChangePasswordRequest(BaseModel):
    """Payload submitted by an authenticated user to change their password."""

    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(
        ...,
        min_length=1,
        max_length=128,
        description="Current account password required for re-authentication.",
    )
    new_password: str = Field(
        ...,
        min_length=8,
        max_length=128,
        description="New account password (8 to 128 characters, distinct from current_password).",
    )


class ChangePasswordResponse(BaseModel):
    """Confirmation payload returned after a successful password change."""

    status: str = Field(default="ok", description="Operation status code.")
    message: str = Field(..., description="Localized Hebrew confirmation message.")
    access_token: Optional[str] = Field(
        default=None,
        description="Freshly issued Supabase access token after credential rotation.",
    )
    refresh_token: Optional[str] = Field(
        default=None,
        description="Freshly issued Supabase refresh token after credential rotation.",
    )
    expires_in: Optional[int] = Field(
        default=None,
        description="Rotated access token lifetime in seconds.",
    )


class DeleteAccountResponse(BaseModel):
    """Confirmation payload returned after full user and data erasure."""

    status: str = Field(default="ok", description="Operation status code.")
    message: str = Field(..., description="Localized Hebrew confirmation message.")
    deleted_documents: int = Field(
        default=0,
        description="Number of user-owned documents erased from DB, storage, and Excel.",
    )
