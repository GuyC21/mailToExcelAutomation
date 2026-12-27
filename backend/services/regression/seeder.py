"""Regression suite seeding and private Supabase Storage synchronization.

Ensures the default ground-truth regression suite bundled inside
``backend/seed_data/regression_suite/`` is available even when deployed with a
``backend/`` container root, persists custom cases added in ``/labeling`` across
ephemeral Render restarts via private Supabase Storage, and preserves Admin
deletions permanently.
"""
import asyncio
import logging
from pathlib import Path
import re
import shutil
from typing import Optional

from sqlalchemy.exc import IntegrityError

from database import async_session
from models.app_metadata import AppMetadata
from services.regression.runner import (
    DOCUMENT_EXTENSIONS,
    EXPECTED_SUFFIX,
    default_suite_dir,
    discover_cases,
    guess_mime_type,
)
from services.storage import get_supabase_client
from services.storage.supabase_client import SupabaseStorageClient

logger = logging.getLogger("billingstream.regression.seeder")

_REGRESSION_SEEDED_KEY = "regression_suite_seeded"
_REMOTE_PREFIX = "regression_suite"
_SAFE_STEM_PATTERN = re.compile(r"^[a-zA-Z0-9\-_]{1,80}$")


def bundled_seed_dir() -> Path:
    """Resolves the bundled seed regression suite directory.

    Prefers ``backend/seed_data/regression_suite/`` (available inside ``backend/``
    container builds) and falls back to the repository-root
    ``data/regression_suite/`` during local source checkouts.

    Returns:
        Path to the seed directory containing sample ground-truth pairs.
    """
    backend_seed = Path(__file__).resolve().parents[2] / "seed_data" / "regression_suite"
    if backend_seed.is_dir():
        return backend_seed
    return Path(__file__).resolve().parents[3] / "data" / "regression_suite"


def seed_regression_suite_if_empty(
    target_dir: Optional[Path] = None,
    seed_dir: Optional[Path] = None,
) -> int:
    """Copies bundled sample ground-truth pairs when ``target_dir`` has no cases.

    Idempotent: if at least one paired ``(document, *_expected.json)`` case
    already exists in ``target_dir``, no files are copied or overwritten.

    Args:
        target_dir: Destination regression suite directory (defaults to
            :func:`default_suite_dir`).
        seed_dir: Source seed directory (defaults to :func:`bundled_seed_dir`).

    Returns:
        Number of paired regression cases copied into ``target_dir``.
    """
    target = target_dir if target_dir is not None else default_suite_dir()
    source = seed_dir if seed_dir is not None else bundled_seed_dir()
    target.mkdir(parents=True, exist_ok=True)

    existing_cases, _ = discover_cases(target)
    if existing_cases:
        return 0
    if not source.is_dir():
        return 0

    seed_cases, _ = discover_cases(source)
    copied = 0
    for case in seed_cases:
        doc_dest = target / case.document_path.name
        exp_dest = target / case.expected_path.name
        if not doc_dest.exists():
            shutil.copy2(case.document_path, doc_dest)
        if not exp_dest.exists():
            shutil.copy2(case.expected_path, exp_dest)
        copied += 1
    if copied:
        logger.info("Seeded %d bundled regression cases into %s", copied, target)
    return copied


def push_case_to_supabase(
    client: SupabaseStorageClient,
    doc_path: Path,
    doc_mime: str,
    expected_path: Path,
    *,
    remove_stale_exts: bool = True,
) -> None:
    """Uploads one paired regression case (document + expected JSON) to Supabase.

    Args:
        client: Configured :class:`SupabaseStorageClient`.
        doc_path: Local path to the source document file.
        doc_mime: Verified MIME type of ``doc_path``.
        expected_path: Local path to the ``<stem>_expected.json`` file.
        remove_stale_exts: When ``True``, deletes remote document siblings under
            the same stem whose file extension changed.
    """
    stem = doc_path.stem
    doc_key = f"{_REMOTE_PREFIX}/{doc_path.name}"
    exp_key = f"{_REMOTE_PREFIX}/{expected_path.name}"

    if remove_stale_exts:
        for existing_key in client.list_objects(_REMOTE_PREFIX):
            filename = existing_key.split("/", 1)[1]
            ext = Path(filename).suffix.lower()
            if (
                existing_key != doc_key
                and Path(filename).stem == stem
                and ext in DOCUMENT_EXTENSIONS
            ):
                client.delete_object(existing_key)

    client.upload_object(doc_key, doc_path.read_bytes(), doc_mime, upsert=True)
    client.upload_object(exp_key, expected_path.read_bytes(), "application/json", upsert=True)


def delete_case_from_supabase(client: SupabaseStorageClient, stem: str) -> bool:
    """Removes a labeled regression case and its ground truth from Supabase Storage.

    Args:
        client: Configured :class:`SupabaseStorageClient`.
        stem: Sanitised ASCII case stem.

    Returns:
        ``True`` if one or more remote objects were removed, ``False`` otherwise.

    Raises:
        ValueError: If ``stem`` fails safe identifier validation.
    """
    if not _SAFE_STEM_PATTERN.fullmatch(stem or ""):
        raise ValueError(f"Invalid regression case stem: {stem!r}")

    removed = False
    target_expected = f"{_REMOTE_PREFIX}/{stem}{EXPECTED_SUFFIX}"
    for key in client.list_objects(_REMOTE_PREFIX):
        filename = key.split("/", 1)[1]
        is_expected = key == target_expected
        is_doc = Path(filename).stem == stem and Path(filename).suffix.lower() in DOCUMENT_EXTENSIONS
        if is_expected or is_doc:
            if client.delete_object(key):
                removed = True
    return removed


def hydrate_suite_from_supabase(
    client: SupabaseStorageClient,
    target_dir: Optional[Path] = None,
) -> int:
    """Mirrors the remote ``regression_suite/`` bucket prefix onto local disk.

    Downloads every remote case file into ``target_dir`` and deletes local
    files no longer present in Supabase Storage so Admin deletions stay
    deleted across container restarts.

    Args:
        client: Configured :class:`SupabaseStorageClient`.
        target_dir: Local suite directory (defaults to :func:`default_suite_dir`).

    Returns:
        Count of remote files synchronized to ``target_dir``.
    """
    target = target_dir if target_dir is not None else default_suite_dir()
    target.mkdir(parents=True, exist_ok=True)
    resolved_target = target.resolve()

    remote_keys = client.list_objects(_REMOTE_PREFIX)
    remote_filenames: set[str] = set()
    synced = 0

    for key in remote_keys:
        filename = key.split("/", 1)[1]
        dest = (target / filename).resolve()
        # Defense-in-depth confinement against malformed remote object keys
        dest.relative_to(resolved_target)
        data = client.download_object(key)
        if data is not None:
            # Atomic write via hidden temp sibling prevents half-written reads
            # while background cloud hydration runs concurrently after startup.
            tmp_dest = dest.with_name(f".{filename}.tmp")
            tmp_dest.write_bytes(data)
            tmp_dest.replace(dest)
            remote_filenames.add(filename)
            synced += 1

    for local_file in target.iterdir():
        if not local_file.is_file() or local_file.name == "README.md" or local_file.name.startswith("."):
            continue
        if local_file.name not in remote_filenames:
            local_file.unlink()

    return synced


async def _is_suite_seeded_in_db() -> bool:
    """Checks PostgreSQL metadata to determine if initial suite seeding already ran."""
    async with async_session() as session:
        row = await session.get(AppMetadata, _REGRESSION_SEEDED_KEY)
        return row is not None and row.value == "1"


async def _mark_suite_seeded_in_db() -> None:
    """Records one-time suite seeding completion in PostgreSQL idempotently."""
    async with async_session() as session:
        existing = await session.get(AppMetadata, _REGRESSION_SEEDED_KEY)
        if existing is not None:
            return
        session.add(AppMetadata(key=_REGRESSION_SEEDED_KEY, value="1"))
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()


async def initialize_storage_and_suite() -> None:
    """Initializes durable storage and hydrates/seeds the regression suite at boot.

    In local/offline mode (no Supabase Storage credentials), seeds the bundled
    samples into ``default_suite_dir()`` if empty. When Supabase Storage is
    configured, provisions the private bucket, performs one-time initial seeding
    on fresh deployments (tracked in ``app_metadata``), and hydrates from
    Supabase Storage on subsequent restarts so custom labeled cases persist and
    Admin deletions are never resurrected.
    """
    client = get_supabase_client()
    if client is None:
        await asyncio.to_thread(seed_regression_suite_if_empty)
        return

    try:
        bucket_ok = await asyncio.to_thread(client.ensure_private_bucket)
        if not bucket_ok:
            logger.warning("Supabase Storage bucket unavailable; falling back to local regression suite seeding.")
            await asyncio.to_thread(seed_regression_suite_if_empty)
            return

        already_seeded = await _is_suite_seeded_in_db()
        if not already_seeded:
            remote_keys = await asyncio.to_thread(client.list_objects, _REMOTE_PREFIX)
            if remote_keys:
                await asyncio.to_thread(hydrate_suite_from_supabase, client, default_suite_dir())
            else:
                await asyncio.to_thread(seed_regression_suite_if_empty)
                cases, _ = await asyncio.to_thread(discover_cases, default_suite_dir())
                for case in cases:
                    mime = guess_mime_type(case.document_path)
                    await asyncio.to_thread(
                        push_case_to_supabase,
                        client,
                        case.document_path,
                        mime,
                        case.expected_path,
                        remove_stale_exts=False,
                    )
            await _mark_suite_seeded_in_db()
        else:
            synced = await asyncio.to_thread(hydrate_suite_from_supabase, client, default_suite_dir())
            logger.info("Hydrated %d regression suite files from private Supabase Storage.", synced)
    except Exception as exc:
        logger.warning(
            "Supabase regression suite sync encountered an error (%s); ensuring local fallback.",
            type(exc).__name__,
        )
        await asyncio.to_thread(seed_regression_suite_if_empty)
