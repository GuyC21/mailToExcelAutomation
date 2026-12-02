"""Low-level HTTP client for private Supabase Storage REST operations.

Reuses ``httpx`` (already in ``requirements.txt``) to avoid extra third-party
dependencies while enforcing strict allowlist validation on bucket names and
object keys before making any outbound request.
"""
import logging
import re
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger("billingstream.storage.supabase")

_BUCKET_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{1,62}$")
_OBJECT_KEY_PATTERN = re.compile(
    r"^(?:"
    r"inbox/[0-9]{4}-[0-9]{2}-[0-9]{2}/[0-9a-f]{12}\.(?:pdf|png|jpg|jpeg|webp)"
    r"|"
    r"regression_suite/[a-zA-Z0-9\-_]{1,80}(?:_expected\.json|\.(?:pdf|png|jpg|jpeg|tif|tiff|webp))"
    r")$"
)
_ALLOWED_LIST_PREFIXES = frozenset({"inbox", "regression_suite"})


def validate_bucket_name(bucket: str) -> str:
    """Validates a Supabase Storage bucket name against safe S3/GCS characters.

    Args:
        bucket: Configured storage bucket name.

    Returns:
        Cleaned bucket name string.

    Raises:
        ValueError: If ``bucket`` is empty or contains disallowed characters.
    """
    cleaned = (bucket or "").strip()
    if not _BUCKET_PATTERN.fullmatch(cleaned):
        raise ValueError(f"Invalid Supabase Storage bucket name: {bucket!r}")
    return cleaned


def validate_object_key(object_key: str) -> str:
    """Validates a Supabase Storage object key against strict prefix allowlists.

    Prevents path traversal (``..``), unexpected directory prefixes, and raw
    unencoded special characters before constructing storage API URLs.

    Args:
        object_key: Relative object key within the bucket.

    Returns:
        The validated object key.

    Raises:
        ValueError: If ``object_key`` does not match the strict allowlist.
    """
    cleaned = (object_key or "").strip().lstrip("/")
    if not _OBJECT_KEY_PATTERN.fullmatch(cleaned):
        raise ValueError(f"Invalid or disallowed storage object key: {object_key!r}")
    return cleaned


class SupabaseStorageClient:
    """Server-to-server client for a single private Supabase Storage bucket."""

    def __init__(
        self,
        supabase_url: str,
        service_role_key: str,
        bucket: str,
        *,
        transport: Optional[httpx.BaseTransport] = None,
        timeout: float = 20.0,
    ) -> None:
        """Initializes the Supabase Storage client.

        Args:
            supabase_url: Base project URL (e.g., ``https://xyz.supabase.co``).
            service_role_key: Supabase service role secret (server-side only).
            bucket: Private bucket identifier.
            transport: Optional ``httpx`` transport for deterministic unit tests.
            timeout: Per-request HTTP timeout in seconds.

        Raises:
            ValueError: If URL, key, or bucket fails validation.
        """
        base = (supabase_url or "").strip().rstrip("/")
        if not base.startswith(("https://", "http://")):
            raise ValueError("SUPABASE_URL must start with https:// or http://")
        key = (service_role_key or "").strip()
        if not key:
            raise ValueError("SUPABASE_SERVICE_ROLE_KEY must not be empty")

        self._base_url = base
        self._key = key
        self._bucket = validate_bucket_name(bucket)
        self._transport = transport
        self._timeout = timeout

    @property
    def bucket(self) -> str:
        """Configured private Supabase Storage bucket name."""
        return self._bucket

    def _auth_headers(self, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        """Builds authorization headers carrying the server-side service role key."""
        headers = {
            "Authorization": f"Bearer {self._key}",
            "apikey": self._key,
        }
        if extra:
            headers.update(extra)
        return headers

    def _http_client(self) -> httpx.Client:
        """Creates a short-lived ``httpx.Client`` honoring optional test transport."""
        kwargs: Dict[str, Any] = {"timeout": self._timeout}
        if self._transport is not None:
            kwargs["transport"] = self._transport
        return httpx.Client(**kwargs)

    @staticmethod
    def _is_not_found(response: httpx.Response) -> bool:
        """Detects Supabase Storage missing-resource responses across API versions."""
        if response.status_code == 404:
            return True
        if response.status_code == 400:
            lowered = response.text.lower()
            return "not found" in lowered or "not_found" in lowered or "no such" in lowered
        return False

    def ensure_private_bucket(self) -> bool:
        """Ensures the target bucket exists and is configured as private.

        Automatically creates the bucket with ``public=False`` on first use and
        hardens an accidentally public bucket back to ``public=False``.

        Returns:
            ``True`` when the private bucket is verified/created, ``False`` on
            transient errors so callers can degrade gracefully.
        """
        bucket_url = f"{self._base_url}/storage/v1/bucket/{self._bucket}"
        try:
            with self._http_client() as client:
                resp = client.get(bucket_url, headers=self._auth_headers())
                if resp.status_code == 200:
                    data = resp.json()
                    if data.get("public") is True:
                        logger.warning(
                            "Supabase bucket '%s' was public; updating to private (public=False).",
                            self._bucket,
                        )
                        upd = client.put(
                            bucket_url,
                            headers=self._auth_headers({"Content-Type": "application/json"}),
                            json={"id": self._bucket, "name": self._bucket, "public": False},
                        )
                        if upd.status_code >= 400:
                            logger.warning(
                                "Failed to harden bucket '%s' to private (HTTP %s).",
                                self._bucket,
                                upd.status_code,
                            )
                            return False
                    return True

                if self._is_not_found(resp):
                    create_url = f"{self._base_url}/storage/v1/bucket"
                    created = client.post(
                        create_url,
                        headers=self._auth_headers({"Content-Type": "application/json"}),
                        json={"id": self._bucket, "name": self._bucket, "public": False},
                    )
                    if created.status_code in (200, 201, 409) or "already exists" in created.text.lower():
                        logger.info("Provisioned private Supabase Storage bucket '%s'.", self._bucket)
                        return True
                    logger.warning(
                        "Failed to create private bucket '%s' (HTTP %s).",
                        self._bucket,
                        created.status_code,
                    )
                    return False

                logger.warning(
                    "Unexpected response checking bucket '%s' (HTTP %s).",
                    self._bucket,
                    resp.status_code,
                )
                return False
        except Exception as exc:
            logger.warning("Unable to verify/provision Supabase bucket '%s': %s", self._bucket, type(exc).__name__)
            return False

    def upload_object(
        self,
        object_key: str,
        content: bytes,
        mime_type: str,
        *,
        upsert: bool = False,
    ) -> None:
        """Uploads raw bytes to a validated key in the private bucket.

        Args:
            object_key: Validated object key (under ``inbox/`` or ``regression_suite/``).
            content: Raw bytes to store.
            mime_type: Content-Type header for the object.
            upsert: Whether to overwrite if an object already exists at ``object_key``.

        Raises:
            ValueError: If ``object_key`` fails allowlist validation.
            RuntimeError: If Supabase Storage returns an HTTP error.
        """
        key = validate_object_key(object_key)
        url = f"{self._base_url}/storage/v1/object/{self._bucket}/{key}"
        headers = self._auth_headers({
            "Content-Type": mime_type or "application/octet-stream",
            "x-upsert": "true" if upsert else "false",
        })
        with self._http_client() as client:
            resp = client.post(url, headers=headers, content=content)
        if resp.status_code >= 400:
            raise RuntimeError(f"Supabase Storage upload failed for {key} (HTTP {resp.status_code})")

    def download_object(self, object_key: str) -> Optional[bytes]:
        """Downloads raw bytes from a validated key in the private bucket.

        Args:
            object_key: Validated object key.

        Returns:
            Object bytes if found, or ``None`` if the object does not exist.

        Raises:
            ValueError: If ``object_key`` fails allowlist validation.
            RuntimeError: If Supabase Storage returns an unexpected server/auth error.
        """
        key = validate_object_key(object_key)
        url = f"{self._base_url}/storage/v1/object/{self._bucket}/{key}"
        with self._http_client() as client:
            resp = client.get(url, headers=self._auth_headers())
        if resp.status_code == 200:
            return resp.content
        if self._is_not_found(resp):
            return None
        raise RuntimeError(f"Supabase Storage download failed for {key} (HTTP {resp.status_code})")

    def delete_object(self, object_key: str) -> bool:
        """Deletes a validated object key from the private bucket.

        Args:
            object_key: Validated object key.

        Returns:
            ``True`` if deleted, ``False`` if the object was already absent.

        Raises:
            ValueError: If ``object_key`` fails allowlist validation.
            RuntimeError: If Supabase Storage returns an unexpected error.
        """
        key = validate_object_key(object_key)
        url = f"{self._base_url}/storage/v1/object/{self._bucket}/{key}"
        with self._http_client() as client:
            resp = client.delete(url, headers=self._auth_headers())
        if resp.status_code in (200, 204):
            return True
        if self._is_not_found(resp):
            return False
        raise RuntimeError(f"Supabase Storage delete failed for {key} (HTTP {resp.status_code})")

    def list_objects(self, prefix: str) -> List[str]:
        """Lists all object keys directly under an allowlisted prefix.

        Args:
            prefix: Top-level folder prefix (``inbox`` or ``regression_suite``).

        Returns:
            List of validated ``<prefix>/<filename>`` keys, filtering out
            Supabase folder placeholders and hidden entries.

        Raises:
            ValueError: If ``prefix`` is not allowlisted.
            RuntimeError: If the Supabase list endpoint returns an HTTP error.
        """
        cleaned_prefix = (prefix or "").strip().strip("/")
        if cleaned_prefix not in _ALLOWED_LIST_PREFIXES:
            raise ValueError(f"Unsupported storage list prefix: {prefix!r}")
        url = f"{self._base_url}/storage/v1/object/list/{self._bucket}"
        payload = {
            "prefix": cleaned_prefix,
            "limit": 1000,
            "offset": 0,
            "sortBy": {"column": "name", "order": "asc"},
        }
        with self._http_client() as client:
            resp = client.post(
                url,
                headers=self._auth_headers({"Content-Type": "application/json"}),
                json=payload,
            )
        if resp.status_code >= 400:
            raise RuntimeError(f"Supabase Storage list failed for {cleaned_prefix} (HTTP {resp.status_code})")
        items = resp.json()
        if not isinstance(items, list):
            return []

        keys: List[str] = []
        for item in items:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            name = str(item.get("name") or "").strip()
            if not name or name.startswith("."):
                continue
            candidate = name if name.startswith(f"{cleaned_prefix}/") else f"{cleaned_prefix}/{name}"
            try:
                keys.append(validate_object_key(candidate))
            except ValueError:
                logger.warning("Skipping unexpected storage key in '%s': %s", cleaned_prefix, name)
        return keys
