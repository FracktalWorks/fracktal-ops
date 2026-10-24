"""A stored slice comes back exactly as slicer-service returned it (real
slice_cache table, local Postgres only; see local_db_guard)."""

import unittest
import uuid
from datetime import datetime, timezone

from app.api.core.db import db
from app.services import slice_cache
from local_db_guard import require_local_database

RESULT = {
    "geometry": {"volumeMm3": 1234.5, "surfaceAreaMm2": 678.9, "boundingBox": [23.7, 17.3, 11.1],
                 "triangleCount": 12, "isManifold": True},
    "slicer": {"printTimeSeconds": 1348.0, "filamentGrams": 2.76, "filamentMeters": 0.92,
               "filamentVolumeMm3": 2225.0, "massGrams": 2.76, "layers": 73, "supportVolumeMm3": 0.0,
               "infillVolumeMm3": 400.0, "shellVolumeMm3": 1825.0, "wallTimeS": 700.0,
               "infillTimeS": 300.0, "supportTimeS": 0.0, "skirtTimeS": 12.0},
}


def setUpModule():
    require_local_database()


class SliceCacheRoundTrip(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        if db.is_connected():
            try:
                await db.disconnect()
            except Exception:
                pass
        await db.connect()
        self.params = {"printerId": "volterra_300_alf", "materialKey": "ultem", "infillPercent": "20",
                       "layerHeight": "0.2", "supportEnabled": "true", "tag": uuid.uuid4().hex}
        self.content_hash = slice_cache.file_hash(uuid.uuid4().bytes)
        self.key = slice_cache.key_for(self.content_hash, self.params)

    async def asyncTearDown(self):
        await db.slicecache.delete_many(where={"cacheKey": self.key})
        await db.disconnect()

    async def test_store_then_lookup_returns_the_slice(self):
        self.assertIsNone(await slice_cache.lookup(self.key))
        await slice_cache.store(self.key, self.content_hash, self.params, RESULT)
        self.assertEqual(await slice_cache.lookup(self.key), RESULT)
        # A second identical store (two requests racing) is harmless.
        await slice_cache.store(self.key, self.content_hash, self.params, RESULT)
        row = await db.slicecache.find_unique(where={"cacheKey": self.key})
        self.assertEqual(row.hitCount, 1)

    async def _age(self, cache_key, days):
        await db.execute_raw(
            f"UPDATE slice_cache SET \"lastAccessedAt\" = now() - interval '{int(days)} days' WHERE \"cacheKey\" = $1",
            cache_key,
        )

    async def test_a_hit_keeps_the_row_from_being_pruned(self):
        await slice_cache.store(self.key, self.content_hash, self.params, RESULT)
        await self._age(self.key, slice_cache.SLICE_CACHE_KEEP_DAYS + 5)
        await slice_cache.lookup(self.key)
        row = await db.slicecache.find_unique(where={"cacheKey": self.key})
        self.assertLess((datetime.now(timezone.utc) - row.lastAccessedAt).total_seconds(), 60)

    async def test_prune_deletes_only_rows_unused_for_the_keep_period(self):
        stale_params = dict(self.params, tag=uuid.uuid4().hex)
        stale_key = slice_cache.key_for(self.content_hash, stale_params)
        try:
            await slice_cache.store(self.key, self.content_hash, self.params, RESULT)
            await slice_cache.store(stale_key, self.content_hash, stale_params, RESULT)
            await self._age(stale_key, slice_cache.SLICE_CACHE_KEEP_DAYS + 1)
            slice_cache._last_prune = None
            await slice_cache.prune_if_due()
            self.assertIsNone(await db.slicecache.find_unique(where={"cacheKey": stale_key}))
            self.assertIsNotNone(await db.slicecache.find_unique(where={"cacheKey": self.key}))
        finally:
            slice_cache._last_prune = None
            await db.slicecache.delete_many(where={"cacheKey": stale_key})

    async def test_any_setting_changes_the_key(self):
        for name in self.params:
            changed = dict(self.params, **{name: "something else"})
            self.assertNotEqual(slice_cache.key_for(self.content_hash, changed), self.key, name)


if __name__ == "__main__":
    unittest.main()
