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
Note: This script handles database and local storage cleanup for expired files.
For GCS production deployments, GCS Object Lifecycle manages the actual file deletions,
and this script only cleans up the corresponding DB rows.
This script remains intentionally dormant in the primary Cloud Run deployment; 
it must be invoked manually or scheduled via an external trigger (e.g. Cloud Scheduler) 
hitting a custom endpoint or executing this script in a task container.
        """
    )
    parser.add_argument("--dry-run", action="store_true", help="Do not delete anything, just log what would be deleted.")
    parser.add_argument("--batch-size", type=int, default=500, help="Maximum number of candidate rows to process.")
    args = parser.parse_args()

    await db.connect()
    
    try:
        logger.info(f"Starting cleanup job (dry_run={args.dry_run}, batch_size={args.batch_size})")
        result = await retention_service.cleanup_unreferenced_files(dry_run=args.dry_run, batch_limit=args.batch_size)
        logger.info(f"Cleanup finished: {result}")
        
        if result["failed"] > 0:
            logger.error(f"Job finished with {result['failed']} failures.")
            sys.exit(1)
            
    finally:
        await db.disconnect()

if __name__ == "__main__":
    asyncio.run(main())
