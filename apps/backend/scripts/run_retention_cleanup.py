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
    parser.add_argument("--batch-size", type=int, default=100, help="Maximum number of candidate rows to process. Intentionally conservative to prevent excessive N+1 queries.")
    args = parser.parse_args()

    await db.connect()
    
    try:
        logger.info(f"Starting cleanup job (dry_run={args.dry_run}, batch_size={args.batch_size})")
        result = await retention_service.cleanup_unreferenced_files(dry_run=args.dry_run, batch_limit=args.batch_size)
        logger.info(f"Cleanup finished: {result}")
        
        if result["failed_storage_deletes"] > 0 or result["failed_database_deletes"] > 0:
            logger.error(f"Job finished with failures: {result['failed_storage_deletes']} storage, {result['failed_database_deletes']} database.")
            sys.exit(1)
            
    finally:
        await db.disconnect()

if __name__ == "__main__":
    asyncio.run(main())
