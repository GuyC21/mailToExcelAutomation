"""Local filesystem implementation of :class:`DocumentStorageBackend`.

Confines all reads, writes, and deletions strictly within ``settings.inbox_dir``
using resolved path checks to prevent directory traversal attacks.
"""
import contextlib
from datetime import datetime
import os
from pathlib import Path
from typing import Iterator, Optional
import uuid

from config import get_settings
from services.storage.base import StoredDocument


class LocalDocumentStorage:
    """Stores incoming documents in dated subdirectories under ``inbox_dir``."""

    @staticmethod
    def _inbox_root() -> Path:
        """Resolves the configured inbox directory dynamically."""
        return Path(get_settings().inbox_dir).resolve()

    def save(self, original_filename: str, content: bytes, mime_type: str) -> StoredDocument:
        """Writes validated document bytes into ``<inbox_dir>/<date>/<uuid>_<name>``.

        Args:
            original_filename: Sanitized filename (path separators stripped).
            content: Raw document bytes.
            mime_type: Verified MIME type.

        Returns:
            A :class:`StoredDocument` pointing to the saved local path.
        """
        settings = get_settings()
        leaf_name = os.path.basename(original_filename or "").strip() or "document"
        folder = os.path.join(settings.inbox_dir, datetime.now().strftime("%Y-%m-%d"))
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"{uuid.uuid4().hex[:12]}_{leaf_name}")
        resolved_path = Path(path).resolve()
        resolved_path.relative_to(self._inbox_root())
        with open(resolved_path, "wb") as handle:
            handle.write(content)
        return StoredDocument(
            original_filename=leaf_name,
            stored_path=str(path),
            mime_type=mime_type,
            size_bytes=len(content),
        )

    def resolve_local_path(self, stored_path: Optional[str]) -> Optional[str]:
        """Resolves ``stored_path`` and confirms it resides inside ``inbox_dir``.

        Args:
            stored_path: Persisted path recorded on ``DocumentIngestion``.

        Returns:
            Resolved absolute path string if safe and present, otherwise ``None``.
        """
        if not stored_path or stored_path.startswith("supabase://"):
            return None
        inbox_root = self._inbox_root()
        try:
            candidate = Path(stored_path).resolve()
            candidate.relative_to(inbox_root)
        except (OSError, ValueError):
            return None
        return str(candidate) if candidate.is_file() else None

    def read_bytes(self, stored_path: Optional[str]) -> Optional[bytes]:
        """Reads document bytes from local storage if safe and present.

        Args:
            stored_path: Persisted path recorded on ``DocumentIngestion``.

        Returns:
            Raw file bytes or ``None`` if absent or outside ``inbox_dir``.
        """
        safe_path = self.resolve_local_path(stored_path)
        if not safe_path:
            return None
        try:
            with open(safe_path, "rb") as handle:
                return handle.read()
        except OSError:
            return None

    def delete(self, stored_path: Optional[str]) -> bool:
        """Safely deletes a local document file inside ``inbox_dir``.

        Args:
            stored_path: Persisted path recorded on ``DocumentIngestion``.

        Returns:
            ``True`` if removed, ``False`` if absent or outside ``inbox_dir``.
        """
        safe_path = self.resolve_local_path(stored_path)
        if not safe_path:
            return False
        try:
            os.remove(safe_path)
            return True
        except FileNotFoundError:
            return False

    @contextlib.contextmanager
    def local_path_for_extraction(
        self,
        stored_path: str,
        content: bytes,
        original_filename: str,
    ) -> Iterator[str]:
        """Yields the already-persisted local path directly for extraction."""
        _ = content, original_filename
        yield stored_path
