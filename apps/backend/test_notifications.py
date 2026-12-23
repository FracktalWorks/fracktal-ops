"""
test_notifications.py — Unit and integration tests for Durable Notification Workflow (Issue #307).
Tests cover:
- Event publishing, validation, idempotency, and payload sanitization
- Recipient resolution (Order snapshot precedence, Customer fallback, Staff separation)
- Template rendering (Customer-facing vs Internal, action URLs, sensitive data exclusion)
- Channel delivery adapters (Email True/False/Exception handling, In-App, Slack)
- Retry logic and error classification (transient vs permanent, backoff delays, dead letter)
- Dispatcher orchestration (claiming, delivery creation, independent channel execution)
- API security and role isolation (GET, unread-count, PATCH read, POST read-all, worker endpoints)
"""

from datetime import datetime, timezone
import json
import smtplib
import socket
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from httpx import AsyncClient, ASGITransport

from app.api.routes.auth import create_access_token
from app.services.notifications.constants import (
    CHANNEL_EMAIL,
    CHANNEL_IN_APP,
    CHANNEL_SLACK,
    EVENT_ORDER_CANCELLED,
    EVENT_ORDER_CREATED,
    EVENT_ORDER_DELIVERED,
    EVENT_ORDER_REFUNDED,
    EVENT_ORDER_SHIPPED,
    EVENT_ORDER_STATUS_CHANGED,
    EVENT_ORDER_SUBMITTED_FOR_REVIEW,
    EVENT_PAYMENT_FAILED,
    EVENT_PAYMENT_SUCCEEDED,
    EVENT_PRODUCTION_HANDOFF_FAILED,
    EVENT_PRODUCTION_HANDOFF_SENT,
    EVENT_PROJECT_HELP_REQUESTED,
    EVENT_QUOTE_ACCEPTED,
    EVENT_QUOTE_REJECTED,
    EVENT_QUOTE_SENT,
    EVENT_DFM_FAILED,
    EVENT_DFM_MANUAL_REVIEW,
    EVENT_MANUAL_REVIEW_REQUIRED,
    EVENT_SLICER_FAILED,
    EVENT_SLICER_MANUAL_REVIEW,
    MAX_EVENT_ATTEMPTS,
    STATUS_DEAD_LETTER,
    STATUS_DELIVERED,
    STATUS_FAILED,
    STATUS_LOGGED_ONLY,
    STATUS_PENDING,
    STATUS_SENT,
    STATUS_SKIPPED,
)
from app.services.notifications.channels import (
    deliver_email,
    deliver_in_app,
    deliver_slack,
)
from app.services.notifications.dispatcher import (
    claim_events,
    execute_single_delivery,
    get_dead_letter_deliveries,
    process_event,
    process_pending_deliveries,
    process_pending_events,
)
from app.services.notifications.events import (
    publish_event,
    publish_order_event,
    publish_payment_event,
    publish_production_handoff_event,
    publish_project_help_event,
    publish_quote_event,
    publish_review_event,
    sanitize_payload,
)
from app.services.notifications.recipients import (
    ResolvedRecipient,
    resolve_order_customer_recipient,
    resolve_recipients,
)
from app.services.notifications.retry import (
    PermanentDeliveryError,
    TransientDeliveryError,
    calculate_next_attempt_at,
    get_next_retry_delay,
    is_retryable_error,
)
from app.services.notifications.templates import render_notification
from main import app


# ──────────────────────────────────────────────────────────────────────────────
# 1. Event Validation, Sanitization & Publishing Tests
# ──────────────────────────────────────────────────────────────────────────────

class TestNotificationEvents(unittest.IsolatedAsyncioTestCase):
    def test_sanitize_payload_removes_sensitive_keys(self):
        dirty = {
            "orderNumber": "FW-100",
            "password": "super-secret-password",
            "passwordHash": "hashed-pass",
            "webhook_secret": "whsec_12345",
            "token": "bearer-token",
            "nested": {
                "safeField": "hello",
                "private_key": "mock-private-key-test-value",
                "staff_notes": "internal cost margin 40%",
            },
            "array": [
                {"cvv": "123", "amount": 500},
            ],
        }
        cleaned = sanitize_payload(dirty)

        self.assertEqual(cleaned["orderNumber"], "FW-100")
        self.assertNotIn("password", cleaned)
        self.assertNotIn("passwordHash", cleaned)
        self.assertNotIn("webhook_secret", cleaned)
        self.assertNotIn("token", cleaned)
        self.assertEqual(cleaned["nested"]["safeField"], "hello")
        self.assertNotIn("private_key", cleaned["nested"])
        self.assertNotIn("staff_notes", cleaned["nested"])
        self.assertNotIn("cvv", cleaned["array"][0])
        self.assertEqual(cleaned["array"][0]["amount"], 500)

    async def test_publish_event_unsupported_type_raises(self):
        with self.assertRaises(ValueError) as ctx:
            await publish_event(
                event_type="invalid.event.type",
                entity_type="order",
                entity_id="ord-1",
                payload={"test": 1},
                idempotency_key="key-1",
            )
        self.assertIn("Unsupported event type", str(ctx.exception))

    async def test_publish_event_empty_idempotency_key_raises(self):
        with self.assertRaises(ValueError):
            await publish_event(
                event_type=EVENT_ORDER_CREATED,
                entity_type="order",
                entity_id="ord-1",
                payload={"test": 1},
                idempotency_key="",
            )

    async def test_publish_event_duplicate_key_returns_existing(self):
        mock_client = MagicMock()
        existing_event = MagicMock()
        existing_event.id = "ev-existing"
        existing_event.idempotencyKey = "order.created:ord-100"

        mock_client.notificationevent.find_unique = AsyncMock(return_value=existing_event)

        result = await publish_event(
            event_type=EVENT_ORDER_CREATED,
            entity_type="order",
            entity_id="ord-100",
            payload={"orderNumber": "FW-100"},
            idempotency_key="order.created:ord-100",
            transaction=mock_client,
        )

        self.assertEqual(result.id, "ev-existing")
        mock_client.notificationevent.create.assert_not_called()

    async def test_publish_event_creates_record_with_payload_version(self):
        mock_client = MagicMock()
        mock_client.notificationevent.find_unique = AsyncMock(return_value=None)
        created_event = MagicMock(id="ev-new")
        mock_client.notificationevent.create = AsyncMock(return_value=created_event)

        res = await publish_event(
            event_type=EVENT_ORDER_CREATED,
            entity_type="order",
            entity_id="ord-101",
            payload={"orderNumber": "FW-101"},
            idempotency_key="order.created:ord-101",
            transaction=mock_client,
        )

        self.assertEqual(res.id, "ev-new")
        create_args = mock_client.notificationevent.create.call_args[1]["data"]
        self.assertEqual(create_args["eventType"], EVENT_ORDER_CREATED)
        self.assertEqual(create_args["idempotencyKey"], "order.created:ord-101")

    async def test_order_event_helper_deterministic_keys(self):
        with patch("app.services.notifications.events.publish_event", new_callable=AsyncMock) as mock_pub:
            await publish_order_event(
                order_id="ord-1",
                event_type=EVENT_ORDER_CREATED,
                payload={"orderNumber": "FW-1"},
            )
            self.assertEqual(mock_pub.call_args[1]["idempotency_key"], "order.created:ord-1")

            await publish_order_event(
                order_id="ord-2",
                event_type=EVENT_ORDER_SUBMITTED_FOR_REVIEW,
                payload={"orderNumber": "FW-2"},
            )
            self.assertEqual(mock_pub.call_args[1]["idempotency_key"], "order.submitted_for_review:ord-2")

            await publish_order_event(
                order_id="ord-3",
                event_type=EVENT_ORDER_SHIPPED,
                payload={"orderNumber": "FW-3"},
                transition_id="trans-abc",
            )
            self.assertEqual(mock_pub.call_args[1]["idempotency_key"], "order.shipped:ord-3:trans-abc")

    async def test_publish_review_event_deterministic_keys(self):
        with patch("app.services.notifications.events.publish_event", new_callable=AsyncMock) as mock_pub:
            await publish_review_event(
                event_type=EVENT_DFM_FAILED,
                entity_type="part",
                entity_id="part-101",
                payload={"fileName": "bracket.stl", "error": "Geometry self-intersecting"},
                review_id="rev-1",
            )
            self.assertEqual(mock_pub.call_args[1]["idempotency_key"], "dfm.failed:part-101:rev-1")

            await publish_review_event(
                event_type=EVENT_SLICER_MANUAL_REVIEW,
                entity_type="quote",
                entity_id="quote-202",
                payload={"fileName": "gear.stl", "reason": "Timeout after 120s"},
            )
            self.assertEqual(mock_pub.call_args[1]["idempotency_key"], "slicer.manual_review:quote-202:1")


# ──────────────────────────────────────────────────────────────────────────────
# 2. Recipient Resolution Tests (Issue #448 & Snapshot Precedence)
# ──────────────────────────────────────────────────────────────────────────────

class TestRecipientResolution(unittest.IsolatedAsyncioTestCase):
    async def test_production_address_gets_one_email_per_handoff(self):
        # #466 review: send_order_to_production mails the production address
        # the full handoff itself; the generic "sent" alert must not add a
        # second email there. A failed handoff still alerts it.
        from app.services.notifications.constants import (
            EVENT_PRODUCTION_HANDOFF_SENT as SENT, EVENT_PRODUCTION_HANDOFF_FAILED as FAILED,
        )
        with patch("app.services.notifications.recipients.get_internal_staff_recipients", AsyncMock(return_value=[])), \
             patch("app.api.routes.app_settings.get_app_setting", AsyncMock(return_value="floor@fracktal.in")):
            sent = await resolve_recipients(SENT, "order", "o1", {})
            failed = await resolve_recipients(FAILED, "order", "o1", {})
        self.assertNotIn("floor@fracktal.in", [r.email for r in sent])
        self.assertIn("floor@fracktal.in", [r.email for r in failed])

    async def test_order_recipient_prefers_immutable_snapshot(self):
        mock_order = MagicMock()
        mock_order.id = "ord-snap"
        mock_order.contactEmail = "snapshot@company.com"
        mock_order.billingName = "Snapshot Enterprise"
        mock_order.customer = MagicMock(email="mutable_customer@gmail.com", name="Mutable Name")
        mock_order.user = MagicMock(email="old_user@fracktal.in", name="Old User")
        mock_order.userId = "usr-123"

        with patch("app.services.notifications.recipients.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(return_value=mock_order)
            recipient = await resolve_order_customer_recipient("ord-snap")

            self.assertIsNotNone(recipient)
            # Order.contactEmail takes precedence over customer.email and user.email
            self.assertEqual(recipient.email, "snapshot@company.com")
            # Order.billingName takes precedence
            self.assertEqual(recipient.name, "Snapshot Enterprise")
            self.assertEqual(recipient.user_id, "usr-123")
            self.assertFalse(recipient.is_internal)

    async def test_legacy_order_falls_back_to_customer(self):
        mock_order = MagicMock()
        mock_order.id = "ord-legacy"
        mock_order.contactEmail = None
        mock_order.billingName = None
        mock_customer = MagicMock()
        mock_customer.email = "legacy_customer@example.com"
        mock_customer.name = "Legacy Customer"
        mock_order.customer = mock_customer
        mock_order.user = None
        mock_order.userId = None

        with patch("app.services.notifications.recipients.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(return_value=mock_order)
            recipient = await resolve_order_customer_recipient("ord-legacy")

            self.assertIsNotNone(recipient)
            self.assertEqual(recipient.email, "legacy_customer@example.com")
            self.assertEqual(recipient.name, "Legacy Customer")
            self.assertIsNone(recipient.user_id)

    async def test_order_without_any_email_returns_none(self):
        mock_order = MagicMock(contactEmail=None, customer=None, user=None, billingName=None, userId=None)
        with patch("app.services.notifications.recipients.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(return_value=mock_order)
            recipient = await resolve_order_customer_recipient("ord-empty")
            self.assertIsNone(recipient)

    async def test_resolve_recipients_separates_customer_and_staff(self):
        mock_order = MagicMock(
            id="ord-new",
            contactEmail="buyer@example.com",
            billingName="Buyer",
            customer=None,
            user=MagicMock(),
            userId="usr-buyer",
        )
        mock_staff = [
            MagicMock(id="staff-1", email="staff@fracktal.in", name="Staff Member", role="internal"),
            MagicMock(id="admin-1", email="admin@fracktal.in", name="Admin User", role="admin"),
        ]

        with patch("app.services.notifications.recipients.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(return_value=mock_order)
            mock_db.user.find_many = AsyncMock(return_value=mock_staff)

            recipients = await resolve_recipients(
                event_type=EVENT_ORDER_CREATED,
                entity_type="order",
                entity_id="ord-new",
                payload={"orderNumber": "FW-NEW"},
            )

            emails = [r.email for r in recipients]
            self.assertIn("buyer@example.com", emails)
            self.assertIn("staff@fracktal.in", emails)
            self.assertIn("admin@fracktal.in", emails)

            buyer = next(r for r in recipients if r.email == "buyer@example.com")
            self.assertFalse(buyer.is_internal)

            staff = next(r for r in recipients if r.email == "staff@fracktal.in")
            self.assertTrue(staff.is_internal)


# ──────────────────────────────────────────────────────────────────────────────
# 3. Template Rendering Tests
# ──────────────────────────────────────────────────────────────────────────────

class TestNotificationTemplates(unittest.TestCase):
    def test_order_created_customer_template(self):
        rec = ResolvedRecipient(email="customer@example.com", name="Alice", is_internal=False)
        payload = {
            "orderNumber": "FW-123",
            "orderId": "123",
            "subtotal": 100.0,
            "tax": 18.0,
            "shipping": 50.0,
            "total": 168.0,
            "deliveryMethod": "standard",
        }
        res = render_notification(EVENT_ORDER_CREATED, payload, rec)

        self.assertTrue(res["is_customer_facing"])
        self.assertEqual(res["category"], "order")
        self.assertIn("FW-123", res["title"])
        self.assertIn("FW-123", res["subject"])
        self.assertIn("Rs.168.00", res["body"])
        self.assertIn("/order/123", res["action_url"])

    def test_review_before_payment_template_no_invoice_receipt(self):
        rec = ResolvedRecipient(email="customer@example.com", name="Bob", is_internal=False)
        payload = {
            "orderNumber": "FW-REV-1",
            "orderId": "rev-1",
            "partCount": 2,
        }
        res = render_notification(EVENT_ORDER_SUBMITTED_FOR_REVIEW, payload, rec)

        self.assertTrue(res["is_customer_facing"])
        self.assertIn("review", res["title"].lower())
        self.assertIn("checked by hand", res["body"])
        self.assertNotIn("invoice", res["body"].lower())

    def test_get_help_customer_acknowledgement_with_sla(self):
        rec = ResolvedRecipient(email="lead@client.com", name="Charlie", is_internal=False)
        payload = {
            "projectId": "proj-help",
            "projectName": "Bracket Prototype",
        }
        res = render_notification(EVENT_PROJECT_HELP_REQUESTED, payload, rec)

        self.assertTrue(res["is_customer_facing"])
        self.assertIn("1 business day", res["body"])
        self.assertIn("Bracket Prototype", res["body"])
        self.assertIn("/project/proj-help", res["action_url"])

    def test_internal_template_for_staff(self):
        rec = ResolvedRecipient(email="admin@fracktal.in", name="Admin", is_internal=True)
        payload = {
            "orderNumber": "FW-STAFF-1",
            "orderId": "ord-staff",
            "total": 5000.0,
            "customerName": "Enterprise Corp",
        }
        res = render_notification(EVENT_ORDER_CREATED, payload, rec)

        self.assertFalse(res["is_customer_facing"])
        self.assertIn("[Internal]", res["subject"])
        self.assertIn("/internal/orders/ord-staff", res["action_url"])


# ──────────────────────────────────────────────────────────────────────────────
# 4. Channel Delivery Adapter & SMTP Tests
# ──────────────────────────────────────────────────────────────────────────────

class TestChannelAdapters(unittest.IsolatedAsyncioTestCase):
    async def test_email_delivery_smtp_true_returns_sent(self):
        with patch("app.services.notifications.channels.send_email_async", new_callable=AsyncMock) as mock_send, \
             patch("app.services.notifications.channels.support_identity", new_callable=AsyncMock) as mock_ident:
            mock_send.return_value = True
            mock_ident.return_value = ("support@fracktal.in", "Support", "support@fracktal.in")

            status_res, err = await deliver_email(
                to_email="test@example.com",
                subject="Test Subject",
                body="Test Body",
                event_type=EVENT_ORDER_CREATED,
                payload={},
                is_customer_facing=True,
            )

            self.assertEqual(status_res, STATUS_SENT)
            self.assertIsNone(err)

    async def test_email_delivery_smtp_false_returns_logged_only(self):
        with patch("app.services.notifications.channels.send_email_async", new_callable=AsyncMock) as mock_send, \
             patch("app.services.notifications.channels.support_identity", new_callable=AsyncMock) as mock_ident:
            mock_send.return_value = False
            mock_ident.return_value = (None, None, None)

            status_res, err = await deliver_email(
                to_email="test@example.com",
                subject="Test Subject",
                body="Test Body",
                event_type=EVENT_ORDER_CREATED,
                payload={},
                is_customer_facing=True,
            )

            # CRITICAL: send_email_async returning False MUST result in logged_only, NOT sent!
            self.assertEqual(status_res, STATUS_LOGGED_ONLY)
            self.assertIsNotNone(err)

    async def test_email_delivery_exception_propagates(self):
        with patch("app.services.notifications.channels.send_email_async", new_callable=AsyncMock) as mock_send, \
             patch("app.services.notifications.channels.support_identity", new_callable=AsyncMock) as mock_ident:
            mock_send.side_effect = smtplib.SMTPServerDisconnected("Connection lost")
            mock_ident.return_value = (None, None, None)

            with self.assertRaises(smtplib.SMTPServerDisconnected):
                await deliver_email(
                    to_email="test@example.com",
                    subject="Test Subject",
                    body="Test Body",
                    event_type=EVENT_ORDER_CREATED,
                    payload={},
                    is_customer_facing=True,
                )

    async def test_in_app_delivery(self):
        status_res, err = await deliver_in_app(notification_id="n-1", user_id="u-1")
        self.assertEqual(status_res, STATUS_DELIVERED)
        self.assertIsNone(err)

    async def test_slack_unconfigured_is_skipped(self):
        with patch.dict("os.environ", {"SLACK_WEBHOOK_URL": ""}):
            status_res, err = await deliver_slack(
                title="Alert",
                body="Message",
            )
            self.assertEqual(status_res, STATUS_SKIPPED)
            self.assertIn("not configured", err)


# ──────────────────────────────────────────────────────────────────────────────
# 5. Retry Logic and Error Classification Tests
# ──────────────────────────────────────────────────────────────────────────────

class TestRetryPolicy(unittest.TestCase):
    def test_transient_error_classification(self):
        self.assertTrue(is_retryable_error(smtplib.SMTPConnectError(421, b"Try again later")))
        self.assertTrue(is_retryable_error(smtplib.SMTPServerDisconnected("Disconnected")))
        self.assertTrue(is_retryable_error(smtplib.SMTPResponseException(421, b"Service not available")))
        self.assertTrue(is_retryable_error(TimeoutError("Read timeout")))
        self.assertTrue(is_retryable_error(socket.timeout("Socket timed out")))
        self.assertTrue(is_retryable_error(ConnectionError("Connection refused")))
        self.assertTrue(is_retryable_error(TransientDeliveryError("Gateway rate limit")))

    def test_permanent_error_classification(self):
        self.assertFalse(is_retryable_error(ValueError("Invalid email format")))
        self.assertFalse(is_retryable_error(KeyError("missing recipient")))
        self.assertFalse(is_retryable_error(PermanentDeliveryError("Recipient does not exist")))

    def test_retry_schedule_and_delays(self):
        self.assertEqual(get_next_retry_delay(1), 60)
        self.assertEqual(get_next_retry_delay(2), 300)
        self.assertEqual(get_next_retry_delay(3), 1800)
        self.assertIsNone(get_next_retry_delay(4))
        self.assertIsNone(get_next_retry_delay(5))

    def test_calculate_next_attempt_at(self):
        base_time = datetime(2026, 10, 27, 12, 0, 0, tzinfo=timezone.utc)
        next_dt = calculate_next_attempt_at(1, from_time=base_time)
        self.assertEqual(next_dt, datetime(2026, 10, 27, 12, 1, 0, tzinfo=timezone.utc))

        exhausted_dt = calculate_next_attempt_at(4, from_time=base_time)
        self.assertIsNone(exhausted_dt)


# ──────────────────────────────────────────────────────────────────────────────
# 6. Dispatcher & Dead-Letter Tests
# ──────────────────────────────────────────────────────────────────────────────

class TestDispatcher(unittest.IsolatedAsyncioTestCase):
    async def test_process_event_marks_dead_letter_on_exhaustion(self):
        mock_delivery = MagicMock(
            id="del-1",
            channel=CHANNEL_EMAIL,
            destination="user@example.com",
            attemptCount=3,  # Next attempt is 4 (exhausted)
            notificationId="notif-1",
        )
        rendered = {"title": "T", "body": "B", "subject": "S", "is_customer_facing": True}
        rec = ResolvedRecipient(email="user@example.com", is_internal=False)

        with patch("app.services.notifications.dispatcher.deliver_email", new_callable=AsyncMock) as mock_send, \
             patch("app.services.notifications.dispatcher.db") as mock_db:
            mock_db.notificationdelivery.update = AsyncMock()
            mock_send.side_effect = smtplib.SMTPServerDisconnected("Fail")

            status_result = await execute_single_delivery(
                mock_delivery, rendered, payload={}, event_type=EVENT_ORDER_CREATED, recipient=rec
            )

            self.assertEqual(status_result, STATUS_DEAD_LETTER)
            update_call = mock_db.notificationdelivery.update.call_args_list[-1][1]["data"]
            self.assertEqual(update_call["status"], STATUS_DEAD_LETTER)
            self.assertIsNone(update_call["nextAttemptAt"])
            self.assertNotIn("sentAt", update_call)

    async def test_execute_single_delivery_explicit_log_mode_does_not_set_sent_at(self):
        mock_delivery = MagicMock(
            id="del-log-1",
            channel=CHANNEL_EMAIL,
            destination="user@example.com",
            attemptCount=0,
            notificationId="notif-1",
            sentAt=None,
        )
        rendered = {"title": "T", "body": "B", "subject": "S", "is_customer_facing": True}
        rec = ResolvedRecipient(email="user@example.com", is_internal=False)

        with patch.dict("os.environ", {"EMAIL_PROVIDER": "log", "SMTP_HOST": "", "BREVO_API_KEY": ""}), \
             patch("app.services.notifications.channels.support_identity", new_callable=AsyncMock, return_value=(None, None, None)), \
             patch("app.services.notifications.dispatcher.db") as mock_db:
            mock_db.notificationdelivery.update = AsyncMock()

            status_result = await execute_single_delivery(
                mock_delivery, rendered, payload={}, event_type=EVENT_ORDER_CREATED, recipient=rec
            )

        self.assertEqual(status_result, STATUS_LOGGED_ONLY)
        update_data = mock_db.notificationdelivery.update.call_args_list[-1][1]["data"]
        self.assertEqual(update_data["status"], STATUS_LOGGED_ONLY)
        self.assertNotIn("sentAt", update_data)

    async def test_execute_single_delivery_misconfigured_providers_retry_then_dead_letter_without_sent_at(self):
        rendered = {"title": "T", "body": "B", "subject": "S", "is_customer_facing": True}
        rec = ResolvedRecipient(email="user@example.com", is_internal=False)

        for env in (
            {"EMAIL_PROVIDER": "smtp", "SMTP_HOST": "", "BREVO_API_KEY": ""},
            {"EMAIL_PROVIDER": "brevo", "SMTP_HOST": "", "BREVO_API_KEY": ""},
            {"EMAIL_PROVIDER": "sendgrid", "SMTP_HOST": "", "BREVO_API_KEY": ""},
        ):
            # First attempt -> pending with nextAttemptAt, no sentAt
            first_delivery = MagicMock(
                id="del-cfg-1",
                channel=CHANNEL_EMAIL,
                destination="user@example.com",
                attemptCount=0,
                notificationId="notif-1",
                sentAt=None,
            )
            with patch.dict("os.environ", env), \
                 patch("app.services.notifications.channels.support_identity", new_callable=AsyncMock, return_value=(None, None, None)), \
                 patch("app.services.notifications.dispatcher.db") as mock_db:
                mock_db.notificationdelivery.update = AsyncMock()
                res1 = await execute_single_delivery(
                    first_delivery, rendered, payload={}, event_type=EVENT_ORDER_CREATED, recipient=rec
                )
            self.assertEqual(res1, STATUS_PENDING, env)
            data1 = mock_db.notificationdelivery.update.call_args_list[-1][1]["data"]
            self.assertEqual(data1["status"], STATUS_PENDING)
            self.assertIsNotNone(data1["nextAttemptAt"])
            self.assertTrue(data1["lastError"])
            self.assertNotIn("sentAt", data1)

            # Exhausted attempt -> dead_letter with lastError, no sentAt
            final_delivery = MagicMock(
                id="del-cfg-1",
                channel=CHANNEL_EMAIL,
                destination="user@example.com",
                attemptCount=3,
                notificationId="notif-1",
                sentAt=None,
            )
            with patch.dict("os.environ", env), \
                 patch("app.services.notifications.channels.support_identity", new_callable=AsyncMock, return_value=(None, None, None)), \
                 patch("app.services.notifications.dispatcher.db") as mock_db:
                mock_db.notificationdelivery.update = AsyncMock()
                res2 = await execute_single_delivery(
                    final_delivery, rendered, payload={}, event_type=EVENT_ORDER_CREATED, recipient=rec
                )
            self.assertEqual(res2, STATUS_DEAD_LETTER, env)
            data2 = mock_db.notificationdelivery.update.call_args_list[-1][1]["data"]
            self.assertEqual(data2["status"], STATUS_DEAD_LETTER)
            self.assertIsNone(data2["nextAttemptAt"])
            self.assertTrue(data2["lastError"])
            self.assertNotIn("sentAt", data2)

    async def test_execute_single_delivery_sent_sets_sent_at_and_preserves_existing(self):
        mock_delivery = MagicMock(
            id="del-sent-1",
            channel=CHANNEL_EMAIL,
            destination="user@example.com",
            attemptCount=0,
            notificationId="notif-1",
            sentAt=None,
        )
        rendered = {"title": "T", "body": "B", "subject": "S", "is_customer_facing": True}
        rec = ResolvedRecipient(email="user@example.com", is_internal=False)

        with patch("app.services.notifications.dispatcher.deliver_email", new_callable=AsyncMock, return_value=(STATUS_SENT, None)), \
             patch("app.services.notifications.dispatcher.db") as mock_db:
            mock_db.notificationdelivery.update = AsyncMock()
            status_result = await execute_single_delivery(
                mock_delivery, rendered, payload={}, event_type=EVENT_ORDER_CREATED, recipient=rec
            )

        self.assertEqual(status_result, STATUS_SENT)
        update_data = mock_db.notificationdelivery.update.call_args_list[-1][1]["data"]
        self.assertEqual(update_data["status"], STATUS_SENT)
        self.assertIsNotNone(update_data["sentAt"])

        # Existing sentAt is not overwritten
        already_sent = MagicMock(
            id="del-sent-2",
            channel=CHANNEL_EMAIL,
            destination="user@example.com",
            attemptCount=1,
            notificationId="notif-1",
            sentAt=datetime(2026, 11, 30, 12, 0, 0, tzinfo=timezone.utc),
        )
        with patch("app.services.notifications.dispatcher.deliver_email", new_callable=AsyncMock, return_value=(STATUS_SENT, None)), \
             patch("app.services.notifications.dispatcher.db") as mock_db:
            mock_db.notificationdelivery.update = AsyncMock()
            await execute_single_delivery(
                already_sent, rendered, payload={}, event_type=EVENT_ORDER_CREATED, recipient=rec
            )
        update_data_2 = mock_db.notificationdelivery.update.call_args_list[-1][1]["data"]
        self.assertNotIn("sentAt", update_data_2)

    async def test_get_dead_letter_deliveries(self):
        mock_dead_items = [
            MagicMock(
                id="dl-1",
                notificationId="n-1",
                channel="email",
                destination="bad@domain.com",
                status="dead_letter",
                attemptCount=4,
                lastError="SMTP timeout",
                createdAt=datetime.now(timezone.utc),
                updatedAt=datetime.now(timezone.utc),
                notification=MagicMock(eventType="order.created", title="Order Confirmation", category="order"),
            )
        ]

        with patch("app.services.notifications.dispatcher.db") as mock_db:
            mock_db.notificationdelivery.count = AsyncMock(return_value=1)
            mock_db.notificationdelivery.find_many = AsyncMock(return_value=mock_dead_items)

            res = await get_dead_letter_deliveries(limit=10, offset=0)
            self.assertEqual(res["total"], 1)
            self.assertEqual(len(res["items"]), 1)
            self.assertEqual(res["items"][0]["status"], "dead_letter")

    async def test_dead_letter_queries_sort_by_real_columns(self):
        # Mocks accept any sort field, so check them against the real models:
        # ordering by a column the table lacks is a 500 on Postgres.
        from prisma.models import NotificationDelivery, NotificationEvent
        with patch("app.services.notifications.dispatcher.db") as mock_db:
            mock_db.notificationdelivery.count = AsyncMock(return_value=0)
            mock_db.notificationdelivery.find_many = AsyncMock(return_value=[])
            mock_db.notificationevent.count = AsyncMock(return_value=0)
            mock_db.notificationevent.find_many = AsyncMock(return_value=[])
            await get_dead_letter_deliveries(limit=10, offset=0)
        for call, model in ((mock_db.notificationdelivery.find_many, NotificationDelivery),
                            (mock_db.notificationevent.find_many, NotificationEvent)):
            for field in call.await_args.kwargs["order"]:
                self.assertIn(field, model.model_fields, f"{model.__name__} has no {field}")

    async def test_process_event_same_event_same_recipient_reuses_notification(self):
        mock_event = MagicMock(
            id="evt-100",
            eventType=EVENT_ORDER_CREATED,
            entityType="order",
            entityId="ord-100",
            payloadJson={"orderNumber": "FW-100"},
        )
        rec = ResolvedRecipient(user_id="usr-1", email="usr1@example.com", is_internal=False)
        mock_notif = MagicMock(id="notif-100", eventId="evt-100", recipientUserId="usr-1")

        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.resolve_recipients", new_callable=AsyncMock, return_value=[rec]), \
             patch("app.services.notifications.dispatcher.resolve_channels_for_recipient", new_callable=AsyncMock, return_value=[CHANNEL_IN_APP]), \
             patch("app.services.notifications.dispatcher.execute_single_delivery", new_callable=AsyncMock, return_value=STATUS_SENT):

            mock_db.notificationevent.find_unique = AsyncMock(return_value=mock_event)
            mock_db.notificationevent.update = AsyncMock()
            mock_db.notificationdelivery.find_first = AsyncMock(return_value=MagicMock(id="del-1"))
            mock_db.notificationdelivery.update_many = AsyncMock(return_value=1)

            # First pass: no existing notification -> creates notification with eventId
            mock_db.notification.find_many = AsyncMock(return_value=[])
            mock_db.notification.create = AsyncMock(return_value=mock_notif)

            res1 = await process_event("evt-100")
            self.assertEqual(res1["eventId"], "evt-100")
            self.assertEqual(mock_db.notification.create.call_count, 1)
            create_data = mock_db.notification.create.call_args[1]["data"]
            self.assertEqual(create_data["eventId"], "evt-100")
            self.assertEqual(create_data["recipientUserId"], "usr-1")

            # Second pass (retry of same event and recipient): finds existing notification and reuses it
            mock_db.notification.find_many = AsyncMock(return_value=[mock_notif])
            mock_db.notification.create.reset_mock()

            res2 = await process_event("evt-100")
            self.assertEqual(res2["eventId"], "evt-100")
            mock_db.notification.create.assert_not_called()

    async def test_process_event_same_event_different_recipients_creates_separate_notifications(self):
        mock_event = MagicMock(
            id="evt-200",
            eventType=EVENT_ORDER_CREATED,
            entityType="order",
            entityId="ord-200",
            payloadJson={"orderNumber": "FW-200"},
        )
        rec1 = ResolvedRecipient(user_id="usr-1", email="usr1@example.com", is_internal=False)
        rec2 = ResolvedRecipient(user_id="usr-2", email="usr2@example.com", is_internal=False)

        created_notifs = []
        async def fake_create(data):
            n = MagicMock(id=f"notif-{len(created_notifs)+1}", **data)
            created_notifs.append(n)
            return n

        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.resolve_recipients", new_callable=AsyncMock, return_value=[rec1, rec2]), \
             patch("app.services.notifications.dispatcher.resolve_channels_for_recipient", new_callable=AsyncMock, return_value=[CHANNEL_IN_APP]), \
             patch("app.services.notifications.dispatcher.execute_single_delivery", new_callable=AsyncMock, return_value=STATUS_SENT):

            mock_db.notificationevent.find_unique = AsyncMock(return_value=mock_event)
            mock_db.notificationevent.update = AsyncMock()
            mock_db.notification.find_many = AsyncMock(return_value=[])
            mock_db.notification.create = AsyncMock(side_effect=fake_create)
            mock_db.notificationdelivery.find_first = AsyncMock(return_value=MagicMock(id="del-1"))
            mock_db.notificationdelivery.update_many = AsyncMock(return_value=1)

            res = await process_event("evt-200")
            self.assertEqual(res["recipientsCount"], 2)
            self.assertEqual(mock_db.notification.create.call_count, 2)
            first_call_data = mock_db.notification.create.call_args_list[0][1]["data"]
            second_call_data = mock_db.notification.create.call_args_list[1][1]["data"]
            self.assertEqual(first_call_data["eventId"], "evt-200")
            self.assertEqual(first_call_data["recipientUserId"], "usr-1")
            self.assertEqual(second_call_data["eventId"], "evt-200")
            self.assertEqual(second_call_data["recipientUserId"], "usr-2")

    async def test_retry_order_created_email_keeps_payload_invoice_attachment_subject_and_support_sender(self):
        payload = {
            "orderId": "ord-519",
            "orderNumber": "FW-519",
            "customerName": "Asha",
            "total": 1500.0,
            "reviewBeforePayment": False,
        }
        event = MagicMock(
            id="evt-519",
            eventType=EVENT_ORDER_CREATED,
            entityType="order",
            entityId="ord-519",
            payloadJson=payload,
        )
        notif = MagicMock(
            id="notif-519",
            eventId="evt-519",
            event=event,
            eventType=EVENT_ORDER_CREATED,
            recipientUserId="cust-519",
            recipientEmail="asha@example.com",
            title="Short In-App Title",
            body="Short body",
            actionUrl="/order/ord-519",
        )
        delivery = MagicMock(
            id="del-519",
            notificationId="notif-519",
            channel=CHANNEL_EMAIL,
            destination="asha@example.com",
            attemptCount=1,
            notification=notif,
        )
        customer_rec = ResolvedRecipient(
            email="asha@example.com",
            user_id="cust-519",
            name="Asha",
            role="customer",
            is_internal=False,
        )
        mock_order = MagicMock(id="ord-519", orderNumber="FW-519", items=[MagicMock()])

        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.channels.db") as mock_ch_db, \
             patch("app.services.notifications.dispatcher.resolve_recipients", new_callable=AsyncMock, return_value=[customer_rec]), \
             patch("app.services.invoice.generate_invoice_pdf", return_value=b"%PDF-INV") as mock_pdf, \
             patch("app.services.notifications.channels.support_identity", new_callable=AsyncMock, return_value=("support@fracktal.in", "Fracktal Support", "support@fracktal.in")) as mock_support, \
             patch("app.services.notifications.channels.no_reply_identity", new_callable=AsyncMock) as mock_noreply, \
             patch("app.services.notifications.channels.send_email_async", new_callable=AsyncMock, return_value=True) as mock_send:
            mock_db.notificationdelivery.find_many = AsyncMock(return_value=[delivery])
            mock_db.notificationdelivery.update_many = AsyncMock(return_value=1)
            mock_db.notificationdelivery.update = AsyncMock()
            mock_ch_db.order.find_unique = AsyncMock(return_value=mock_order)

            res = await process_pending_deliveries(batch_size=10, worker_id="w-519")

        self.assertEqual(res["attempted"], 1)
        self.assertEqual(res["results"]["del-519"], STATUS_SENT)
        mock_pdf.assert_called_once()
        mock_support.assert_awaited_once()
        mock_noreply.assert_not_awaited()
        send_kwargs = mock_send.call_args.kwargs
        self.assertEqual(send_kwargs["to"], "asha@example.com")
        self.assertNotEqual(send_kwargs["subject"], "Short In-App Title")
        self.assertIn("FW-519", send_kwargs["subject"])
        self.assertEqual(send_kwargs["attachments"], [("invoice-FW-519.pdf", b"%PDF-INV", "pdf")])
        self.assertEqual(send_kwargs["from_address"], "support@fracktal.in")

    async def test_retry_staff_email_retains_internal_template_and_noreply_sender(self):
        payload = {"orderId": "ord-520", "orderNumber": "FW-520", "customerName": "Asha", "total": 2000.0}
        event = MagicMock(
            id="evt-520",
            eventType=EVENT_ORDER_CREATED,
            entityType="order",
            entityId="ord-520",
            payloadJson=json.dumps(payload),
        )
        notif = MagicMock(
            id="notif-520",
            eventId="evt-520",
            event=event,
            eventType=EVENT_ORDER_CREATED,
            recipientUserId="staff-1",
            recipientEmail="ops@fracktal.in",
            title="New Order Placed: FW-520",
            body="Body",
            actionUrl="/internal/orders/ord-520",
        )
        delivery = MagicMock(
            id="del-520",
            notificationId="notif-520",
            channel=CHANNEL_EMAIL,
            destination="ops@fracktal.in",
            attemptCount=1,
            notification=notif,
        )
        staff_rec = ResolvedRecipient(
            email="ops@fracktal.in",
            user_id="staff-1",
            name="Ops",
            role="internal",
            is_internal=True,
        )

        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.resolve_recipients", new_callable=AsyncMock, return_value=[staff_rec]), \
             patch("app.services.notifications.channels.support_identity", new_callable=AsyncMock) as mock_support, \
             patch("app.services.notifications.channels.no_reply_identity", new_callable=AsyncMock, return_value=("noreply@fracktal.in", "Fracktal Ops", "noreply@fracktal.in")) as mock_noreply, \
             patch("app.services.notifications.channels.send_email_async", new_callable=AsyncMock, return_value=True) as mock_send:
            mock_db.notificationdelivery.find_many = AsyncMock(return_value=[delivery])
            mock_db.notificationdelivery.update_many = AsyncMock(return_value=1)
            mock_db.notificationdelivery.update = AsyncMock()

            res = await process_pending_deliveries(batch_size=10, worker_id="w-520")

        self.assertEqual(res["results"]["del-520"], STATUS_SENT)
        mock_noreply.assert_awaited_once()
        mock_support.assert_not_awaited()
        send_kwargs = mock_send.call_args.kwargs
        self.assertIn("[Internal]", send_kwargs["subject"])
        self.assertEqual(send_kwargs["from_address"], "noreply@fracktal.in")

    async def test_retry_missing_event_or_recipient_dead_letters_without_sending_email(self):
        # 1. Missing NotificationEvent (legacy or deleted event)
        notif_no_event = MagicMock(
            id="notif-no-evt",
            eventId=None,
            event=None,
            eventType=EVENT_ORDER_CREATED,
            recipientUserId="cust-1",
            recipientEmail="cust@example.com",
        )
        del_no_event = MagicMock(
            id="del-no-evt",
            notificationId="notif-no-evt",
            channel=CHANNEL_EMAIL,
            destination="cust@example.com",
            attemptCount=1,
            notification=notif_no_event,
        )

        # 2. Event present, but recipient cannot be resolved
        event_ok = MagicMock(
            id="evt-unmatched",
            eventType=EVENT_ORDER_CREATED,
            entityType="order",
            entityId="ord-1",
            payloadJson={"orderId": "ord-1"},
        )
        notif_no_rec = MagicMock(
            id="notif-no-rec",
            eventId="evt-unmatched",
            event=event_ok,
            eventType=EVENT_ORDER_CREATED,
            recipientUserId="missing-user",
            recipientEmail="missing@example.com",
        )
        del_no_rec = MagicMock(
            id="del-no-rec",
            notificationId="notif-no-rec",
            channel=CHANNEL_EMAIL,
            destination="missing@example.com",
            attemptCount=1,
            notification=notif_no_rec,
        )

        # 3. Same unresolvable recipient on the delivery's last allowed attempt
        from app.services.notifications.constants import MAX_DELIVERY_ATTEMPTS
        del_no_rec_last = MagicMock(
            id="del-no-rec-last",
            notificationId="notif-no-rec",
            channel=CHANNEL_EMAIL,
            destination="missing@example.com",
            attemptCount=MAX_DELIVERY_ATTEMPTS - 1,
            notification=notif_no_rec,
        )

        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.resolve_recipients", new_callable=AsyncMock, return_value=[]), \
             patch("app.services.notifications.channels.send_email_async", new_callable=AsyncMock) as mock_send:
            mock_db.notificationdelivery.find_many = AsyncMock(return_value=[del_no_event, del_no_rec, del_no_rec_last])
            mock_db.notificationdelivery.update_many = AsyncMock(return_value=1)
            mock_db.notificationdelivery.update = AsyncMock()

            res = await process_pending_deliveries(batch_size=10, worker_id="w-err")

        self.assertEqual(res["attempted"], 3)
        mock_send.assert_not_awaited()
        updates = {c.kwargs["where"]["id"]: c.kwargs["data"] for c in mock_db.notificationdelivery.update.call_args_list}
        for data in updates.values():
            self.assertTrue(data["lastError"])

        # A missing event can't come back: dead-letter at once.
        self.assertEqual(res["results"]["del-no-evt"], STATUS_DEAD_LETTER)
        self.assertEqual(updates["del-no-evt"]["status"], STATUS_DEAD_LETTER)
        self.assertIsNone(updates["del-no-evt"]["nextAttemptAt"])

        # An unresolvable recipient may be a database error in the lookup
        # (the lookups return None then): retry with backoff, not dead-letter.
        self.assertEqual(res["results"]["del-no-rec"], STATUS_PENDING)
        self.assertEqual(updates["del-no-rec"]["status"], STATUS_PENDING)
        self.assertIsNotNone(updates["del-no-rec"]["nextAttemptAt"])
        self.assertEqual(updates["del-no-rec"]["attemptCount"], 2)
        self.assertIsNone(updates["del-no-rec"]["lockedAt"])

        # ...until the attempt limit, then dead-letter.
        self.assertEqual(res["results"]["del-no-rec-last"], STATUS_DEAD_LETTER)
        self.assertEqual(updates["del-no-rec-last"]["status"], STATUS_DEAD_LETTER)
        self.assertIsNone(updates["del-no-rec-last"]["nextAttemptAt"])

    async def test_retry_preparation_errors_are_bounded_not_escaping_the_batch(self):
        """An error while re-resolving or re-rendering a retry must not escape
        process_pending_deliveries (it left the delivery locked as pending with
        attemptCount unchanged, claimed again every 5 minutes forever, and
        skipped the rest of the batch). A database error retries with backoff;
        bad data and a non-object payload dead-letter."""
        from prisma.errors import PrismaError

        def delivery(did, payload_json):
            event = MagicMock(id=f"evt-{did}", eventType=EVENT_ORDER_CREATED, entityType="order",
                              entityId="ord-1", payloadJson=payload_json)
            notif = MagicMock(id=f"notif-{did}", eventId=event.id, event=event, eventType=EVENT_ORDER_CREATED,
                              recipientUserId="cust-1", recipientEmail="cust@example.com")
            return MagicMock(id=did, notificationId=notif.id, channel=CHANNEL_EMAIL,
                             destination="cust@example.com", attemptCount=1, notification=notif)

        d_db = delivery("del-db", {"orderId": "ord-1"})
        d_bad = delivery("del-bad", {"orderId": "ord-1"})
        d_null = delivery("del-null", "null")
        d_after = delivery("del-after", {"orderId": "ord-1"})
        # del-null never reaches the lookup (its payload is rejected first).
        lookups = [PrismaError("connection lost"), KeyError("orderNumber"), []]

        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.resolve_recipients", new_callable=AsyncMock, side_effect=lookups), \
             patch("app.services.notifications.channels.send_email_async", new_callable=AsyncMock) as mock_send:
            mock_db.notificationdelivery.find_many = AsyncMock(return_value=[d_db, d_bad, d_null, d_after])
            mock_db.notificationdelivery.update_many = AsyncMock(return_value=1)
            mock_db.notificationdelivery.update = AsyncMock()

            res = await process_pending_deliveries(batch_size=10, worker_id="w-err")

        mock_send.assert_not_awaited()
        self.assertEqual(res["attempted"], 4)  # the batch carried on after each failure
        updates = {c.kwargs["where"]["id"]: c.kwargs["data"] for c in mock_db.notificationdelivery.update.call_args_list}
        self.assertEqual(res["results"]["del-db"], STATUS_PENDING)
        self.assertIsNotNone(updates["del-db"]["nextAttemptAt"])
        self.assertIn("connection lost", updates["del-db"]["lastError"])
        self.assertEqual(res["results"]["del-bad"], STATUS_DEAD_LETTER)
        self.assertEqual(res["results"]["del-null"], STATUS_DEAD_LETTER)
        self.assertIn("not an object", updates["del-null"]["lastError"])
        self.assertEqual(res["results"]["del-after"], STATUS_PENDING)  # no recipient: retried, not lost
    async def test_claim_events_enforces_attempt_limit_next_attempt_at_and_atomic_increment(self):
        from datetime import timedelta

        now = datetime(2026, 11, 30, 10, 0, 0, tzinfo=timezone.utc)
        rows = [
            MagicMock(id="ev-due", processedAt=None, attemptCount=1, nextAttemptAt=now - timedelta(seconds=1), lockedAt=None),
            MagicMock(id="ev-future", processedAt=None, attemptCount=1, nextAttemptAt=now + timedelta(minutes=5), lockedAt=None),
            MagicMock(id="ev-maxed", processedAt=None, attemptCount=MAX_EVENT_ATTEMPTS, nextAttemptAt=None, lockedAt=None),
            MagicMock(id="ev-race", processedAt=None, attemptCount=0, nextAttemptAt=None, lockedAt=None),
        ]

        def matches_where(row, where):
            if "id" in where and row.id != where["id"]:
                return False
            if where.get("processedAt") is None and row.processedAt is not None:
                return False
            if "attemptCount" in where and isinstance(where["attemptCount"], dict):
                if row.attemptCount >= where["attemptCount"]["lt"]:
                    return False
            for clause in where.get("AND", []):
                if "OR" in clause:
                    ok = False
                    for opt in clause["OR"]:
                        if "nextAttemptAt" in opt:
                            cond = opt["nextAttemptAt"]
                            if cond is None and row.nextAttemptAt is None:
                                ok = True
                            elif isinstance(cond, dict) and row.nextAttemptAt is not None and row.nextAttemptAt <= cond["lte"]:
                                ok = True
                        if "lockedAt" in opt:
                            cond = opt["lockedAt"]
                            if cond is None and row.lockedAt is None:
                                ok = True
                            elif isinstance(cond, dict) and row.lockedAt is not None and row.lockedAt < cond["lt"]:
                                ok = True
                    if not ok:
                        return False
            return True

        async def fake_find_many(where, order=None, take=10):
            return [r for r in rows if matches_where(r, where)][:take]

        async def fake_update_many(where, data):
            target = next((r for r in rows if matches_where(r, where)), None)
            if not target:
                return 0
            # Simulate concurrent worker claiming ev-race first
            if target.id == "ev-race":
                return 0
            target.lockedAt = data["lockedAt"]
            target.lockedBy = data["lockedBy"]
            target.attemptCount = data["attemptCount"]
            return 1

        async def fake_find_unique(where):
            return next((r for r in rows if r.id == where["id"]), None)

        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.datetime") as mock_dt:
            mock_dt.now.return_value = now
            mock_db.notificationevent.find_many = AsyncMock(side_effect=fake_find_many)
            mock_db.notificationevent.update_many = AsyncMock(side_effect=fake_update_many)
            mock_db.notificationevent.find_unique = AsyncMock(side_effect=fake_find_unique)

            claimed = await claim_events(batch_size=10, worker_id="w-1")

        self.assertEqual([e.id for e in claimed], ["ev-due"])
        self.assertEqual(rows[0].attemptCount, 2)  # incremented once
        self.assertEqual(rows[2].attemptCount, MAX_EVENT_ATTEMPTS)  # untouched

        # Verify update_many repeats eligibility filters
        first_update_where = mock_db.notificationevent.update_many.call_args_list[0].kwargs["where"]
        self.assertEqual(first_update_where["attemptCount"], {"lt": MAX_EVENT_ATTEMPTS})
        self.assertIn("AND", first_update_where)

    async def test_process_pending_events_retryable_failure_schedules_backoff_and_clears_lock(self):
        ev = MagicMock(id="ev-retry", eventType=EVENT_ORDER_CREATED, attemptCount=1)

        with patch("app.services.notifications.dispatcher.claim_events", new_callable=AsyncMock, return_value=[ev]), \
             patch("app.services.notifications.dispatcher.process_event", new_callable=AsyncMock, side_effect=ConnectionError("db blip")), \
             patch("app.services.notifications.dispatcher.db") as mock_db:
            mock_db.notificationevent.update = AsyncMock()

            res = await process_pending_events(batch_size=10, worker_id="w-1")

        self.assertEqual(res["claimed"], 1)
        self.assertEqual(res["processed"], 0)
        self.assertEqual(len(res["errors"]), 1)
        update_data = mock_db.notificationevent.update.call_args.kwargs["data"]
        self.assertEqual(update_data["lastError"], "db blip")
        self.assertIsNone(update_data["lockedAt"])
        self.assertIsNone(update_data["lockedBy"])
        self.assertIsNotNone(update_data["nextAttemptAt"])
        self.assertNotIn("processedAt", update_data)

    async def test_process_pending_events_database_errors_are_retried_not_dropped(self):
        """A Prisma error during an event (connection dropped, failover) is a
        plain Exception subclass; it must get a backoff retry, not end the
        event on its first attempt (review of PR 524)."""
        from prisma.errors import ClientNotConnectedError, DataError, PrismaError

        for err in (PrismaError("engine connection lost"), ClientNotConnectedError(), RuntimeError("pool exhausted")):
            ev = MagicMock(id="ev-db", eventType=EVENT_ORDER_CREATED, attemptCount=1)
            with patch("app.services.notifications.dispatcher.claim_events", new_callable=AsyncMock, return_value=[ev]), \
                 patch("app.services.notifications.dispatcher.process_event", new_callable=AsyncMock, side_effect=err), \
                 patch("app.services.notifications.dispatcher.db") as mock_db:
                mock_db.notificationevent.update = AsyncMock()
                await process_pending_events(batch_size=10, worker_id="w-1")
            data = mock_db.notificationevent.update.call_args.kwargs["data"]
            self.assertIsNotNone(data["nextAttemptAt"], type(err).__name__)
            self.assertNotIn("attemptCount", data, type(err).__name__)
        self.assertTrue(issubclass(DataError, PrismaError))

    def test_event_retry_rule_ends_only_on_bad_payload_or_explicit_permanent(self):
        from app.services.notifications.retry import PermanentDeliveryError, is_retryable_event_error
        self.assertFalse(is_retryable_event_error(ValueError("bad payload")))
        self.assertFalse(is_retryable_event_error(KeyError("missing")))
        self.assertFalse(is_retryable_event_error(TypeError("wrong type")))
        self.assertFalse(is_retryable_event_error(PermanentDeliveryError("no recipient")))
        self.assertTrue(is_retryable_event_error(RuntimeError("unknown")))
        self.assertTrue(is_retryable_event_error(ConnectionError("db blip")))

    async def test_process_pending_events_permanent_or_exhausted_failure_becomes_terminal(self):
        ev_perm = MagicMock(id="ev-perm", eventType=EVENT_ORDER_CREATED, attemptCount=1)
        ev_exhausted = MagicMock(id="ev-max", eventType=EVENT_ORDER_CREATED, attemptCount=MAX_EVENT_ATTEMPTS)

        with patch("app.services.notifications.dispatcher.claim_events", new_callable=AsyncMock, return_value=[ev_perm, ev_exhausted]), \
             patch("app.services.notifications.dispatcher.process_event", new_callable=AsyncMock, side_effect=[ValueError("bad payload"), ConnectionError("still down")]), \
             patch("app.services.notifications.dispatcher.db") as mock_db:
            mock_db.notificationevent.update = AsyncMock()

            res = await process_pending_events(batch_size=10, worker_id="w-1")

        self.assertEqual(res["processed"], 0)
        self.assertEqual(len(res["errors"]), 2)
        for call_args, expected_err in zip(mock_db.notificationevent.update.call_args_list, ["bad payload", "still down"]):
            data = call_args.kwargs["data"]
            self.assertEqual(data["lastError"], expected_err)
            self.assertIsNone(data["nextAttemptAt"])
            self.assertEqual(data["attemptCount"], MAX_EVENT_ATTEMPTS)
            self.assertIsNone(data["lockedAt"])
            self.assertIsNone(data["lockedBy"])
            self.assertIn("processedAt", data)
            self.assertIsNotNone(data["processedAt"])

    async def test_process_event_different_events_same_recipient_creates_separate_notifications(self):
        mock_event1 = MagicMock(
            id="evt-301",
            eventType=EVENT_ORDER_CREATED,
            entityType="order",
            entityId="ord-300",
            payloadJson={"orderNumber": "FW-300"},
        )
        mock_event2 = MagicMock(
            id="evt-302",
            eventType=EVENT_ORDER_SHIPPED,
            entityType="order",
            entityId="ord-300",
            payloadJson={"orderNumber": "FW-300"},
        )
        rec = ResolvedRecipient(user_id="usr-1", email="usr1@example.com", is_internal=False)

        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.resolve_recipients", new_callable=AsyncMock, return_value=[rec]), \
             patch("app.services.notifications.dispatcher.resolve_channels_for_recipient", new_callable=AsyncMock, return_value=[CHANNEL_IN_APP]), \
             patch("app.services.notifications.dispatcher.execute_single_delivery", new_callable=AsyncMock, return_value=STATUS_SENT):

            mock_db.notificationevent.update = AsyncMock()
            mock_db.notificationdelivery.find_first = AsyncMock(return_value=MagicMock(id="del-1"))
            mock_db.notificationdelivery.update_many = AsyncMock(return_value=1)

            # Processing event 1
            mock_db.notificationevent.find_unique = AsyncMock(return_value=mock_event1)
            mock_db.notification.find_many = AsyncMock(return_value=[])
            mock_db.notification.create = AsyncMock(return_value=MagicMock(id="notif-301", eventId="evt-301", recipientUserId="usr-1"))

            await process_event("evt-301")
            self.assertEqual(mock_db.notification.find_many.call_args[1]["where"]["eventId"], "evt-301")
            self.assertEqual(mock_db.notification.create.call_args[1]["data"]["eventId"], "evt-301")

            # Processing event 2 for same recipient
            mock_db.notificationevent.find_unique = AsyncMock(return_value=mock_event2)
            mock_db.notification.find_many = AsyncMock(return_value=[])
            mock_db.notification.create = AsyncMock(return_value=MagicMock(id="notif-302", eventId="evt-302", recipientUserId="usr-1"))

            await process_event("evt-302")
            self.assertEqual(mock_db.notification.find_many.call_args[1]["where"]["eventId"], "evt-302")
            self.assertEqual(mock_db.notification.create.call_args[1]["data"]["eventId"], "evt-302")

    async def test_process_event_retry_reuses_existing_delivery(self):
        mock_event = MagicMock(
            id="evt-400",
            eventType=EVENT_ORDER_CREATED,
            entityType="order",
            entityId="ord-400",
            payloadJson={"orderNumber": "FW-400"},
        )
        rec = ResolvedRecipient(user_id="usr-1", email="usr1@example.com", is_internal=False)
        mock_notif = MagicMock(id="notif-400", eventId="evt-400", recipientUserId="usr-1")
        existing_deliv = MagicMock(id="deliv-400", notificationId="notif-400", channel=CHANNEL_IN_APP)

        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.resolve_recipients", new_callable=AsyncMock, return_value=[rec]), \
             patch("app.services.notifications.dispatcher.resolve_channels_for_recipient", new_callable=AsyncMock, return_value=[CHANNEL_IN_APP]), \
             patch("app.services.notifications.dispatcher.execute_single_delivery", new_callable=AsyncMock, return_value=STATUS_SENT):

            mock_db.notificationevent.find_unique = AsyncMock(return_value=mock_event)
            mock_db.notificationevent.update = AsyncMock()
            mock_db.notification.find_many = AsyncMock(return_value=[mock_notif])
            mock_db.notification.create = AsyncMock()
            mock_db.notificationdelivery.find_first = AsyncMock(return_value=existing_deliv)
            mock_db.notificationdelivery.create = AsyncMock()
            mock_db.notificationdelivery.update_many = AsyncMock(return_value=1)

            res = await process_event("evt-400")
            mock_db.notificationdelivery.create.assert_not_called()
            self.assertEqual(res["deliveriesCount"], 1)


# ──────────────────────────────────────────────────────────────────────────────
# 7. Notification API & Tenant Security Tests
# ──────────────────────────────────────────────────────────────────────────────

class TestNotificationApi(unittest.IsolatedAsyncioTestCase):
    async def test_unread_count_returns_zero_for_unauthenticated_caller(self):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/api/notifications/unread-count")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json(), {"count": 0})

    async def test_customer_cannot_mark_other_user_notification_as_read(self):
        mock_notif = MagicMock(
            id="notif-other",
            recipientUserId="user-other-person",
            recipientEmail="other@example.com",
            readAt=None,
        )

        with patch("app.api.routes.auth.db") as mock_auth_db, \
             patch("app.api.routes.notifications.db") as mock_notif_db:
            caller = MagicMock(id="user-alice", email="alice@example.com", role="customer", createdAt=datetime.now(timezone.utc))
            mock_auth_db.user.find_unique = AsyncMock(return_value=caller)
            mock_notif_db.notification.find_unique = AsyncMock(return_value=mock_notif)

            token = create_access_token(data={"sub": "user-alice", "role": "customer"})
            headers = {"Authorization": f"Bearer {token}"}

            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.patch("/api/notifications/notif-other/read", headers=headers)
                # Must return 404 to avoid leaking existence of another user's notification
                self.assertEqual(resp.status_code, 404)

    async def test_worker_endpoints_reject_unauthenticated_access(self):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post("/internal/notifications/process-pending")
            self.assertEqual(resp.status_code, 403)

    async def test_worker_endpoints_accept_valid_internal_service_token(self):
        with patch.dict("os.environ", {"INTERNAL_SERVICE_TOKEN": "valid-secret-token-123"}), \
             patch("app.api.routes.notifications.process_pending_events", new_callable=AsyncMock) as mock_ev, \
             patch("app.api.routes.notifications.process_pending_deliveries", new_callable=AsyncMock) as mock_del:
            mock_ev.return_value = {"claimed": 0, "processed": 0, "errors": []}
            mock_del.return_value = {"attempted": 0, "results": {}}

            headers = {"X-Internal-Service-Token": "valid-secret-token-123"}
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.post("/internal/notifications/process-pending", headers=headers)
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp.json()["status"], "ok")

    async def test_customer_cannot_claim_guest_notification_created_before_account(self):
        account_time = datetime(2026, 11, 1, 12, 0, 0, tzinfo=timezone.utc)
        pre_account_notif = MagicMock(
            id="notif-pre",
            recipientUserId=None,
            recipientEmail="alice@example.com",
            createdAt=datetime(2026, 10, 25, 12, 0, 0, tzinfo=timezone.utc),
            readAt=None,
        )

        with patch("app.api.routes.auth.db") as mock_auth_db, \
             patch("app.api.routes.notifications.db") as mock_notif_db:
            caller = MagicMock(id="user-alice", email="alice@example.com", role="customer", createdAt=account_time)
            mock_auth_db.user.find_unique = AsyncMock(return_value=caller)
            mock_notif_db.notification.find_unique = AsyncMock(return_value=pre_account_notif)

            token = create_access_token(data={"sub": "user-alice", "role": "customer"})
            headers = {"Authorization": f"Bearer {token}"}

            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.patch("/api/notifications/notif-pre/read", headers=headers)
                self.assertEqual(resp.status_code, 404)

    async def test_customer_can_claim_guest_notification_created_after_account(self):
        account_time = datetime(2026, 11, 1, 12, 0, 0, tzinfo=timezone.utc)
        post_account_notif = MagicMock(
            id="notif-post",
            recipientUserId=None,
            recipientEmail="alice@example.com",
            createdAt=datetime(2026, 11, 2, 12, 0, 0, tzinfo=timezone.utc),
            readAt=None,
            eventType="order.created",
            category="order",
            title="Order Placed",
            body="Thank you for your order",
            actionUrl=None,
            entityType="order",
            entityId="ord-1",
            expiresAt=None,
        )

        with patch("app.api.routes.auth.db") as mock_auth_db, \
             patch("app.api.routes.notifications.db") as mock_notif_db:
            caller = MagicMock(id="user-alice", email="alice@example.com", role="customer", createdAt=account_time)
            mock_auth_db.user.find_unique = AsyncMock(return_value=caller)
            mock_notif_db.notification.find_unique = AsyncMock(return_value=post_account_notif)
            mock_notif_db.notification.update_many = AsyncMock(return_value=1)

            token = create_access_token(data={"sub": "user-alice", "role": "customer"})
            headers = {"Authorization": f"Bearer {token}"}

            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.patch("/api/notifications/notif-post/read", headers=headers)
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp.json()["id"], "notif-post")

    async def test_case_insensitive_email_matching_in_visibility_and_read(self):
        from app.api.routes.notifications import _build_user_visibility_filter

        account_time = datetime(2026, 11, 1, 12, 0, 0, tzinfo=timezone.utc)
        user_mixed = {"id": "user-bob", "email": "Bob.Builder@Example.COM", "role": "customer", "createdAt": account_time}
        filt = _build_user_visibility_filter(user_mixed)
        email_condition = filt["OR"][1]
        self.assertEqual(email_condition["recipientEmail"]["equals"], "bob.builder@example.com")
        self.assertEqual(email_condition["recipientEmail"]["mode"], "insensitive")
        self.assertIsNone(email_condition["recipientUserId"])
        self.assertEqual(email_condition["createdAt"], {"gte": account_time})

    async def test_staff_list_excludes_a_customers_notification_carrying_the_staff_email(self):
        """A customer can type a staff address as the order contact email, so an
        order notification may have recipientUserId=<customer> and
        recipientEmail=<staff email>. The staff list, unread count and read-all
        (which all use this filter) must not match it, and neither may the
        single-record check (#520 review)."""
        from app.api.routes.notifications import _build_user_visibility_filter, _is_notification_visible_to_user

        for role in ("internal", "admin"):
            staff = {"id": "staff-1", "email": "Ops@Fracktal.in", "role": role}
            filt = _build_user_visibility_filter(staff)
            email_conditions = [c for c in filt["OR"] if "recipientEmail" in c and isinstance(c["recipientEmail"], dict)]
            self.assertEqual(len(email_conditions), 1, role)
            self.assertIn("recipientUserId", email_conditions[0], role)
            self.assertIsNone(email_conditions[0]["recipientUserId"], role)
            self.assertEqual(email_conditions[0]["recipientEmail"], {"equals": "ops@fracktal.in", "mode": "insensitive"})

            customers = MagicMock(recipientUserId="customer-9", recipientEmail="ops@fracktal.in")
            email_only = MagicMock(recipientUserId=None, recipientEmail="OPS@fracktal.in")
            self.assertFalse(_is_notification_visible_to_user(customers, staff), role)
            self.assertTrue(_is_notification_visible_to_user(email_only, staff), role)

    async def test_customer_cannot_claim_another_users_notification_with_same_email(self):
        account_time = datetime(2026, 11, 1, 12, 0, 0, tzinfo=timezone.utc)
        user_two_notif = MagicMock(
            id="notif-two",
            recipientUserId="user-other-account",
            recipientEmail="shared@example.com",
            createdAt=datetime(2026, 11, 2, 12, 0, 0, tzinfo=timezone.utc),
            readAt=None,
        )

        with patch("app.api.routes.auth.db") as mock_auth_db, \
             patch("app.api.routes.notifications.db") as mock_notif_db:
            caller = MagicMock(id="user-me", email="shared@example.com", role="customer", createdAt=account_time)
            mock_auth_db.user.find_unique = AsyncMock(return_value=caller)
            mock_notif_db.notification.find_unique = AsyncMock(return_value=user_two_notif)

            token = create_access_token(data={"sub": "user-me", "role": "customer"})
            headers = {"Authorization": f"Bearer {token}"}

            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.patch("/api/notifications/notif-two/read", headers=headers)
                self.assertEqual(resp.status_code, 404)

    async def test_admin_cannot_mark_customer_user_notification_as_read(self):
        customer_notif = MagicMock(
            id="notif-cust-1",
            recipientUserId="user-cust-1",
            recipientEmail="cust@example.com",
            createdAt=datetime.now(timezone.utc),
            readAt=None,
        )
        with patch("app.api.routes.auth.db") as mock_auth_db, \
             patch("app.api.routes.notifications.db") as mock_notif_db:
            admin = MagicMock(id="admin-1", email="admin@fracktal.in", role="admin", createdAt=datetime.now(timezone.utc))
            mock_auth_db.user.find_unique = AsyncMock(return_value=admin)
            mock_notif_db.notification.find_unique = AsyncMock(return_value=customer_notif)
            mock_notif_db.notification.update_many = AsyncMock()
            mock_notif_db.notification.update = AsyncMock()

            token = create_access_token(data={"sub": "admin-1", "role": "admin"})
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.patch("/api/notifications/notif-cust-1/read", headers={"Authorization": f"Bearer {token}"})
                self.assertEqual(resp.status_code, 404)
            mock_notif_db.notification.update_many.assert_not_awaited()
            mock_notif_db.notification.update.assert_not_awaited()

    async def test_internal_staff_cannot_mark_customer_email_only_notification_as_read(self):
        guest_notif = MagicMock(
            id="notif-guest-1",
            recipientUserId=None,
            recipientEmail="guest@example.com",
            createdAt=datetime.now(timezone.utc),
            readAt=None,
        )
        with patch("app.api.routes.auth.db") as mock_auth_db, \
             patch("app.api.routes.notifications.db") as mock_notif_db:
            staff = MagicMock(id="staff-1", email="staff@fracktal.in", role="internal", createdAt=datetime.now(timezone.utc))
            mock_auth_db.user.find_unique = AsyncMock(return_value=staff)
            mock_notif_db.notification.find_unique = AsyncMock(return_value=guest_notif)
            mock_notif_db.notification.update_many = AsyncMock()
            mock_notif_db.notification.update = AsyncMock()

            token = create_access_token(data={"sub": "staff-1", "role": "internal"})
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.patch("/api/notifications/notif-guest-1/read", headers={"Authorization": f"Bearer {token}"})
                self.assertEqual(resp.status_code, 404)
            mock_notif_db.notification.update_many.assert_not_awaited()
            mock_notif_db.notification.update.assert_not_awaited()

    async def test_staff_cannot_mark_other_staff_notification_as_read(self):
        other_staff_notif = MagicMock(
            id="notif-staff-2",
            recipientUserId="staff-2",
            recipientEmail="staff2@fracktal.in",
            createdAt=datetime.now(timezone.utc),
            readAt=None,
        )
        with patch("app.api.routes.auth.db") as mock_auth_db, \
             patch("app.api.routes.notifications.db") as mock_notif_db:
            staff1 = MagicMock(id="staff-1", email="staff1@fracktal.in", role="internal", createdAt=datetime.now(timezone.utc))
            mock_auth_db.user.find_unique = AsyncMock(return_value=staff1)
            mock_notif_db.notification.find_unique = AsyncMock(return_value=other_staff_notif)
            mock_notif_db.notification.update_many = AsyncMock()

            token = create_access_token(data={"sub": "staff-1", "role": "internal"})
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.patch("/api/notifications/notif-staff-2/read", headers={"Authorization": f"Bearer {token}"})
                self.assertEqual(resp.status_code, 404)
            mock_notif_db.notification.update_many.assert_not_awaited()

    async def test_staff_can_mark_own_and_unassigned_system_notification_as_read(self):
        now = datetime.now(timezone.utc)
        own_notif = MagicMock(
            id="notif-own",
            recipientUserId="staff-1",
            recipientEmail="staff1@fracktal.in",
            eventType="order.created",
            category="order",
            title="New Order",
            body="Body",
            actionUrl=None,
            entityType="order",
            entityId="ord-1",
            readAt=None,
            createdAt=now,
            expiresAt=None,
        )
        sys_notif = MagicMock(
            id="notif-sys",
            recipientUserId=None,
            recipientEmail=None,
            eventType="dfm.failed",
            category="review",
            title="System Alert",
            body="Body",
            actionUrl=None,
            entityType="order",
            entityId="ord-1",
            readAt=None,
            createdAt=now,
            expiresAt=None,
        )
        with patch("app.api.routes.auth.db") as mock_auth_db, \
             patch("app.api.routes.notifications.db") as mock_notif_db:
            staff1 = MagicMock(id="staff-1", email="staff1@fracktal.in", role="internal", createdAt=now)
            mock_auth_db.user.find_unique = AsyncMock(return_value=staff1)
            mock_notif_db.notification.update_many = AsyncMock(return_value=1)

            token = create_access_token(data={"sub": "staff-1", "role": "internal"})
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                mock_notif_db.notification.find_unique = AsyncMock(return_value=own_notif)
                resp1 = await client.patch("/api/notifications/notif-own/read", headers={"Authorization": f"Bearer {token}"})
                self.assertEqual(resp1.status_code, 200)
                self.assertEqual(resp1.json()["id"], "notif-own")

                # Verify authorization visibility predicate is included in update_many where
                update_where = mock_notif_db.notification.update_many.call_args.kwargs["where"]
                self.assertIn("AND", update_where)

                mock_notif_db.notification.find_unique = AsyncMock(return_value=sys_notif)
                resp2 = await client.patch("/api/notifications/notif-sys/read", headers={"Authorization": f"Bearer {token}"})
                self.assertEqual(resp2.status_code, 200)
                self.assertEqual(resp2.json()["id"], "notif-sys")

    async def test_missing_notification_returns_404(self):
        with patch("app.api.routes.auth.db") as mock_auth_db, \
             patch("app.api.routes.notifications.db") as mock_notif_db:
            staff1 = MagicMock(id="staff-1", email="staff1@fracktal.in", role="internal", createdAt=datetime.now(timezone.utc))
            mock_auth_db.user.find_unique = AsyncMock(return_value=staff1)
            mock_notif_db.notification.find_unique = AsyncMock(return_value=None)
            mock_notif_db.notification.update_many = AsyncMock()

            token = create_access_token(data={"sub": "staff-1", "role": "internal"})
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.patch("/api/notifications/nonexistent/read", headers={"Authorization": f"Bearer {token}"})
                self.assertEqual(resp.status_code, 404)
            mock_notif_db.notification.update_many.assert_not_awaited()

    async def test_cursor_pagination_tie_breaks_when_timestamps_are_equal(self):
        cursor_time = datetime(2026, 11, 2, 12, 0, 0, tzinfo=timezone.utc)
        cursor_notif = MagicMock(
            id="notif-cursor-1",
            createdAt=cursor_time,
        )

        with patch("app.api.routes.auth.db") as mock_auth_db, \
             patch("app.api.routes.notifications.db") as mock_notif_db:
            caller = MagicMock(id="user-alice", email="alice@example.com", role="customer", createdAt=datetime(2026, 11, 1, 12, 0, 0, tzinfo=timezone.utc))
            mock_auth_db.user.find_unique = AsyncMock(return_value=caller)
            mock_notif_db.notification.find_unique = AsyncMock(return_value=cursor_notif)
            mock_notif_db.notification.find_many = AsyncMock(return_value=[])

            token = create_access_token(data={"sub": "user-alice", "role": "customer"})
            headers = {"Authorization": f"Bearer {token}"}

            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.get("/api/notifications?cursor=notif-cursor-1", headers=headers)
                self.assertEqual(resp.status_code, 200)

            # Check that find_many was called with compound (createdAt, id) ordering and tie-breaking where clause
            find_call = mock_notif_db.notification.find_many.call_args[1]
            self.assertEqual(find_call["order"], [{"createdAt": "desc"}, {"id": "desc"}])
            where = find_call["where"]
            self.assertIn("AND", where)
            cursor_condition = None
            for cond in where["AND"]:
                if "OR" in cond and any("createdAt" in c for c in cond["OR"]):
                    cursor_condition = cond
                    break
            self.assertIsNotNone(cursor_condition)
            self.assertEqual(len(cursor_condition["OR"]), 2)

    async def test_list_unread_count_and_read_all_exclude_expired_notifications(self):
        now = datetime.now(timezone.utc)

        def has_expiry_clause(where: dict) -> bool:
            and_clauses = where.get("AND", [])
            for clause in and_clauses:
                opts = clause.get("OR", [])
                if any(o.get("expiresAt") is None for o in opts) and any(
                    isinstance(o.get("expiresAt"), dict) and "gt" in o["expiresAt"] for o in opts
                ):
                    return True
            return False

        with patch("app.api.routes.auth.db") as mock_auth_db, \
             patch("app.api.routes.notifications.db") as mock_notif_db:
            caller = MagicMock(id="user-alice", email="alice@example.com", role="customer", createdAt=now)
            mock_auth_db.user.find_unique = AsyncMock(return_value=caller)
            mock_notif_db.notification.find_many = AsyncMock(return_value=[])
            mock_notif_db.notification.count = AsyncMock(return_value=0)
            mock_notif_db.notification.update_many = AsyncMock(return_value=0)

            token = create_access_token(data={"sub": "user-alice", "role": "customer"})
            headers = {"Authorization": f"Bearer {token}"}

            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                r1 = await client.get("/api/notifications", headers=headers)
                r2 = await client.get("/api/notifications/unread-count", headers=headers)
                r3 = await client.post("/api/notifications/read-all", headers=headers)
                self.assertEqual(r1.status_code, 200)
                self.assertEqual(r2.status_code, 200)
                self.assertEqual(r3.status_code, 200)

            self.assertTrue(has_expiry_clause(mock_notif_db.notification.find_many.call_args.kwargs["where"]))
            self.assertTrue(has_expiry_clause(mock_notif_db.notification.count.call_args.kwargs["where"]))
            self.assertTrue(has_expiry_clause(mock_notif_db.notification.update_many.call_args.kwargs["where"]))


# ──────────────────────────────────────────────────────────────────────────────
# 8. Immediate Processing & Quote API Response Contracts Tests
# ──────────────────────────────────────────────────────────────────────────────

class TestImmediateProcessingAndContracts(unittest.IsolatedAsyncioTestCase):
    async def test_email_claims_safe_iso_string_parsing(self):
        from app.services.email_claims import account_created_at, email_claim_window, may_claim_by_email

        user_iso = {"createdAt": "2026-11-01T12:00:00Z"}
        parsed = account_created_at(user_iso)
        self.assertIsInstance(parsed, datetime)
        self.assertEqual(parsed.tzinfo, timezone.utc)

        window = email_claim_window(user_iso)
        self.assertEqual(window, {"gte": parsed})

        record_before = datetime(2026, 10, 31, 12, 0, 0, tzinfo=timezone.utc)
        record_after = datetime(2026, 11, 2, 12, 0, 0, tzinfo=timezone.utc)

        self.assertFalse(may_claim_by_email(user_iso, record_before))
        self.assertTrue(may_claim_by_email(user_iso, record_after))

    async def test_email_claims_naive_and_aware_datetime_compatibility(self):
        from app.services.email_claims import may_claim_by_email

        user = {"createdAt": datetime(2026, 11, 1, 12, 0, 0)}  # naive
        record_aware = datetime(2026, 11, 2, 12, 0, 0, tzinfo=timezone.utc)
        self.assertTrue(may_claim_by_email(user, record_aware))

        user_aware = {"createdAt": datetime(2026, 11, 1, 12, 0, 0, tzinfo=timezone.utc)}
        record_naive = datetime(2026, 11, 2, 12, 0, 0)
        self.assertTrue(may_claim_by_email(user_aware, record_naive))


# ──────────────────────────────────────────────────────────────────────────────
# 9. PR #466 Review Blockers Regression Tests
# ──────────────────────────────────────────────────────────────────────────────

class TestPR466ReviewBlockers(unittest.IsolatedAsyncioTestCase):
    async def test_manual_cash_payments_on_different_orders_use_distinct_event_keys(self):
        from app.api.routes.customer import ManualPayment, record_manual_payment

        admin_user = {"id": "admin-1", "email": "admin@example.com", "role": "admin"}
        body = ManualPayment(amount=500.0, method="cash", reference="cash")

        async def run_for_order(order_id: str, payment_id: str):
            order = MagicMock(
                id=order_id,
                orderNumber=f"ORD-{order_id}",
                status="confirmed",
                totalAmount=500.0,
                totalAmountPaise=50000,
                paidPaise=0,
                paidAt=None,
                customerId="cust-1",
            )
            payment = MagicMock(id=payment_id, orderId=order_id, amount=50000)

            tx = MagicMock()
            tx.order.find_unique = AsyncMock(return_value=order)
            tx.payment.find_many = AsyncMock(return_value=[])
            tx.payment.create = AsyncMock(return_value=payment)
            tx.order.update = AsyncMock(return_value=order)
            tx.activitylog.create = AsyncMock()
            tx_cm = MagicMock()
            tx_cm.__aenter__ = AsyncMock(return_value=tx)
            tx_cm.__aexit__ = AsyncMock(return_value=False)

            with patch("app.api.routes.customer.db") as mock_db, \
                 patch("app.services.payments.service._lock_order", AsyncMock()), \
                 patch("app.api.routes.customer.publish_payment_event", AsyncMock(return_value=MagicMock(id=f"evt-{payment_id}"))) as pub_mock, \
                 patch("app.api.routes.customer.process_event", AsyncMock()):
                mock_db.order.find_unique = AsyncMock(return_value=order)
                mock_db.tx.return_value = tx_cm
                await record_manual_payment(order_id, body, current_user=admin_user)
                return pub_mock.await_args.kwargs["provider_event_id"]

        key1 = await run_for_order("order-1", "pay-1")
        key2 = await run_for_order("order-2", "pay-2")
        self.assertEqual(key1, "manual:pay-1")
        self.assertEqual(key2, "manual:pay-2")
        self.assertNotEqual(key1, key2)

    async def test_reprocessing_already_processed_event_skips_sent_and_dispatches_pending(self):
        processed_event = MagicMock(
            id="evt-done",
            eventType=EVENT_ORDER_CREATED,
            entityType="order",
            entityId="order-1",
            payload={},
            processedAt=datetime.now(timezone.utc),
        )
        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.resolve_recipients", AsyncMock()) as resolve_mock, \
             patch("app.services.notifications.dispatcher.execute_single_delivery", AsyncMock()) as exec_mock:
            mock_db.notificationevent.find_unique = AsyncMock(return_value=processed_event)
            done_res = await process_event("evt-done", worker_id="w-1")

        self.assertTrue(done_res["alreadyProcessed"])
        resolve_mock.assert_not_awaited()
        exec_mock.assert_not_awaited()

        recipient = ResolvedRecipient(email="c@example.com", user_id=None, name="Cust", role="customer", is_internal=False)
        sent_deliv = MagicMock(id="deliv-sent", status=STATUS_SENT)
        pending_deliv = MagicMock(id="deliv-pending", status=STATUS_PENDING)
        retry_event = MagicMock(
            id="evt-retry",
            eventType=EVENT_ORDER_CREATED,
            entityType="order",
            entityId="order-1",
            payloadJson={"orderNumber": "ORD-1"},
            processedAt=None,
        )

        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.resolve_recipients", AsyncMock(return_value=[recipient, recipient])), \
             patch("app.services.notifications.dispatcher.resolve_channels_for_recipient", AsyncMock(return_value=[CHANNEL_EMAIL])), \
             patch("app.services.notifications.dispatcher.render_notification", return_value={"category": "order", "subject": "S", "body": "B", "title": "T"}), \
             patch("app.services.notifications.dispatcher.execute_single_delivery", AsyncMock(return_value=True)) as exec_mock:
            mock_db.notificationevent.find_unique = AsyncMock(return_value=retry_event)
            mock_db.notificationevent.update = AsyncMock()
            mock_db.notification.find_many = AsyncMock(return_value=[MagicMock(id="notif-1")])
            mock_db.notificationdelivery.find_first = AsyncMock(side_effect=[sent_deliv, pending_deliv])
            mock_db.notificationdelivery.update_many = AsyncMock(return_value=1)
            result = await process_event("evt-retry", worker_id="w-1")

        exec_mock.assert_awaited_once()
        self.assertIs(exec_mock.await_args.args[0], pending_deliv)
        self.assertEqual(result["deliveriesCount"], 1)

    async def test_concurrent_immediate_and_scheduler_process_event_dispatches_once(self):
        recipient = ResolvedRecipient(email="c@example.com", user_id=None, name="Cust", role="customer", is_internal=False)
        deliv = MagicMock(id="deliv-1", status=STATUS_PENDING)
        event = MagicMock(
            id="evt-race",
            eventType=EVENT_ORDER_CREATED,
            entityType="order",
            entityId="order-1",
            payloadJson={"orderNumber": "ORD-1"},
            processedAt=None,
        )

        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.resolve_recipients", AsyncMock(return_value=[recipient])) as resolve_mock, \
             patch("app.services.notifications.dispatcher.resolve_channels_for_recipient", AsyncMock(return_value=[CHANNEL_EMAIL])), \
             patch("app.services.notifications.dispatcher.render_notification", return_value={"category": "order", "subject": "S", "body": "B", "title": "T"}), \
             patch("app.services.notifications.dispatcher.execute_single_delivery", AsyncMock(return_value=True)) as exec_mock:
            mock_db.notificationevent.find_unique = AsyncMock(return_value=event)
            mock_db.notificationevent.update_many = AsyncMock(side_effect=[1, 0])
            mock_db.notificationevent.update = AsyncMock()
            mock_db.notification.find_many = AsyncMock(return_value=[])
            mock_db.notification.create = AsyncMock(return_value=MagicMock(id="notif-1"))
            mock_db.notificationdelivery.find_first = AsyncMock(return_value=None)
            mock_db.notificationdelivery.create = AsyncMock(return_value=deliv)
            mock_db.notificationdelivery.update_many = AsyncMock(return_value=1)

            res1 = await process_event("evt-race")
            res2 = await process_event("evt-race")

        self.assertEqual(res1["deliveriesCount"], 1)
        self.assertTrue(res2.get("alreadyProcessed"))
        resolve_mock.assert_awaited_once()
        exec_mock.assert_awaited_once()
        self.assertIs(exec_mock.await_args.args[0], deliv)

    async def test_transient_db_error_in_recipient_lookup_propagates(self):
        from prisma.errors import PrismaError
        from app.services.notifications.recipients import get_internal_staff_recipients

        with patch("app.services.notifications.recipients.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(side_effect=PrismaError("db timeout"))
            with self.assertRaises(PrismaError):
                await resolve_order_customer_recipient("order-1")

            mock_db.user.find_many = AsyncMock(side_effect=PrismaError("db timeout"))
            with self.assertRaises(PrismaError):
                await get_internal_staff_recipients()

    async def test_in_app_notification_create_failure_propagates_for_retry(self):
        recipient = ResolvedRecipient(email="c@example.com", user_id="user-1", name="Cust", role="customer", is_internal=False)
        event = MagicMock(
            id="evt-inapp-err",
            eventType=EVENT_ORDER_CREATED,
            entityType="order",
            entityId="order-1",
            payloadJson={"orderNumber": "ORD-1"},
            processedAt=None,
        )

        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.resolve_recipients", AsyncMock(return_value=[recipient])), \
             patch("app.services.notifications.dispatcher.render_notification", return_value={"category": "order", "subject": "S", "body": "B", "action_url": "/o/1", "title": "T"}):
            mock_db.notificationevent.find_unique = AsyncMock(return_value=event)
            mock_db.notificationevent.update_many = AsyncMock(return_value=1)
            mock_db.notification.find_many = AsyncMock(return_value=[])
            mock_db.notification.create = AsyncMock(side_effect=RuntimeError("db write failed"))

            with self.assertRaises(RuntimeError):
                await process_event("evt-inapp-err")

    async def test_failure_state_update_error_in_process_pending_events_does_not_crash_batch(self):
        evt1 = MagicMock(id="evt-1", attemptCount=1)
        evt2 = MagicMock(id="evt-2", attemptCount=1)

        with patch("app.services.notifications.dispatcher.claim_events", AsyncMock(return_value=[evt1, evt2])), \
             patch("app.services.notifications.dispatcher.process_event", AsyncMock(side_effect=[RuntimeError("boom"), {"sent": 1, "failed": 0, "skipped": 0}])), \
             patch("app.services.notifications.dispatcher.db") as mock_db:
            mock_db.notificationevent.update = AsyncMock(side_effect=RuntimeError("state update failed"))
            summary = await process_pending_events(batch_size=10)

        self.assertEqual(summary["processed"], 1)
        self.assertEqual(len(summary["errors"]), 1)
        self.assertIn("failureUpdateError", summary["errors"][0])

    async def test_attempt_limit_exhaustion_marks_processed_and_surfaces_in_dead_letters(self):
        evt = MagicMock(id="evt-exhausted", attemptCount=MAX_EVENT_ATTEMPTS)

        with patch("app.services.notifications.dispatcher.claim_events", AsyncMock(return_value=[evt])), \
             patch("app.services.notifications.dispatcher.process_event", AsyncMock(side_effect=RuntimeError("permanent db failure"))), \
             patch("app.services.notifications.dispatcher.db") as mock_db:
            mock_db.notificationevent.update = AsyncMock()
            summary = await process_pending_events(batch_size=10)

        self.assertEqual(len(summary["errors"]), 1)
        update_data = mock_db.notificationevent.update.await_args.kwargs["data"]
        self.assertIsNotNone(update_data["processedAt"])
        self.assertIsNone(update_data["nextAttemptAt"])
        self.assertIn("permanent db failure", update_data["lastError"])

        with patch("app.services.notifications.dispatcher.db") as mock_db:
            mock_db.notificationdelivery.count = AsyncMock(return_value=0)
            mock_db.notificationdelivery.find_many = AsyncMock(return_value=[])
            mock_db.notificationevent.count = AsyncMock(return_value=1)
            mock_db.notificationevent.find_many = AsyncMock(return_value=[evt])
            dl = await get_dead_letter_deliveries(limit=50)

        self.assertEqual(dl["failedEventsTotal"], 1)
        self.assertEqual(len(dl["failedEvents"]), 1)
        self.assertEqual(dl["failedEvents"][0]["id"], "evt-exhausted")

    async def test_requeue_misconfigured_dead_letters_filters_in_db_and_is_idempotent(self):
        from app.services.notifications.dispatcher import (
            _EXACT_MISCONFIGURED_ERRORS,
            requeue_misconfigured_email_dead_letters,
        )

        # Simulate 60 unrelated rows (e.g. permanent 4xx dead_letters or logged_only)
        # that would stall Python-side filtering; DB-side `where` skips them and
        # returns only the matching misconfigured dead_letter row.
        matching = MagicMock(
            id="del-bad-1",
            status=STATUS_DEAD_LETTER,
            lastError="EMAIL_PROVIDER is unset and SMTP_HOST is missing in Cloud Run environment.",
            sentAt=None,
        )

        with patch("app.services.notifications.dispatcher.db") as mock_db:
            mock_db.notificationdelivery.find_many = AsyncMock(side_effect=[[matching], [matching], []])
            mock_db.notificationdelivery.update_many = AsyncMock(return_value=1)

            dry = await requeue_misconfigured_email_dead_letters(batch_size=50, max_age_days=7, dry_run=True)
            first = await requeue_misconfigured_email_dead_letters(batch_size=50, max_age_days=7)
            second = await requeue_misconfigured_email_dead_letters(batch_size=50, max_age_days=7)

        self.assertTrue(dry["dryRun"])
        self.assertEqual(dry["scanned"], 1)
        self.assertEqual(dry["requeued"], 0)
        self.assertEqual(dry["candidateIds"], ["del-bad-1"])
        self.assertEqual(first["scanned"], 1)
        self.assertEqual(first["requeued"], 1)
        self.assertEqual(first["requeuedIds"], ["del-bad-1"])
        self.assertFalse(first["dryRun"])
        find_where = mock_db.notificationdelivery.find_many.await_args_list[0].kwargs["where"]
        self.assertEqual(find_where["status"], STATUS_DEAD_LETTER)
        self.assertIn("createdAt", find_where)
        self.assertIn("gte", find_where["createdAt"])
        self.assertEqual(find_where["OR"][0]["lastError"]["in"], _EXACT_MISCONFIGURED_ERRORS)
        update_kwargs = mock_db.notificationdelivery.update_many.await_args.kwargs
        self.assertEqual(update_kwargs["where"], {"id": "del-bad-1", "status": STATUS_DEAD_LETTER})
        self.assertEqual(update_kwargs["data"]["status"], STATUS_PENDING)
        self.assertIsNone(update_kwargs["data"]["sentAt"])
        self.assertIsNone(update_kwargs["data"]["lastError"])
        self.assertIsNotNone(update_kwargs["data"]["nextAttemptAt"])
        self.assertEqual(update_kwargs["data"]["attemptCount"], 0)

        # Idempotent: second run sees no remaining matching rows
        self.assertEqual(second["requeued"], 0)

    async def test_internal_requeue_misconfigured_endpoint(self):
        from app.api.routes.auth import get_current_user_optional

        # Regular internal staff cannot trigger bulk resend; admin or service token can.
        app.dependency_overrides[get_current_user_optional] = lambda: {"id": "staff-1", "role": "internal"}
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                forbidden_res = await client.post("/internal/notifications/requeue-misconfigured?batch_size=25")
            self.assertEqual(forbidden_res.status_code, 403)
        finally:
            app.dependency_overrides.pop(get_current_user_optional, None)

        with patch("app.api.routes.notifications.requeue_misconfigured_email_dead_letters", AsyncMock(return_value={"scanned": 1, "requeued": 1, "requeuedIds": ["del-bad-1"], "dryRun": False})) as mock_req, \
             patch.dict("os.environ", {"INTERNAL_SERVICE_TOKEN": "test-internal-tok"}):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                res = await client.post(
                    "/internal/notifications/requeue-misconfigured?batch_size=25&max_age_days=14&dry_run=false",
                    headers={"X-Internal-Service-Token": "test-internal-tok"},
                )

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["requeued"], 1)
        mock_req.assert_awaited_once_with(batch_size=25, max_age_days=14, dry_run=False)

    async def test_process_pending_events_passes_same_worker_id_and_completes_under_lock(self):
        """Item 1: process_pending_events generates one worker_id, passes it to
        claim_events and real process_event, and completes even when lockedAt is set."""
        recipient = ResolvedRecipient(email="c@example.com", user_id=None, name="Cust", role="customer", is_internal=False)
        event_row = MagicMock(
            id="evt-sched-1",
            eventType=EVENT_ORDER_CREATED,
            entityType="order",
            entityId="order-1",
            payloadJson={"orderNumber": "ORD-1"},
            processedAt=None,
            lockedAt=None,
            lockedBy=None,
            attemptCount=0,
        )

        async def fake_find_many(where=None, order=None, take=None):
            return [event_row] if event_row.processedAt is None else []

        async def fake_update_many(where=None, data=None):
            # Enforce lockedAt check: if already locked, a claim with lockedAt: None matches 0 rows
            if where and "OR" in where and event_row.lockedAt is not None:
                return 0
            for k, v in (data or {}).items():
                if isinstance(v, dict) and "increment" in v:
                    setattr(event_row, k, getattr(event_row, k, 0) + v["increment"])
                else:
                    setattr(event_row, k, v)
            return 1

        async def fake_find_unique(where=None):
            return event_row if (where or {}).get("id") == event_row.id else None

        async def fake_update(where=None, data=None):
            for k, v in (data or {}).items():
                setattr(event_row, k, v)
            return event_row

        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.resolve_recipients", AsyncMock(return_value=[recipient])) as resolve_mock, \
             patch("app.services.notifications.dispatcher.resolve_channels_for_recipient", AsyncMock(return_value=[CHANNEL_EMAIL])), \
             patch("app.services.notifications.dispatcher.render_notification", return_value={"category": "order", "subject": "S", "body": "B", "title": "T"}), \
             patch("app.services.notifications.dispatcher.execute_single_delivery", AsyncMock(return_value=STATUS_SENT)):
            mock_db.notificationevent.find_many = AsyncMock(side_effect=fake_find_many)
            mock_db.notificationevent.update_many = AsyncMock(side_effect=fake_update_many)
            mock_db.notificationevent.find_unique = AsyncMock(side_effect=fake_find_unique)
            mock_db.notificationevent.update = AsyncMock(side_effect=fake_update)
            mock_db.notification.find_many = AsyncMock(return_value=[])
            mock_db.notification.create = AsyncMock(return_value=MagicMock(id="notif-1"))
            mock_db.notificationdelivery.find_first = AsyncMock(return_value=None)
            mock_db.notificationdelivery.create = AsyncMock(return_value=MagicMock(id="del-1", status=STATUS_PENDING))
            mock_db.notificationdelivery.update_many = AsyncMock(return_value=1)

            summary = await process_pending_events(batch_size=5)

        self.assertEqual(summary["claimed"], 1)
        self.assertEqual(summary["processed"], 1)
        resolve_mock.assert_awaited_once()
        self.assertIsNotNone(event_row.processedAt)

    async def test_crashed_last_attempt_stale_locked_event_appears_in_dead_letters(self):
        """Item 3: a crashed last-attempt event (attemptCount >= MAX_EVENT_ATTEMPTS,
        processedAt=None, stale lockedAt) is surfaced in /dead-letters."""
        crashed_evt = MagicMock(
            id="evt-crashed",
            eventType=EVENT_ORDER_CREATED,
            entityType="order",
            entityId="ord-1",
            attemptCount=MAX_EVENT_ATTEMPTS,
            lastError=None,
            processedAt=None,
        )

        with patch("app.services.notifications.dispatcher.db") as mock_db:
            mock_db.notificationdelivery.count = AsyncMock(return_value=0)
            mock_db.notificationdelivery.find_many = AsyncMock(return_value=[])
            mock_db.notificationevent.count = AsyncMock(return_value=1)
            mock_db.notificationevent.find_many = AsyncMock(return_value=[crashed_evt])

            dl = await get_dead_letter_deliveries(limit=50)

        ev_where = mock_db.notificationevent.count.await_args.kwargs["where"]
        self.assertEqual(ev_where["attemptCount"], {"gte": MAX_EVENT_ATTEMPTS})
        self.assertTrue(any(clause.get("processedAt") is None and "lockedAt" in clause for clause in ev_where["OR"]))
        self.assertEqual(dl["failedEventsTotal"], 1)
        self.assertEqual(dl["failedEvents"][0]["id"], "evt-crashed")

    async def test_resolve_recipients_prisma_error_schedules_retry_without_processed_at(self):
        """Item 5: PrismaError raised from resolve_recipients during process_pending_events
        schedules nextAttemptAt and leaves processedAt unset."""
        from prisma.errors import PrismaError

        ev = MagicMock(
            id="evt-prisma-1",
            eventType=EVENT_ORDER_CREATED,
            entityType="order",
            entityId="ord-1",
            payloadJson={"orderNumber": "ORD-1"},
            attemptCount=1,
            processedAt=None,
        )

        with patch("app.services.notifications.dispatcher.claim_events", AsyncMock(return_value=[ev])), \
             patch("app.services.notifications.dispatcher.resolve_recipients", AsyncMock(side_effect=PrismaError("connection lost"))), \
             patch("app.services.notifications.dispatcher.db") as mock_db:
            mock_db.notificationevent.find_unique = AsyncMock(return_value=ev)
            mock_db.notificationevent.update = AsyncMock()

            summary = await process_pending_events(batch_size=10, worker_id="w-1")

        self.assertEqual(summary["processed"], 0)
        self.assertEqual(len(summary["errors"]), 1)
        update_data = mock_db.notificationevent.update.await_args.kwargs["data"]
        self.assertIsNotNone(update_data["nextAttemptAt"])
        self.assertNotIn("processedAt", update_data)

    async def test_replay_failed_event_authorization_eligibility_reset_and_dispatch(self):
        """Item 6: staff-only replay rejects unauthorized callers, rejects non-eligible
        events, resets processedAt/attemptCount/lastError, and dispatches eligible failed events."""
        cust_token = create_access_token(data={"sub": "cust-1", "role": "customer"})
        staff_token = create_access_token(data={"sub": "staff-1", "role": "internal"})
        cust_user = MagicMock(id="cust-1", email="c@example.com", role="customer", createdAt=datetime.now(timezone.utc))
        staff_user = MagicMock(id="staff-1", email="s@example.com", role="internal", passwordHash="hash", createdAt=datetime.now(timezone.utc))

        # 1. Unauthorized (no auth / customer role)
        with patch("app.api.routes.auth.db") as mock_auth_db:
            mock_auth_db.user.find_unique = AsyncMock(return_value=cust_user)
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                r_unauth = await client.post("/internal/notifications/dead-letters/evt-1/replay")
                r_cust = await client.post(
                    "/internal/notifications/dead-letters/evt-1/replay",
                    headers={"Authorization": f"Bearer {cust_token}"},
                )
        self.assertEqual(r_unauth.status_code, 403)
        self.assertEqual(r_cust.status_code, 403)

        # 2. Not found (404) & Ineligible succeeded event (409)
        succeeded_evt = MagicMock(id="evt-ok", processedAt=datetime.now(timezone.utc), lastError=None, attemptCount=1)
        with patch("app.api.routes.auth.db") as mock_auth_db, \
             patch("app.services.notifications.dispatcher.db") as mock_db:
            mock_auth_db.user.find_unique = AsyncMock(return_value=staff_user)
            mock_db.notificationevent.update_many = AsyncMock(side_effect=[0, 0])
            mock_db.notificationevent.find_unique = AsyncMock(side_effect=[None, succeeded_evt])
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                r_404 = await client.post(
                    "/internal/notifications/dead-letters/missing/replay",
                    headers={"Authorization": f"Bearer {staff_token}"},
                )
                r_409 = await client.post(
                    "/internal/notifications/dead-letters/evt-ok/replay",
                    headers={"Authorization": f"Bearer {staff_token}"},
                )
        self.assertEqual(r_404.status_code, 404)
        self.assertEqual(r_409.status_code, 409)

        # 3. Eligible failed terminal event: resets processedAt, attemptCount, lastError and dispatches
        with patch("app.api.routes.auth.db") as mock_auth_db, \
             patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.process_event", AsyncMock(return_value={"eventId": "evt-term", "deliveriesCount": 1})) as proc_mock:
            mock_auth_db.user.find_unique = AsyncMock(return_value=staff_user)
            mock_db.notificationevent.update_many = AsyncMock(return_value=1)
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                r_ok = await client.post(
                    "/internal/notifications/dead-letters/evt-term/replay",
                    headers={"Authorization": f"Bearer {staff_token}"},
                )

        self.assertEqual(r_ok.status_code, 200)
        self.assertTrue(r_ok.json()["replayed"])
        reset_where = mock_db.notificationevent.update_many.await_args.kwargs["where"]
        self.assertTrue(any(
            clause.get("processedAt") is None and "OR" in clause
            for clause in reset_where["OR"]
        ))
        reset_data = mock_db.notificationevent.update_many.await_args.kwargs["data"]
        self.assertIsNone(reset_data["processedAt"])
        self.assertEqual(reset_data["attemptCount"], 0)
        self.assertIsNone(reset_data["lastError"])
        proc_mock.assert_awaited_once_with("evt-term")

    async def test_process_event_skips_delivery_already_claimed_by_concurrent_worker(self):
        """Item 2 (P1): process_event claims each delivery atomically before sending
        so a concurrent scheduler tick cannot send the same delivery twice."""
        ev = MagicMock(
            id="evt-race-1",
            eventType=EVENT_ORDER_CREATED,
            entityType="order",
            entityId="ord-1",
            payloadJson={"orderNumber": "ORD-1"},
            attemptCount=1,
            processedAt=None,
        )
        deliv = MagicMock(id="del-race-1", channel=CHANNEL_EMAIL, status=STATUS_PENDING)
        rec = ResolvedRecipient(email="c@example.com", user_id="u-1", name="Cust", role="customer", is_internal=False)

        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.resolve_recipients", AsyncMock(return_value=[rec])), \
             patch("app.services.notifications.dispatcher.resolve_channels_for_recipient", AsyncMock(return_value=[CHANNEL_EMAIL])), \
             patch("app.services.notifications.dispatcher.execute_single_delivery", AsyncMock()) as exec_mock:
            mock_db.notificationevent.find_unique = AsyncMock(return_value=ev)
            mock_db.notificationevent.update_many = AsyncMock(return_value=1)
            mock_db.notificationevent.update = AsyncMock()
            mock_db.notification.find_many = AsyncMock(return_value=[])
            mock_db.notification.create = AsyncMock(return_value=MagicMock(id="notif-1"))
            mock_db.notificationdelivery.find_first = AsyncMock(return_value=deliv)
            mock_db.notificationdelivery.update_many = AsyncMock(return_value=0)

            res = await process_event("evt-race-1")

        exec_mock.assert_not_awaited()
        self.assertEqual(res["results"], {})

    async def test_process_event_clears_last_error_on_success(self):
        """Item 4 (P2): succeeding on a later/final attempt clears lastError so
        the event does not stay listed in /dead-letters."""
        ev = MagicMock(
            id="evt-recover-1",
            eventType=EVENT_ORDER_CREATED,
            entityType="order",
            entityId="ord-1",
            payloadJson={"orderNumber": "ORD-1"},
            attemptCount=MAX_EVENT_ATTEMPTS,
            lastError="transient timeout",
            processedAt=None,
        )
        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.resolve_recipients", AsyncMock(return_value=[])):
            mock_db.notificationevent.find_unique = AsyncMock(return_value=ev)
            mock_db.notificationevent.update_many = AsyncMock(return_value=1)
            mock_db.notificationevent.update = AsyncMock()

            await process_event("evt-recover-1")

        update_data = mock_db.notificationevent.update.await_args.kwargs["data"]
        self.assertIsNotNone(update_data["processedAt"])
        self.assertIsNone(update_data["lastError"])
        self.assertIsNone(update_data["nextAttemptAt"])

    async def test_resolve_channels_for_recipient_propagates_db_error(self):
        """DB errors reading NotificationPreference must propagate for retry
        instead of silently falling back to default channels."""
        from app.services.notifications.preferences import resolve_channels_for_recipient

        rec = ResolvedRecipient(email="u@example.com", user_id="u-1", name="User", role="customer", is_internal=False)
        with patch("app.services.notifications.preferences.db") as mock_db:
            mock_db.notificationpreference.find_many = AsyncMock(side_effect=RuntimeError("db down"))
            with self.assertRaises(RuntimeError):
                await resolve_channels_for_recipient(rec, EVENT_ORDER_CREATED)



class _FakeDeliveryTable:
    """notificationdelivery with a where-evaluator for the fields the retry
    worker's claim filters on, so a claim against a row that changed since it
    was loaded behaves like the database would."""

    def __init__(self, rows):
        self.rows = {r.id: r for r in rows}
        self.loaded = [MagicMock(**vars(r)) for r in rows]  # what find_many returned, frozen
        self.updates = []

    @staticmethod
    def _matches(row, where):
        for key, cond in where.items():
            if key == "AND":
                if not all(_FakeDeliveryTable._matches(row, c) for c in cond):
                    return False
            elif key == "OR":
                if not any(_FakeDeliveryTable._matches(row, c) for c in cond):
                    return False
            elif isinstance(cond, dict):
                val = getattr(row, key)
                for op, ref in cond.items():
                    if val is None:
                        return False
                    if op == "lt" and not val < ref:
                        return False
                    if op == "lte" and not val <= ref:
                        return False
                    if op == "gte" and not val >= ref:
                        return False
            elif getattr(row, key) != cond:
                return False
        return True

    async def find_many(self, **kwargs):
        return self.loaded

    async def update_many(self, where=None, data=None):
        row = self.rows.get(where.get("id"))
        if row is None or not self._matches(row, where):
            return 0
        for k, v in data.items():
            setattr(row, k, v)
        return 1

    async def update(self, where=None, data=None):
        self.updates.append((where["id"], data))
        for k, v in data.items():
            setattr(self.rows[where["id"]], k, v)


class TestDeliveryRetryReviewItems543(unittest.IsolatedAsyncioTestCase):
    """#543 re-review items 1 and 3 (2026-12-03)."""

    def _notif(self, *, user_id, email):
        event = MagicMock(id="evt-543", eventType=EVENT_QUOTE_SENT, entityType="quote",
                          entityId="q-543", payloadJson={"quoteId": "q-543"})
        return MagicMock(id="notif-543", eventId="evt-543", event=event, eventType=EVENT_QUOTE_SENT,
                         recipientUserId=user_id, recipientEmail=email)

    async def test_claim_refuses_a_row_another_run_rescheduled_after_it_was_loaded(self):
        """Item 1: two overlapping process-pending runs load the same due row.
        Run A attempts it, fails, and reschedules it (attemptCount 2, next try
        in the future, unlocked) before run B claims. Run B's claim must not
        take it: it would send again at once, ignoring the backoff, and write
        attemptCount 2 again from its stale copy."""
        from types import SimpleNamespace
        from datetime import timedelta

        notif = self._notif(user_id=None, email="cust@example.com")
        row = SimpleNamespace(id="del-543", notificationId=notif.id, channel=CHANNEL_EMAIL,
                              destination="cust@example.com", status=STATUS_PENDING, attemptCount=1,
                              nextAttemptAt=None, lockedAt=None, lockedBy=None, sentAt=None,
                              notification=notif)
        table = _FakeDeliveryTable([row])
        # Run A's outcome, after run B's find_many already returned the row.
        row.attemptCount = 2
        row.nextAttemptAt = datetime.now(timezone.utc) + timedelta(minutes=5)
        row.lastError = "smtp timeout"

        rec = ResolvedRecipient(email="cust@example.com", user_id=None, name="Cust", role="customer", is_internal=False)
        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.resolve_recipients", new_callable=AsyncMock, return_value=[rec]), \
             patch("app.services.notifications.channels.send_email_async", new_callable=AsyncMock, return_value=True) as mock_send:
            mock_db.notificationdelivery = table
            res = await process_pending_deliveries(batch_size=10, worker_id="run-b")

        self.assertEqual(res["attempted"], 0)
        mock_send.assert_not_awaited()
        self.assertEqual(row.attemptCount, 2)
        self.assertEqual(row.status, STATUS_PENDING)
        self.assertIsNone(row.lockedAt)

    async def test_claim_still_takes_a_due_row_and_a_stale_locked_one(self):
        """The tighter claim must not stop ordinary retries: a due row, and a
        row a crashed worker left locked past the 5-minute cutoff."""
        from types import SimpleNamespace
        from datetime import timedelta

        notif = self._notif(user_id=None, email="cust@example.com")
        now = datetime.now(timezone.utc)
        due = SimpleNamespace(id="del-due", notificationId=notif.id, channel=CHANNEL_EMAIL,
                              destination="cust@example.com", status=STATUS_PENDING, attemptCount=1,
                              nextAttemptAt=now - timedelta(seconds=1), lockedAt=None, lockedBy=None,
                              sentAt=None, notification=notif)
        stale = SimpleNamespace(id="del-stale", notificationId=notif.id, channel=CHANNEL_EMAIL,
                                destination="cust@example.com", status=STATUS_PENDING, attemptCount=2,
                                nextAttemptAt=None, lockedAt=now - timedelta(minutes=10), lockedBy="crashed",
                                sentAt=None, notification=notif)
        table = _FakeDeliveryTable([due, stale])
        rec = ResolvedRecipient(email="cust@example.com", user_id=None, name="Cust", role="customer", is_internal=False)
        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.resolve_recipients", new_callable=AsyncMock, return_value=[rec]), \
             patch("app.services.notifications.channels.send_email_async", new_callable=AsyncMock, return_value=True):
            mock_db.notificationdelivery = table
            res = await process_pending_deliveries(batch_size=10, worker_id="run-c")

        self.assertEqual(res["attempted"], 2)
        self.assertEqual(res["results"], {"del-due": STATUS_SENT, "del-stale": STATUS_SENT})

    async def test_retry_of_an_email_only_quote_notification_survives_a_changed_customer_email(self):
        """Item 3: the quote went to old@example.com; the customer's email has
        since changed to new@example.com. The retry must go to the delivery's
        stored destination, not fail to match and dead-letter."""
        notif = self._notif(user_id=None, email="old@example.com")
        delivery = MagicMock(id="del-543", notificationId=notif.id, channel=CHANNEL_EMAIL,
                             destination="old@example.com", attemptCount=1, notification=notif)
        now_rec = ResolvedRecipient(email="new@example.com", user_id=None, name="Asha", role="customer", is_internal=False)

        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.resolve_recipients", new_callable=AsyncMock, return_value=[now_rec]), \
             patch("app.services.notifications.channels.send_email_async", new_callable=AsyncMock, return_value=True) as mock_send:
            mock_db.notificationdelivery.find_many = AsyncMock(return_value=[delivery])
            mock_db.notificationdelivery.update_many = AsyncMock(return_value=1)
            mock_db.notificationdelivery.update = AsyncMock()
            res = await process_pending_deliveries(batch_size=10, worker_id="w-543")

        self.assertEqual(res["results"]["del-543"], STATUS_SENT)
        self.assertEqual(mock_send.call_args.kwargs["to"], "old@example.com")
        self.assertIn("Asha", mock_send.call_args.kwargs["body"])

    async def test_changed_email_fallback_never_picks_a_staff_recipient_or_guesses_between_customers(self):
        from app.services.notifications.dispatcher import _match_notification_recipient

        notif = self._notif(user_id=None, email="old@example.com")
        staff = ResolvedRecipient(email="ops@fracktal.in", user_id="staff-1", name="Ops", role="internal", is_internal=True)
        a = ResolvedRecipient(email="a@example.com", user_id=None, name="A", role="customer", is_internal=False)
        b = ResolvedRecipient(email="b@example.com", user_id=None, name="B", role="customer", is_internal=False)
        self.assertIsNone(_match_notification_recipient(notif, [staff]))
        self.assertIsNone(_match_notification_recipient(notif, [staff, a, b]))
        matched = _match_notification_recipient(notif, [staff, a])
        self.assertEqual((matched.name, matched.email, matched.is_internal), ("A", "old@example.com", False))
        # A notification addressed to an account still needs that account.
        self.assertIsNone(_match_notification_recipient(self._notif(user_id="u-1", email="old@example.com"), [a]))


class TestDeliveryFailurePathDbIsolation543(unittest.IsolatedAsyncioTestCase):
    """#543 item 2: DB write failures on delivery failure/pre-send/post-send paths
    must be contained per delivery without aborting the batch, fabricating
    success/dead-letter states, or leaving rows unrecoverable."""

    def _make_delivery(self, did, *, event_id="evt-543-2", attempt_count=1, with_event=True):
        from types import SimpleNamespace

        event = (
            SimpleNamespace(
                id=event_id,
                eventType=EVENT_QUOTE_SENT,
                entityType="quote",
                entityId="q-543-2",
                payloadJson={"quoteId": "q-543-2", "total": 100.0},
            )
            if with_event
            else None
        )
        notif = SimpleNamespace(
            id=f"notif-{did}",
            eventId=event_id if with_event else None,
            event=event,
            eventType=EVENT_QUOTE_SENT,
            recipientUserId=None,
            recipientEmail=f"{did}@example.com",
        )
        return SimpleNamespace(
            id=did,
            notificationId=notif.id,
            channel=CHANNEL_EMAIL,
            destination=f"{did}@example.com",
            status=STATUS_PENDING,
            attemptCount=attempt_count,
            nextAttemptAt=None,
            lockedAt=None,
            lockedBy=None,
            sentAt=None,
            lastError=None,
            notification=notif,
        )

    async def test_pre_send_processing_db_error_skips_send_and_batch_continues(self):
        from prisma.errors import PrismaError

        d_fail = self._make_delivery("del-pre-fail")
        d_ok = self._make_delivery("del-ok")
        rec_fail = ResolvedRecipient(email="del-pre-fail@example.com", user_id=None, name="A", role="customer", is_internal=False)
        rec_ok = ResolvedRecipient(email="del-ok@example.com", user_id=None, name="B", role="customer", is_internal=False)

        async def update_side_effect(*, where, data):
            if where["id"] == "del-pre-fail" and data.get("status") == "processing":
                raise PrismaError("db write failed on processing")
            return MagicMock()

        from app.services.notifications import dispatcher as dispatcher_mod

        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.resolve_recipients", new_callable=AsyncMock, return_value=[rec_fail, rec_ok]), \
             patch("app.services.notifications.channels.send_email_async", new_callable=AsyncMock, return_value=True) as mock_send, \
             patch.object(dispatcher_mod.logger, "exception", wraps=dispatcher_mod.logger.exception) as log_exc:
            mock_db.notificationdelivery.find_many = AsyncMock(return_value=[d_fail, d_ok])
            mock_db.notificationdelivery.update_many = AsyncMock(return_value=1)
            mock_db.notificationdelivery.update = AsyncMock(side_effect=update_side_effect)

            res = await process_pending_deliveries(batch_size=10, worker_id="w-pre")

        self.assertEqual(res["attempted"], 2)
        self.assertEqual(res["results"]["del-pre-fail"], STATUS_FAILED)
        self.assertEqual(res["results"]["del-ok"], STATUS_SENT)
        # Only del-ok was sent; del-pre-fail was never sent when mark_processing failed.
        mock_send.assert_awaited_once()
        self.assertEqual(mock_send.call_args.kwargs["to"], "del-ok@example.com")
        self.assertTrue(any("del-pre-fail" in str(c.args[0]) and "mark_processing" in str(c.args[0]) for c in log_exc.call_args_list))

    async def test_failure_state_db_error_continues_batch_and_recovers_after_stale_lock_cutoff(self):
        from datetime import timedelta
        from prisma.errors import PrismaError
        from types import SimpleNamespace

        d_fail = self._make_delivery("del-fail-db", attempt_count=1)
        d_ok = self._make_delivery("del-ok-2", attempt_count=0)
        rec_fail = ResolvedRecipient(email="del-fail-db@example.com", user_id=None, name="A", role="customer", is_internal=False)
        rec_ok = ResolvedRecipient(email="del-ok-2@example.com", user_id=None, name="B", role="customer", is_internal=False)

        class _QueryAwareFakeTable(_FakeDeliveryTable):
            def __init__(self, rows):
                super().__init__(rows)
                self.fail_failure_persist = False

            async def find_many(self, where=None, **kwargs):
                matched = [r for r in self.rows.values() if _FakeDeliveryTable._matches(r, where or {})]
                return [SimpleNamespace(**vars(r)) for r in matched]

            async def update(self, where=None, data=None):
                if (
                    self.fail_failure_persist
                    and where["id"] == "del-fail-db"
                    and data.get("status") in (STATUS_PENDING, STATUS_DEAD_LETTER)
                ):
                    raise PrismaError("db lost writing failure state")
                await super().update(where=where, data=data)

        table = _QueryAwareFakeTable([d_fail, d_ok])
        table.fail_failure_persist = True

        async def send_side_effect(*, to, **kwargs):
            if to == "del-fail-db@example.com":
                raise ConnectionError("smtp down")
            return True

        from app.services.notifications import dispatcher as dispatcher_mod

        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.resolve_recipients", new_callable=AsyncMock, return_value=[rec_fail, rec_ok]), \
             patch("app.services.notifications.channels.send_email_async", new_callable=AsyncMock, side_effect=send_side_effect), \
             patch.object(dispatcher_mod.logger, "exception", wraps=dispatcher_mod.logger.exception) as log_exc:
            mock_db.notificationdelivery = table
            res1 = await process_pending_deliveries(batch_size=10, worker_id="w-1")

        self.assertEqual(res1["attempted"], 2)
        self.assertEqual(res1["results"]["del-fail-db"], STATUS_FAILED)
        self.assertEqual(res1["results"]["del-ok-2"], STATUS_SENT)
        self.assertEqual(d_fail.status, "processing")
        self.assertIsNotNone(d_fail.lockedAt)
        self.assertEqual(d_fail.attemptCount, 1)
        self.assertTrue(any("del-fail-db" in str(c.args[0]) and "persist_failure_state" in str(c.args[0]) for c in log_exc.call_args_list))

        # Before the 5-minute stale-lock cutoff, another worker must NOT claim or tight-loop retry it.
        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.resolve_recipients", new_callable=AsyncMock, return_value=[rec_fail, rec_ok]), \
             patch("app.services.notifications.channels.send_email_async", new_callable=AsyncMock, return_value=True) as mock_send_early:
            mock_db.notificationdelivery = table
            res_early = await process_pending_deliveries(batch_size=10, worker_id="w-early")
        self.assertEqual(res_early["attempted"], 0)
        mock_send_early.assert_not_awaited()

        # Once DB recovers and the 5-minute stale-lock window passes, the row is recovered and sent.
        table.fail_failure_persist = False
        d_fail.lockedAt = datetime.now(timezone.utc) - timedelta(minutes=6)
        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.resolve_recipients", new_callable=AsyncMock, return_value=[rec_fail, rec_ok]), \
             patch("app.services.notifications.channels.send_email_async", new_callable=AsyncMock, return_value=True):
            mock_db.notificationdelivery = table
            res2 = await process_pending_deliveries(batch_size=10, worker_id="w-recover")

        self.assertEqual(res2["attempted"], 1)
        self.assertEqual(res2["results"]["del-fail-db"], STATUS_SENT)
        self.assertEqual(d_fail.status, STATUS_SENT)
        self.assertIsNone(d_fail.lockedAt)
        self.assertIsNotNone(d_fail.sentAt)

    async def test_retry_later_and_dead_letter_db_errors_do_not_abort_batch(self):
        from prisma.errors import PrismaError

        d_retry_db = self._make_delivery("del-retry-db", attempt_count=1, with_event=True)
        d_dl_db = self._make_delivery("del-dl-db", attempt_count=1, with_event=False)
        d_ok = self._make_delivery("del-after-helpers", attempt_count=0, with_event=True)
        rec_ok = ResolvedRecipient(email="del-after-helpers@example.com", user_id=None, name="C", role="customer", is_internal=False)

        async def resolve_side_effect(event_type, entity_type, entity_id, payload):
            # First call (del-retry-db) fails lookup -> enters _retry_later_or_dead_letter.
            # Second call (del-after-helpers) succeeds (del-dl-db skips lookup due to missing event).
            if not getattr(resolve_side_effect, "called", False):
                resolve_side_effect.called = True
                raise PrismaError("lookup failed")
            return [rec_ok]

        async def update_side_effect(*, where, data):
            if where["id"] in ("del-retry-db", "del-dl-db"):
                raise PrismaError("db write failed in helper")
            return MagicMock()

        from app.services.notifications import dispatcher as dispatcher_mod

        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.resolve_recipients", new_callable=AsyncMock, side_effect=resolve_side_effect), \
             patch("app.services.notifications.channels.send_email_async", new_callable=AsyncMock, return_value=True), \
             patch.object(dispatcher_mod.logger, "exception", wraps=dispatcher_mod.logger.exception) as log_exc:
            mock_db.notificationdelivery.find_many = AsyncMock(return_value=[d_retry_db, d_dl_db, d_ok])
            mock_db.notificationdelivery.update_many = AsyncMock(return_value=1)
            mock_db.notificationdelivery.update = AsyncMock(side_effect=update_side_effect)

            res = await process_pending_deliveries(batch_size=10, worker_id="w-helpers")

        self.assertEqual(res["attempted"], 3)
        self.assertEqual(res["results"]["del-retry-db"], STATUS_FAILED)
        self.assertEqual(res["results"]["del-dl-db"], STATUS_FAILED)
        self.assertEqual(res["results"]["del-after-helpers"], STATUS_SENT)
        self.assertTrue(any("schedule_retry" in str(c.args[0]) and "del-retry-db" in str(c.args[0]) for c in log_exc.call_args_list))
        self.assertTrue(any("dead_letter_delivery" in str(c.args[0]) and "del-dl-db" in str(c.args[0]) for c in log_exc.call_args_list))

    async def test_post_send_db_confirmation_error_does_not_overwrite_as_send_failure(self):
        from prisma.errors import PrismaError

        d_confirm_fail = self._make_delivery("del-confirm-fail")
        d_ok = self._make_delivery("del-ok-after-confirm")
        rec1 = ResolvedRecipient(email="del-confirm-fail@example.com", user_id=None, name="A", role="customer", is_internal=False)
        rec2 = ResolvedRecipient(email="del-ok-after-confirm@example.com", user_id=None, name="B", role="customer", is_internal=False)

        async def update_side_effect(*, where, data):
            if where["id"] == "del-confirm-fail" and data.get("status") == STATUS_SENT:
                raise PrismaError("db lost after smtp accept")
            return MagicMock()

        from app.services.notifications import dispatcher as dispatcher_mod

        with patch("app.services.notifications.dispatcher.db") as mock_db, \
             patch("app.services.notifications.dispatcher.resolve_recipients", new_callable=AsyncMock, return_value=[rec1, rec2]), \
             patch("app.services.notifications.channels.send_email_async", new_callable=AsyncMock, return_value=True), \
             patch.object(dispatcher_mod.logger, "exception", wraps=dispatcher_mod.logger.exception) as log_exc:
            mock_db.notificationdelivery.find_many = AsyncMock(return_value=[d_confirm_fail, d_ok])
            mock_db.notificationdelivery.update_many = AsyncMock(return_value=1)
            mock_db.notificationdelivery.update = AsyncMock(side_effect=update_side_effect)

            res = await process_pending_deliveries(batch_size=10, worker_id="w-confirm")

        self.assertEqual(res["attempted"], 2)
        self.assertEqual(res["results"]["del-confirm-fail"], STATUS_FAILED)
        self.assertEqual(res["results"]["del-ok-after-confirm"], STATUS_SENT)
        # Must NOT have attempted a second failure-path update with attemptCount incremented.
        fail_updates = [
            c.kwargs["data"]
            for c in mock_db.notificationdelivery.update.call_args_list
            if c.kwargs["where"]["id"] == "del-confirm-fail"
        ]
        self.assertEqual([d["status"] for d in fail_updates], ["processing", STATUS_SENT])
        self.assertTrue(any("persist_delivery_result" in str(c.args[0]) and "at-least-once" in str(c.args[0]) for c in log_exc.call_args_list))


class TestNotificationSchemaAndMigration(unittest.TestCase):
    """Static guards for notification FK delete policies and event/recipient uniqueness."""

    def test_schema_and_migration_constraints(self):
        from pathlib import Path

        backend_dir = Path(__file__).resolve().parent
        schema_text = (backend_dir / "prisma" / "schema.prisma").read_text(encoding="utf-8")
        migration_text = (
            backend_dir
            / "prisma"
            / "migrations"
            / "20261203120000_durable_notifications"
            / "migration.sql"
        ).read_text(encoding="utf-8")

        # Schema relations and uniqueness
        self.assertIn(
            'event           NotificationEvent?     @relation(fields: [eventId], references: [id], onDelete: SetNull)',
            schema_text,
        )
        self.assertIn(
            'user            User?                  @relation(fields: [recipientUserId], references: [id], onDelete: Restrict)',
            schema_text,
        )
        self.assertIn(
            'user      User     @relation(fields: [userId], references: [id], onDelete: Restrict)',
            schema_text,
        )
        self.assertIn('@@unique([eventId, recipientUserId])', schema_text)
        self.assertIn('@@index([eventId])', schema_text)

        # Migration SQL FK actions and indexes
        self.assertIn(
            'ALTER TABLE "notifications" ADD CONSTRAINT "notifications_eventId_fkey" '
            'FOREIGN KEY ("eventId") REFERENCES "notification_events"("id") ON DELETE SET NULL ON UPDATE CASCADE;',
            migration_text,
        )
        self.assertIn(
            'ALTER TABLE "notifications" ADD CONSTRAINT "notifications_recipientUserId_fkey" '
            'FOREIGN KEY ("recipientUserId") REFERENCES "users"("id") ON DELETE RESTRICT ON UPDATE CASCADE;',
            migration_text,
        )
        self.assertIn(
            'ALTER TABLE "notification_preferences" ADD CONSTRAINT "notification_preferences_userId_fkey" '
            'FOREIGN KEY ("userId") REFERENCES "users"("id") ON DELETE RESTRICT ON UPDATE CASCADE;',
            migration_text,
        )
        self.assertIn(
            'CREATE UNIQUE INDEX "notifications_eventId_recipientUserId_key" '
            'ON "notifications"("eventId", "recipientUserId");',
            migration_text,
        )
        self.assertIn(
            'CREATE INDEX "notifications_eventId_idx" ON "notifications"("eventId");',
            migration_text,
        )
        # Ensure neither user FK regresses to CASCADE
        self.assertNotIn(
            'notifications_recipientUserId_fkey" FOREIGN KEY ("recipientUserId") REFERENCES "users"("id") ON DELETE CASCADE',
            migration_text,
        )
        self.assertNotIn(
            'notification_preferences_userId_fkey" FOREIGN KEY ("userId") REFERENCES "users"("id") ON DELETE CASCADE',
            migration_text,
        )


if __name__ == "__main__":
    unittest.main()
