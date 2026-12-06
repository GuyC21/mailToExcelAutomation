"""Idempotent CLI provisioner for the pre-approved Demo Visitor account.

Usage:
    cd backend && python -m scripts.provision_demo_user
"""
import asyncio
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database import Base, async_session, engine  # noqa: E402
from services.auth.demo_service import ensure_demo_user_provisioned  # noqa: E402


async def main() -> None:
    """Initializes schema if absent and provisions the Demo Visitor account."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with async_session() as db:
        provisioned = await ensure_demo_user_provisioned(db)

    if provisioned:
        print("Demo Visitor account verified/provisioned successfully.")
    else:
        print("Demo Visitor provisioning skipped (DEMO_LOGIN_ENABLED is false or configuration is incomplete).")


if __name__ == "__main__":
    asyncio.run(main())
