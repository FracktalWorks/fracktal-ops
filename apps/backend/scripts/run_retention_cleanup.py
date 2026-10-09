#!/usr/bin/env python3
import asyncio
import argparse
import sys
import os
import logging

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from app.api.core.db import db
from app.services.retention_service import retention_service

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("cleanup_job")

async def main():
    parser = argparse.ArgumentParser(
        description="Run storage retention cleanup.",
        epilog="""
Note: This script directly calls storage_service.delete to delete the storage object
before deleting its corresponding database metadata. Missing storage objects are
treated idempotently as successfully deleted, and storage failures leave database
metadata intact for retry.

While quote objects may also be covered by the GCS lifecycle rule as a safety net,
order/ objects are not handled by the GCS lifecycle rule and are exclusively
deleted by this cleanup job.

This script is intended to run as a Cloud Run Job triggered externally, such as
through Cloud Scheduler.
        """
    )
    parser.add_argument("--dry-run", action="store_true", help="Do not delete anything, just log what would be deleted.")
    parser.add_argument("--batch-size", type=int, default=1000, help="Maximum number of candidate rows to process.")
    args = parser.parse_args()

    # Load production config if running securely
    if not os.environ.get("DATABASE_URL") and not args.dry_run:
        logger.error("DATABASE_URL is missing. Refusing destructive execution without configuration.")
        sys.exit(1)

    await db.connect()
    
    try:
        logger.info(f"Starting cleanup job (dry_run={args.dry_run}, batch_size={args.batch_size})")
        stats = await retention_service.cleanup_unreferenced_files(dry_run=args.dry_run, batch_limit=args.batch_size)
        
        mode = "dry-run" if args.dry_run else "execution"
        print(f"\nRetention cleanup {mode}")
        print(f"quote candidates inspected: {stats.get('quote_inspected', 0)}")
        print(f"quote files eligible for deletion: {stats.get('quote_eligible', 0)}")
        print(f"ordered files inspected: {stats.get('ordered_inspected', 0)}")
        print(f"ordered files eligible for deletion: {stats.get('ordered_eligible', 0)}")
        print(f"saved-project files inspected: {stats.get('saved_project_inspected', 0)}")
        print(f"saved-project files eligible for deletion: {stats.get('saved_project_eligible', 0)}")
        action_word = "would be deleted" if args.dry_run else "deleted"
        print(f"storage objects that {action_word}: {stats.get('storage_deleted', 0)}")
        print(f"database rows that {action_word}: {stats.get('db_deleted', 0)}")
        print(f"errors: {stats.get('errors', 0)}")

        if not args.dry_run:
            logger.info("Cleanup finished destructively.")
        
        if stats.get('errors', 0) > 0:
            logger.error(f"Job finished with {stats.get('errors')} failures.")
            sys.exit(1)
            
    finally:
        await db.disconnect()

if __name__ == "__main__":
    asyncio.run(main())
