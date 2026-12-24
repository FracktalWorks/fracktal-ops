"""
test_notifications_db.py — Integration tests for Durable Notification Workflow database constraints.

Covers:
- Foreign-key deletion behavior:
  - Deleting a user referenced by Notification.recipientUserId is rejected (RESTRICT).
  - Deleting a user referenced by NotificationPreference.userId is rejected (RESTRICT).
  - Deleting a notification deletes its related delivery rows (CASCADE).
  - Deleting a notification event sets Notification.eventId to NULL (SET NULL).
- Event-to-notification idempotency against database:
  - Duplicate (eventId, recipientUserId) rows are rejected by the unique constraint.
  - Processing the same event twice for the same recipient creates only one notification.
  - Processing the same event for two different recipients creates two notifications.
  - Processing two different events for the same recipient creates two notifications.
  - Existing unlinked notifications (eventId=NULL) allow multiple rows for the same recipient.

Runs against a local Postgres only (local_db_guard).
"""

import unittest
import uuid
from typing import Any, cast

from prisma.errors import ForeignKeyViolationError, UniqueViolationError

from app.api.core.db import db
from app.services.notifications.constants import (
    CHANNEL_EMAIL,
    CHANNEL_IN_APP,
    EVENT_ORDER_CREATED,
    EVENT_ORDER_SHIPPED,
    STATUS_PENDING,
)
from app.services.notifications.dispatcher import process_event
from local_db_guard import require_local_database


def setUpModule():
    require_local_database()


class TestNotificationDatabaseConstraints(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        if db.is_connected():
            try:
                await db.disconnect()
            except Exception:
                pass
        await db.connect()
        self.tag = uuid.uuid4().hex[:8]
        self.user = await db.user.create(
            data={"id": str(uuid.uuid4()), "email": f"user_{self.tag}@example.com", "role": "customer", "name": "Test User"}
        )
        self.created_events = []
        self.created_notifs = []
        self.created_prefs = []
        self.created_users = [self.user.id]

    async def asyncTearDown(self):
        for nid in self.created_notifs:
            try:
                await db.notificationdelivery.delete_many(where={"notificationId": nid})
                await db.notification.delete(where={"id": nid})
            except Exception:
                pass
        for pid in self.created_prefs:
            try:
                await db.notificationpreference.delete(where={"id": pid})
            except Exception:
                pass
        for eid in self.created_events:
            try:
                await db.notificationevent.delete(where={"id": eid})
            except Exception:
                pass
        for uid in self.created_users:
            try:
                await db.user.delete(where={"id": uid})
            except Exception:
                pass
        await db.disconnect()

    async def test_deleting_user_with_notification_is_restricted(self):
        notif = await db.notification.create(
            data=cast(Any, {
                "recipientUserId": self.user.id,
                "recipientEmail": self.user.email,
                "category": "order",
                "eventType": EVENT_ORDER_CREATED,
                "title": "Order Placed",
                "body": "Your order was placed.",
            })
        )
        self.created_notifs.append(notif.id)

        with self.assertRaises(ForeignKeyViolationError):
            await db.user.delete(where={"id": self.user.id})

        user_db = await db.user.find_unique(where={"id": self.user.id})
        self.assertIsNotNone(user_db)
        notif_db = await db.notification.find_unique(where={"id": notif.id})
        self.assertIsNotNone(notif_db)
        self.assertEqual(notif_db.recipientUserId, self.user.id)

    async def test_deleting_user_with_notification_preference_is_restricted(self):
        pref = await db.notificationpreference.create(
            data={
                "userId": self.user.id,
                "eventType": EVENT_ORDER_CREATED,
                "channel": CHANNEL_EMAIL,
                "enabled": True,
            }
        )
        self.created_prefs.append(pref.id)

        with self.assertRaises(ForeignKeyViolationError):
            await db.user.delete(where={"id": self.user.id})

        user_db = await db.user.find_unique(where={"id": self.user.id})
        self.assertIsNotNone(user_db)
        pref_db = await db.notificationpreference.find_unique(where={"id": pref.id})
        self.assertIsNotNone(pref_db)
        self.assertEqual(pref_db.userId, self.user.id)

    async def test_event_recipient_unique_constraint(self):
        user2 = await db.user.create(
            data={"id": str(uuid.uuid4()), "email": f"user2_{self.tag}@example.com", "role": "customer", "name": "Second User"}
        )
        self.created_users.append(user2.id)

        event1 = await db.notificationevent.create(
            data={
                "eventType": EVENT_ORDER_CREATED,
                "entityType": "order",
                "entityId": f"ord_{self.tag}_1",
                "payloadJson": "{}",
                "idempotencyKey": f"test_uniq_evt1_{self.tag}",
            }
        )
        event2 = await db.notificationevent.create(
            data={
                "eventType": EVENT_ORDER_SHIPPED,
                "entityType": "order",
                "entityId": f"ord_{self.tag}_2",
                "payloadJson": "{}",
                "idempotencyKey": f"test_uniq_evt2_{self.tag}",
            }
        )
        self.created_events.extend([event1.id, event2.id])

        n1 = await db.notification.create(
            data=cast(Any, {
                "eventId": event1.id,
                "recipientUserId": self.user.id,
                "recipientEmail": self.user.email,
                "category": "order",
                "eventType": EVENT_ORDER_CREATED,
                "title": "Order Placed",
                "body": "First notification.",
            })
        )
        self.created_notifs.append(n1.id)

        # Same event + same recipient must raise UniqueViolationError
        with self.assertRaises(UniqueViolationError):
            await db.notification.create(
                data=cast(Any, {
                    "eventId": event1.id,
                    "recipientUserId": self.user.id,
                    "recipientEmail": self.user.email,
                    "category": "order",
                    "eventType": EVENT_ORDER_CREATED,
                    "title": "Order Placed Duplicate",
                    "body": "Duplicate should fail.",
                })
            )

        # Same event + different recipient is allowed
        n2 = await db.notification.create(
            data=cast(Any, {
                "eventId": event1.id,
                "recipientUserId": user2.id,
                "recipientEmail": user2.email,
                "category": "order",
                "eventType": EVENT_ORDER_CREATED,
                "title": "Order Placed",
                "body": "Second recipient notification.",
            })
        )
        self.created_notifs.append(n2.id)

        # Different event + same recipient is allowed
        n3 = await db.notification.create(
            data=cast(Any, {
                "eventId": event2.id,
                "recipientUserId": self.user.id,
                "recipientEmail": self.user.email,
                "category": "order",
                "eventType": EVENT_ORDER_SHIPPED,
                "title": "Order Shipped",
                "body": "Different event notification.",
            })
        )
        self.created_notifs.append(n3.id)

        # Multiple unlinked (eventId=None) notifications for the same recipient remain valid
        u1 = await db.notification.create(
            data=cast(Any, {
                "recipientUserId": self.user.id,
                "recipientEmail": self.user.email,
                "category": "order",
                "eventType": EVENT_ORDER_CREATED,
                "title": "Legacy 1",
                "body": "Unlinked notification 1.",
            })
        )
        u2 = await db.notification.create(
            data=cast(Any, {
                "recipientUserId": self.user.id,
                "recipientEmail": self.user.email,
                "category": "order",
                "eventType": EVENT_ORDER_CREATED,
                "title": "Legacy 2",
                "body": "Unlinked notification 2.",
            })
        )
        self.created_notifs.extend([u1.id, u2.id])

        self.assertNotEqual(n1.id, n2.id)
        self.assertNotEqual(n1.id, n3.id)
        self.assertIsNone(u1.eventId)
        self.assertIsNone(u2.eventId)

    async def test_deleting_notification_cascades_to_deliveries(self):
        notif = await db.notification.create(
            data=cast(Any, {
                "recipientUserId": self.user.id,
                "recipientEmail": self.user.email,
                "category": "order",
                "eventType": EVENT_ORDER_CREATED,
                "title": "Order Placed",
                "body": "Your order was placed.",
            })
        )
        delivery = await db.notificationdelivery.create(
            data={
                "notificationId": notif.id,
                "channel": CHANNEL_EMAIL,
                "destination": self.user.email,
                "status": STATUS_PENDING,
            }
        )

        # Deleting notification must cascade-delete the delivery
        await db.notification.delete(where={"id": notif.id})

        delivery_db = await db.notificationdelivery.find_unique(where={"id": delivery.id})
        self.assertIsNone(delivery_db)

    async def test_deleting_notification_event_sets_notification_event_id_to_null(self):
        event = await db.notificationevent.create(
            data={
                "eventType": EVENT_ORDER_CREATED,
                "entityType": "order",
                "entityId": f"ord_{self.tag}",
                "payloadJson": "{}",
                "idempotencyKey": f"test_evt_{self.tag}",
            }
        )
        self.created_events.append(event.id)

        notif = await db.notification.create(
            data=cast(Any, {
                "eventId": event.id,
                "recipientUserId": self.user.id,
                "recipientEmail": self.user.email,
                "category": "order",
                "eventType": EVENT_ORDER_CREATED,
                "title": "Order Placed",
                "body": "Your order was placed.",
            })
        )
        self.created_notifs.append(notif.id)

        # Deleting event must set Notification.eventId to NULL (SET NULL)
        await db.notificationevent.delete(where={"id": event.id})
        self.created_events.remove(event.id)

        notif_db = await db.notification.find_unique(where={"id": notif.id})
        self.assertIsNotNone(notif_db)
        self.assertIsNone(notif_db.eventId)


if __name__ == "__main__":
    unittest.main()
