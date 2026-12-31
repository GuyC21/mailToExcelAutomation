"""Tests for content-addressed MockProvider catalog and cloud temp-file naming.

Verifies that:
1. ``SupabaseDocumentStorage.local_path_for_extraction`` preserves the sanitized
   original filename (including Hebrew ``תקול`` / ``error`` markers) while
   blocking directory traversal and deleting the temporary directory on exit.
2. ``MockProvider`` resolves all five canonical sample PDFs by SHA-256 content
   digest even when saved under an opaque filename, producing the exact expected
   deterministic validation statuses and error codes.
"""
import json
import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from schemas.extraction import DocumentExtraction
from services.extraction.providers import mock_provider as mock_provider_mod
from services.extraction.providers.mock_provider import MockProvider
from services.regression.seeder import bundled_seed_dir
from services.storage.supabase_storage import SupabaseDocumentStorage
from services.validation.business_rules import (
    ERROR,
    STATUS_NEEDS_REVIEW,
    STATUS_VALID,
    derive_status,
    validate_document,
)


def test_supabase_extraction_context_preserves_hebrew_filename_and_cleans_up(monkeypatch):
    """Cloud temp-file materialization keeps original basename so MockProvider detects 'תקול'."""
    monkeypatch.setattr(mock_provider_mod.time, "sleep", lambda _s: None)
    storage = SupabaseDocumentStorage(client=MagicMock())
    synthetic_pdf = b"%PDF-1.4\n% synthetic unknown invoice\n"

    temp_dir_seen = None
    with storage.local_path_for_extraction(
        "supabase://billingstream-storage/inbox/2026-12-31/abc123def456.pdf",
        synthetic_pdf,
        "../../טופס התחשבנות תקול לבדיקה.pdf",
    ) as local_path:
        temp_dir_seen = os.path.dirname(local_path)
        assert os.path.basename(local_path) == "טופס התחשבנות תקול לבדיקה.pdf"
        assert os.path.isfile(local_path)

        response = MockProvider().extract("prompt", local_path, "application/pdf")
        doc = DocumentExtraction.model_validate(json.loads(response.raw_text))
        findings = validate_document(doc)
        assert derive_status(findings) == STATUS_NEEDS_REVIEW
        assert {f.code for f in findings if f.severity == ERROR} == {
            "LINE_MATH_MISMATCH",
            "SUBTOTAL_MISMATCH",
        }

    assert temp_dir_seen is not None
    assert not os.path.exists(temp_dir_seen)


@pytest.mark.parametrize(
    ("stem", "expected_status", "expected_error_codes", "expected_doc_number"),
    [
        ("MadiFarm1", STATUS_VALID, set(), "MP-2026-0894"),
        ("shl_valid", STATUS_VALID, set(), "SLH-88421"),
        ("CleanTech", STATUS_NEEDS_REVIEW, {"SUBTOTAL_MISMATCH", "TOTAL_MISMATCH"}, "CT-2026-409"),
        ("AB_Mizug", STATUS_NEEDS_REVIEW, {"MISSING_FIELD", "LINE_MISSING_AMOUNT"}, None),
        ("Shefa_Catering", STATUS_NEEDS_REVIEW, {"LINE_MATH_MISMATCH", "VAT_MISMATCH"}, "SH-2026-9912"),
    ],
)
def test_mock_provider_matches_all_five_samples_by_sha256_regardless_of_filename(
    monkeypatch,
    tmp_path: Path,
    stem: str,
    expected_status: str,
    expected_error_codes: set[str],
    expected_doc_number: str | None,
):
    """All 5 canonical PDFs resolve to their real supplier data and defects by SHA-256."""
    monkeypatch.setattr(mock_provider_mod.time, "sleep", lambda _s: None)
    source_pdf = bundled_seed_dir() / f"{stem}.pdf"
    assert source_pdf.is_file(), f"Missing bundled seed PDF: {source_pdf}"

    opaque_copy = tmp_path / "opaque_document.pdf"
    opaque_copy.write_bytes(source_pdf.read_bytes())

    response = MockProvider().extract("prompt", str(opaque_copy), "application/pdf")
    assert response.model == "mock"
    doc = DocumentExtraction.model_validate(json.loads(response.raw_text))
    assert doc.document_number == expected_doc_number

    findings = validate_document(doc, default_vat_rate=18.0, tolerance=1.0)
    assert derive_status(findings) == expected_status
    actual_errors = {f.code for f in findings if f.severity == ERROR}
    assert actual_errors == expected_error_codes
