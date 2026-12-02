"""Supabase Storage implementation of :class:`DocumentStorageBackend`.

Stores uploaded documents privately in Supabase Storage under ASCII-safe keys
(``supabase://<bucket>/inbox/<YYYY-MM-DD>/<uuid12><ext>``) while keeping full
backward compatibility for any legacy local-disk paths recorded in PostgreSQL.
"""
import contextlib
from datetime import datetime, timezone
import os
from pathlib import Path
import tempfile
from typing import Iterator, Optional, Tuple
import uuid

from services.storage.base import StoredDocument
from services.storage.local_storage import LocalDocumentStorage
from services.storage.supabase_client import SupabaseStorageClient, validate_object_key

_SUPABASE_URI_PREFIX = "supabase://"
_ALLOWED_EXTENSIONS = frozenset({".pdf", ".png", ".jpg", ".jpeg", ".webp"})


def parse_supabase_uri(stored_path: Optional[str]) -> Optional[Tuple[str, str]]:
    """Parses a ``supabase://<bucket>/<object_key>`` URI into its parts.

    Args:
        stored_path: Persisted storage locator string.

    Returns:
        ``(bucket, object_key)`` if ``stored_path`` is a valid Supabase URI,
        otherwise ``None``.
    """
    if not stored_path or not stored_path.startswith(_SUPABASE_URI_PREFIX):
        return None
    remainder = stored_path[len(_SUPABASE_URI_PREFIX):]
    if "/" not in remainder:
        return None
    bucket, object_key = remainder.split("/", 1)
    if not bucket or not object_key:
        return None
    return bucket, object_key


class SupabaseDocumentStorage:
    """Private Supabase Storage adapter with local-disk fallback for legacy rows."""

    def __init__(self, client: SupabaseStorageClient) -> None:
        """Initializes the adapter around a configured :class:`SupabaseStorageClient`.

        Args:
            client: Authenticated client for the target private bucket.
        """
        self._client = client
        self._local_fallback = LocalDocumentStorage()

    def save(self, original_filename: str, content: bytes, mime_type: str) -> StoredDocument:
        """Uploads validated document bytes under an ASCII-safe object key.

        Using a UUID + lowercase extension for the remote object key avoids
        Supabase Storage HTTP 400 errors on non-ASCII (Hebrew) filenames while
        preserving the exact ``original_filename`` in PostgreSQL.

        Args:
            original_filename: Sanitized original filename (may include Hebrew).
            content: Raw document bytes.
            mime_type: Magic-byte-verified MIME type.

        Returns:
            A :class:`StoredDocument` with a ``supabase://`` locator URI.
        """
        leaf_name = os.path.basename(original_filename or "").strip() or "document"
        ext = Path(leaf_name).suffix.lower()
        if ext not in _ALLOWED_EXTENSIONS:
            ext = ".pdf" if mime_type == "application/pdf" else ".png"

        date_folder = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        object_key = validate_object_key(f"inbox/{date_folder}/{uuid.uuid4().hex[:12]}{ext}")
        self._client.upload_object(object_key, content, mime_type, upsert=False)

        uri = f"{_SUPABASE_URI_PREFIX}{self._client.bucket}/{object_key}"
        return StoredDocument(
            original_filename=leaf_name,
            stored_path=uri,
            mime_type=mime_type,
            size_bytes=len(content),
        )

    def resolve_local_path(self, stored_path: Optional[str]) -> Optional[str]:
        """Resolves legacy local paths; returns ``None`` for ``supabase://`` URIs."""
        if parse_supabase_uri(stored_path) is not None:
            return None
        return self._local_fallback.resolve_local_path(stored_path)

    def read_bytes(self, stored_path: Optional[str]) -> Optional[bytes]:
        """Reads raw bytes from Supabase Storage (or legacy local fallback).

        Enforces bucket isolation so a modified URI pointing at a different
        bucket is rejected cleanly.

        Args:
            stored_path: Persisted ``supabase://`` URI or legacy local path.

        Returns:
            Raw file bytes if accessible and found, otherwise ``None``.
        """
        parsed = parse_supabase_uri(stored_path)
        if parsed is None:
            return self._local_fallback.read_bytes(stored_path)

        bucket, object_key = parsed
        if bucket != self._client.bucket:
            return None
        try:
            validated_key = validate_object_key(object_key)
        except ValueError:
            return None
        return self._client.download_object(validated_key)

    def delete(self, stored_path: Optional[str]) -> bool:
        """Deletes the document from Supabase Storage (or legacy local fallback).

        Args:
            stored_path: Persisted ``supabase://`` URI or legacy local path.

        Returns:
            ``True`` if removed, ``False`` if missing or cross-bucket.
        """
        parsed = parse_supabase_uri(stored_path)
        if parsed is None:
            return self._local_fallback.delete(stored_path)

        bucket, object_key = parsed
        if bucket != self._client.bucket:
            return False
        try:
            validated_key = validate_object_key(object_key)
        except ValueError:
            return False
        return self._client.delete_object(validated_key)

    @contextlib.contextmanager
    def local_path_for_extraction(
        self,
        stored_path: str,
        content: bytes,
        original_filename: str,
    ) -> Iterator[str]:
        """Materializes an ephemeral local temp file and unlinks it on exit.

        Closes the file handle prior to yielding so Windows and Linux readers
        (such as Gemini/OpenAI extraction providers) can reopen the path cleanly.
        """
        _ = stored_path
        ext = Path(original_filename or "").suffix.lower()
        if ext not in _ALLOWED_EXTENSIONS:
            ext = ".bin"
        tmp_path: Optional[str] = None
        try:
            with tempfile.NamedTemporaryFile(
                prefix="bs_extract_",
                suffix=ext,
                delete=False,
            ) as tmp:
                tmp.write(content)
                tmp_path = tmp.name
            yield tmp_path
        finally:
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except FileNotFoundError:
                    pass
