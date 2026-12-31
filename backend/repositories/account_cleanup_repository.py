"""Data access repository for complete user data erasure and attribution scrubbing.

Executes an atomic SQL transaction that deletes every record owned by a target
user (profile, Sandbox document ingestions, attachment idempotency claims, and
simulated inbound emails) while scrubbing personal attribution references on
shared company records (operational invoice reviewer attribution and user
approval attribution) across both PostgreSQL and SQLite engines.
"""
from dataclasses import dataclass
from typing import List, Set

from sqlalchemy import delete, or_, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from models.inbound_email import InboundEmail
from models.ingestion import DocumentIngestion
from models.processed_attachment import ProcessedAttachment
from models.user import UserProfile


@dataclass(frozen=True)
class DeletedUserArtifacts:
    """Summary of database records erased and external locators requiring cleanup.

    Attributes:
        deleted_ingestion_ids: Primary keys of owned ``DocumentIngestion`` rows removed.
        stored_paths: Physical or ``supabase://`` storage locators to delete from storage.
        scrubbed_shared_documents: Count of shared documents whose ``updated_by_id`` was cleared.
        deleted_emails: Count of simulated ``InboundEmail`` rows removed.
    """

    deleted_ingestion_ids: List[int]
    stored_paths: List[str]
    scrubbed_shared_documents: int
    deleted_emails: int


async def purge_user_database_records(
    db: AsyncSession,
    user_id: str,
) -> DeletedUserArtifacts:
    """Atomically deletes all user-owned database rows and scrubs shared PII references.

    Explicitly executes ``UPDATE ... SET ... = NULL`` statements before deleting
    the ``UserProfile`` row so SQLite (where ``ON DELETE SET NULL`` may be
    inactive) and PostgreSQL behave identically, and marks scrubbed shared
    documents ``excel_synced = False`` so the master Excel workbook immediately
    drops the deleted user's name and email from the ``"עורך אחרון"`` column.

    Args:
        db: Active asynchronous database session.
        user_id: Unique UUID string of the user being deleted.

    Returns:
        ``DeletedUserArtifacts`` detailing deleted IDs, storage paths, and counts.
    """
    owned_result = await db.execute(
        select(
            DocumentIngestion.id,
            DocumentIngestion.stored_path,
            DocumentIngestion.email_id,
        ).where(DocumentIngestion.created_by_id == user_id)
    )
    owned_rows = owned_result.all()
    owned_doc_ids: List[int] = [int(row.id) for row in owned_rows]
    stored_paths: List[str] = [str(row.stored_path) for row in owned_rows if row.stored_path]
    linked_email_ids: Set[int] = {
        int(row.email_id) for row in owned_rows if row.email_id is not None
    }

    # 1. Scrub reviewer attribution on shared operational documents not created by this user
    scrub_docs_res = await db.execute(
        update(DocumentIngestion)
        .where(
            DocumentIngestion.updated_by_id == user_id,
            or_(
                DocumentIngestion.created_by_id.is_(None),
                DocumentIngestion.created_by_id != user_id,
            ),
        )
        .values(updated_by_id=None, excel_synced=False)
        .execution_options(synchronize_session=False)
    )
    scrubbed_shared_count = int(scrub_docs_res.rowcount or 0)

    # 2. Delete attachment idempotency claims and owned document ingestions
    if owned_doc_ids:
        await db.execute(
            delete(ProcessedAttachment)
            .where(ProcessedAttachment.ingestion_id.in_(owned_doc_ids))
            .execution_options(synchronize_session=False)
        )
        await db.execute(
            delete(DocumentIngestion)
            .where(DocumentIngestion.id.in_(owned_doc_ids))
            .execution_options(synchronize_session=False)
        )

    # 3. Delete all simulated InboundEmail rows created by this user or orphaned by step 2
    deleted_emails = 0
    owned_email_res = await db.execute(
        delete(InboundEmail)
        .where(InboundEmail.created_by_id == user_id)
        .execution_options(synchronize_session=False)
    )
    deleted_emails += int(owned_email_res.rowcount or 0)

    if linked_email_ids:
        remaining_res = await db.execute(
            select(DocumentIngestion.email_id)
            .where(DocumentIngestion.email_id.in_(linked_email_ids))
            .distinct()
        )
        still_referenced = {
            int(eid) for (eid,) in remaining_res.all() if eid is not None
        }
        orphan_email_ids = linked_email_ids - still_referenced
        if orphan_email_ids:
            orphan_res = await db.execute(
                delete(InboundEmail)
                .where(InboundEmail.id.in_(orphan_email_ids))
                .execution_options(synchronize_session=False)
            )
            deleted_emails += int(orphan_res.rowcount or 0)

    # 4. Scrub approver attribution on other users approved by this user (if Admin)
    await db.execute(
        update(UserProfile)
        .where(UserProfile.approved_by_id == user_id)
        .values(approved_by_id=None)
        .execution_options(synchronize_session=False)
    )

    # 5. Delete the user's own profile record
    await db.execute(
        delete(UserProfile)
        .where(UserProfile.id == user_id)
        .execution_options(synchronize_session=False)
    )

    await db.commit()
    db.expunge_all()

    return DeletedUserArtifacts(
        deleted_ingestion_ids=owned_doc_ids,
        stored_paths=stored_paths,
        scrubbed_shared_documents=scrubbed_shared_count,
        deleted_emails=deleted_emails,
    )
