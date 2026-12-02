"""Storage strategy factory for BillingStream document persistence."""
from typing import Optional

from config import get_settings
from services.storage.base import DocumentStorageBackend, StoredDocument
from services.storage.local_storage import LocalDocumentStorage
from services.storage.supabase_client import SupabaseStorageClient
from services.storage.supabase_storage import SupabaseDocumentStorage

__all__ = [
    "DocumentStorageBackend",
    "LocalDocumentStorage",
    "StoredDocument",
    "SupabaseDocumentStorage",
    "SupabaseStorageClient",
    "get_storage_backend",
    "get_supabase_client",
]


def get_supabase_client() -> Optional[SupabaseStorageClient]:
    """Builds a :class:`SupabaseStorageClient` when durable storage is enabled.

    Returns:
        Configured :class:`SupabaseStorageClient`, or ``None`` when running in
        local-disk/offline test mode.
    """
    settings = get_settings()
    if not settings.use_supabase_storage:
        return None
    return SupabaseStorageClient(
        supabase_url=settings.supabase_url,
        service_role_key=settings.supabase_service_role_key,
        bucket=settings.supabase_storage_bucket,
    )


def get_storage_backend() -> DocumentStorageBackend:
    """Selects the active document storage strategy from runtime settings.

    Returns:
        :class:`SupabaseDocumentStorage` when Supabase Storage credentials are
        configured, otherwise :class:`LocalDocumentStorage`.
    """
    client = get_supabase_client()
    if client is not None:
        return SupabaseDocumentStorage(client)
    return LocalDocumentStorage()
