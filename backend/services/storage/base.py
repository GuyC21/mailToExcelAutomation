"""Storage backend abstractions and shared document persistence models.

Defines the :class:`DocumentStorageBackend` protocol so application services
depend on an abstract storage contract rather than concrete filesystem or
Supabase Storage implementations.
"""
from dataclasses import dataclass
from typing import ContextManager, Optional, Protocol


@dataclass
class StoredDocument:
    """Metadata describing a document persisted in configured storage.

    Attributes:
        original_filename: Sanitized original filename for display and headers.
        stored_path: Storage locator (local filesystem path or ``supabase://`` URI).
        mime_type: Magic-byte-verified MIME type (e.g., ``application/pdf``).
        size_bytes: Document payload size in bytes.
    """

    original_filename: str
    stored_path: str
    mime_type: str
    size_bytes: int


class DocumentStorageBackend(Protocol):
    """Strategy interface for persisting, reading, and deleting documents."""

    def save(self, original_filename: str, content: bytes, mime_type: str) -> StoredDocument:
        """Persists validated document bytes and returns its storage metadata.

        Args:
            original_filename: Sanitized original filename.
            content: Raw validated document bytes.
            mime_type: Verified MIME type of the document.

        Returns:
            A :class:`StoredDocument` containing the persisted locator.
        """
        ...

    def read_bytes(self, stored_path: str) -> Optional[bytes]:
        """Reads raw document bytes for the given storage locator.

        Args:
            stored_path: Persisted path or URI recorded on ``DocumentIngestion``.

        Returns:
            The raw document bytes if present and accessible, otherwise ``None``.
        """
        ...

    def resolve_local_path(self, stored_path: str) -> Optional[str]:
        """Resolves a safe local filesystem path when backed by local disk.

        Args:
            stored_path: Persisted path or URI recorded on ``DocumentIngestion``.

        Returns:
            A verified local path inside the inbox directory, or ``None`` if the
            document is stored remotely or missing.
        """
        ...

    def delete(self, stored_path: str) -> bool:
        """Deletes a persisted document by its storage locator.

        Args:
            stored_path: Persisted path or URI recorded on ``DocumentIngestion``.

        Returns:
            ``True`` if the object existed and was deleted, otherwise ``False``.
        """
        ...

    def local_path_for_extraction(
        self,
        stored_path: str,
        content: bytes,
        original_filename: str,
    ) -> ContextManager[str]:
        """Provides a readable local path for extraction providers.

        Local backends yield ``stored_path`` directly; remote backends write a
        short-lived temporary file that is unconditionally deleted on exit so
        supplier PII does not linger on ephemeral disks.

        Args:
            stored_path: Persisted path or URI returned by :meth:`save`.
            content: Raw document bytes already validated in memory.
            original_filename: Sanitized original filename (used for extension).

        Returns:
            A context manager yielding a local file path string.
        """
        ...
