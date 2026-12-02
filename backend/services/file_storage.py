"""Safe validation and persistence facade for incoming documents.

Untrusted filenames are never used as paths: files are validated against
magic bytes before delegating storage to the configured strategy
(:class:`LocalDocumentStorage` or :class:`SupabaseDocumentStorage`).
"""
import os
import re
from typing import ContextManager, Optional

from config import get_settings
from services.storage import get_storage_backend
from services.storage.base import StoredDocument
from services.storage.local_storage import LocalDocumentStorage

# extension -> (mime type, magic-byte prefix check)
_SUPPORTED = {
    ".pdf": ("application/pdf", lambda b: b.startswith(b"%PDF")),
    ".png": ("image/png", lambda b: b.startswith(b"\x89PNG")),
    ".jpg": ("image/jpeg", lambda b: b.startswith(b"\xff\xd8\xff")),
    ".jpeg": ("image/jpeg", lambda b: b.startswith(b"\xff\xd8\xff")),
    ".webp": ("image/webp", lambda b: b[:4] == b"RIFF" and b[8:12] == b"WEBP"),
}
_UNSAFE_CHARS = re.compile(r"[^\w.\- ()]", re.UNICODE)


class UnsupportedDocumentError(ValueError):
    """The file is not a supported, well-formed document (HTTP 400/415)."""


def safe_filename(filename: Optional[str]) -> str:
    """Strips directories and unsafe characters; keeps Hebrew letters.

    Security measure: Prevents directory traversal attacks and sanitizes
    untrusted user input before writing to storage or rendering headers.

    Args:
        filename: The original filename provided by the client.

    Returns:
        A sanitized, safe filename string.
    """
    base = os.path.basename((filename or "").replace("\\", "/")).strip()
    cleaned = _UNSAFE_CHARS.sub("_", base).strip(". ")
    return cleaned[:120] or "document"


def detect_document_type(filename: str, content: bytes) -> Optional[str]:
    """Returns the MIME type if the file is a supported document, else ``None``."""
    extension = os.path.splitext(filename.lower())[1]
    spec = _SUPPORTED.get(extension)
    if spec and spec[1](content[:16]):
        return spec[0]
    return None


def store_document(filename: str, content: bytes) -> StoredDocument:
    """Validates and saves a document using the configured storage backend.

    Verifies non-empty payload, upload size cap, and magic-byte MIME signature
    before delegating persistence to local disk or private Supabase Storage.

    Args:
        filename: The untrusted original filename.
        content: The raw file bytes.

    Returns:
        Metadata describing the successfully stored document.

    Raises:
        UnsupportedDocumentError: For empty, oversized, or unsupported files.
    """
    settings = get_settings()
    name = safe_filename(filename)
    if not content:
        raise UnsupportedDocumentError(f"הקובץ '{name}' ריק")
    if len(content) > settings.max_upload_mb * 1024 * 1024:
        raise UnsupportedDocumentError(f"הקובץ '{name}' גדול מ-{settings.max_upload_mb}MB")
    mime_type = detect_document_type(name, content)
    if not mime_type:
        raise UnsupportedDocumentError(f"הקובץ '{name}' אינו PDF או תמונה נתמכת")
    return get_storage_backend().save(name, content, mime_type)


def resolve_inbox_file(stored_path: Optional[str]) -> Optional[str]:
    """Resolves a stored document path and verifies it exists inside ``inbox_dir``.

    Prevents directory traversal or arbitrary local file read if a stored path
    points outside the configured inbox directory, and returns ``None`` for
    missing files or remote ``supabase://`` URIs.

    Args:
        stored_path: Persisted file path or URI recorded on ``DocumentIngestion``.

    Returns:
        The resolved absolute file path if safe and present, otherwise ``None``.
    """
    return LocalDocumentStorage().resolve_local_path(stored_path)


def read_stored_document(stored_path: Optional[str]) -> Optional[bytes]:
    """Reads raw document bytes from the configured storage backend.

    Args:
        stored_path: Persisted file path or ``supabase://`` URI.

    Returns:
        Document bytes if present and authorized, otherwise ``None``.
    """
    if not stored_path:
        return None
    return get_storage_backend().read_bytes(stored_path)


def delete_stored_document(stored_path: Optional[str]) -> bool:
    """Safely removes a document from local inbox or remote storage.

    Args:
        stored_path: Persisted file path or URI recorded on ``DocumentIngestion``.

    Returns:
        ``True`` if a stored object was removed, ``False`` if absent or invalid.
    """
    if not stored_path:
        return False
    return get_storage_backend().delete(stored_path)


def extraction_file_context(stored: StoredDocument, content: bytes) -> ContextManager[str]:
    """Returns a context manager yielding a local path for AI extraction.

    Args:
        stored: Storage metadata returned by :func:`store_document`.
        content: Raw validated document bytes.

    Returns:
        Context manager yielding a readable local filesystem path.
    """
    return get_storage_backend().local_path_for_extraction(
        stored.stored_path,
        content,
        stored.original_filename,
    )
