"""
templates.py — Notification content rendering and email subject/body generation.
Issue #307: Durable Notification Workflow
"""

import os
from typing import Any, Dict, Optional

from app.services.notifications.constants import (
    CATEGORY_ORDER,
    CATEGORY_PAYMENT,
    CATEGORY_PRODUCTION,
    CATEGORY_PROJECT,
    CATEGORY_QUOTE,
    CATEGORY_REVIEW,
    CATEGORY_SYSTEM,
    EVENT_DFM_FAILED,
    EVENT_DFM_MANUAL_REVIEW,
    EVENT_MANUAL_REVIEW_REQUIRED,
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
    EVENT_QUOTE_CREATED,
    EVENT_QUOTE_REJECTED,
    EVENT_QUOTE_SENT,
    EVENT_SLICER_FAILED,
    EVENT_SLICER_MANUAL_REVIEW,
)
from app.services.notifications.recipients import ResolvedRecipient


def get_frontend_url() -> str:
    return os.environ.get("FRONTEND_URL", "http://localhost:5173").rstrip("/")


def render_notification(
    event_type: str,
    payload: Dict[str, Any],
    recipient: ResolvedRecipient,
) -> Dict[str, Any]:
    """
    Renders typed notification metadata:
    - category
    - title
    - body
    - subject
    - action_url
    - is_customer_facing
    Strict separation between customer-facing templates and internal staff templates.
    """
    base_url = get_frontend_url()
    name = recipient.name or "there"

    # =========================================================================
    # INTERNAL TEMPLATES
    # =========================================================================
    if recipient.is_internal:
        if event_type == EVENT_ORDER_CREATED:
            order_num = payload.get("orderNumber", "Unknown")
            order_id = payload.get("orderId", "")
            total = payload.get("total", 0.0)
            return {
                "category": CATEGORY_ORDER,
                "title": f"New Order Placed: {order_num}",
                "subject": f"[Internal] New Order {order_num} (Rs.{total:,.2f})",
                "body": f"Order {order_num} was placed by {payload.get('customerName') or 'a customer'}. Total: Rs.{total:,.2f}.",
                "action_url": f"{base_url}/internal/orders/{order_id}" if order_id else f"{base_url}/internal/orders",
                "is_customer_facing": False,
            }

        elif event_type == EVENT_ORDER_SUBMITTED_FOR_REVIEW:
            order_num = payload.get("orderNumber", "Unknown")
            order_id = payload.get("orderId", "")
            return {
                "category": CATEGORY_REVIEW,
                "title": f"Manual Review Required: Order {order_num}",
                "subject": f"[Internal Review] Order {order_num} submitted for engineer review",
                "body": f"Order {order_num} contains unpriced or complex parts submitted for staff quotation.",
                "action_url": f"{base_url}/internal/orders/{order_id}" if order_id else f"{base_url}/internal/orders",
                "is_customer_facing": False,
            }

        elif event_type == EVENT_PAYMENT_FAILED:
            order_num = payload.get("orderNumber", "Unknown")
            order_id = payload.get("orderId", "")
            reason = payload.get("reason", "Payment authorization failed")
            return {
                "category": CATEGORY_PAYMENT,
                "title": f"Payment Failure Alert: Order {order_num}",
                "subject": f"[Internal Alert] Payment Failed for Order {order_num}",
                "body": f"Payment attempt failed for order {order_num}. Reason: {reason}.",
                "action_url": f"{base_url}/internal/orders/{order_id}" if order_id else f"{base_url}/internal/orders",
                "is_customer_facing": False,
            }

        elif event_type == EVENT_QUOTE_ACCEPTED:
            quote_id = payload.get("quoteId", "")
            order_id = payload.get("orderId", "")
            return {
                "category": CATEGORY_QUOTE,
                "title": f"Quote Accepted: {quote_id}",
                "subject": f"[Internal] Customer accepted quote {quote_id}",
                "body": f"Quote {quote_id} has been accepted by the customer.",
                "action_url": f"{base_url}/internal/orders/{order_id}" if order_id else f"{base_url}/internal/quotes",
                "is_customer_facing": False,
            }

        elif event_type == EVENT_PROJECT_HELP_REQUESTED:
            project_id = payload.get("projectId", "")
            project_name = payload.get("projectName", "Untitled Project")
            return {
                "category": CATEGORY_PROJECT,
                "title": f"New Engineering Help Request: {project_name}",
                "subject": f"[Internal Lead] Help requested on Project '{project_name}'",
                "body": f"A customer requested engineering assistance for project '{project_name}' (ID: {project_id}).",
                "action_url": f"{base_url}/internal/projects/{project_id}" if project_id else f"{base_url}/internal/projects",
                "is_customer_facing": False,
            }

        elif event_type == EVENT_PRODUCTION_HANDOFF_SENT:
            order_num = payload.get("orderNumber", "Unknown")
            order_id = payload.get("orderId", "")
            by_user = payload.get("by", "Staff")
            return {
                "category": CATEGORY_PRODUCTION,
                "title": f"Order {order_num} Sent to Production",
                "subject": f"[Production] Order {order_num} handed off to production",
                "body": f"Order {order_num} was sent to production by {by_user}.",
                "action_url": f"{base_url}/internal/orders/{order_id}" if order_id else f"{base_url}/internal/orders",
                "is_customer_facing": False,
            }

        elif event_type == EVENT_PRODUCTION_HANDOFF_FAILED:
            order_num = payload.get("orderNumber", "Unknown")
            order_id = payload.get("orderId", "")
            error_msg = payload.get("error", "Production dispatch error")
            return {
                "category": CATEGORY_PRODUCTION,
                "title": f"Production Handoff Failure: Order {order_num}",
                "subject": f"[Internal Alert] Production handoff failed for Order {order_num}",
                "body": f"Production handoff failed for order {order_num}. Details: {error_msg}.",
                "action_url": f"{base_url}/internal/orders/{order_id}" if order_id else f"{base_url}/internal/orders",
                "is_customer_facing": False,
            }

        elif event_type in (EVENT_MANUAL_REVIEW_REQUIRED, EVENT_DFM_MANUAL_REVIEW, EVENT_DFM_FAILED):
            entity_id = payload.get("entityId", "")
            reason = payload.get("reason", "DFM / manufacturability threshold review")
            return {
                "category": CATEGORY_REVIEW,
                "title": "DFM / Geometry Review Required",
                "subject": "[Internal] Part routed to manual review",
                "body": f"A part has been routed to engineering manual review: {reason}.",
                "action_url": f"{base_url}/internal/orders",
                "is_customer_facing": False,
            }

        elif event_type in (EVENT_SLICER_FAILED, EVENT_SLICER_MANUAL_REVIEW):
            error_msg = payload.get("error", "Slicer pre-gate complexity limit")
            return {
                "category": CATEGORY_SYSTEM,
                "title": "Slicer Service Alert",
                "subject": "[Internal Alert] Slicer service complexity routing",
                "body": f"Slicer processing triggered manual routing or failure: {error_msg}.",
                "action_url": f"{base_url}/internal/orders",
                "is_customer_facing": False,
            }

        # Internal Fallback
        return {
            "category": CATEGORY_SYSTEM,
            "title": f"System Event: {event_type}",
            "subject": f"[Internal] System Event: {event_type}",
            "body": f"Event {event_type} processed.",
            "action_url": f"{base_url}/internal/dashboard",
            "is_customer_facing": False,
        }

    # =========================================================================
    # CUSTOMER-FACING TEMPLATES
    # =========================================================================
    if event_type == EVENT_ORDER_CREATED:
        order_num = payload.get("orderNumber", "")
        order_id = payload.get("orderId", "")
        subtotal = payload.get("subtotal", 0.0)
        tax = payload.get("tax", 0.0)
        shipping = payload.get("shipping", 0.0)
        total = payload.get("total", 0.0)
        method = payload.get("deliveryMethod", "standard")
        action_url = f"{base_url}/order/{order_id}"

        body = (
            f"Hi {name},\n\n"
            f"Your order {order_num} has been placed.\n\n"
            f"Subtotal: Rs.{subtotal:.2f}\n"
            f"Tax: Rs.{tax:.2f}\n"
            f"Delivery: Rs.{shipping:.2f}\n"
            f"Total: Rs.{total:.2f}\n\n"
            f"Delivery method: {method}\n\n"
            f"Track your order here: {action_url}\n\n"
            "— Fracktal Works"
        )
        return {
            "category": CATEGORY_ORDER,
            "title": f"Order Confirmed — {order_num}",
            "subject": f"Order confirmed — {order_num}",
            "body": body,
            "action_url": action_url,
            "is_customer_facing": True,
        }

    elif event_type == EVENT_ORDER_SUBMITTED_FOR_REVIEW:
        order_num = payload.get("orderNumber", "")
        order_id = payload.get("orderId", "")
        part_count = payload.get("partCount", 1)
        action_url = f"{base_url}/order/{order_id}"

        body = (
            f"Hi {name},\n\n"
            f"We've received your {part_count} part{'s' if part_count != 1 else ''} "
            f"for review (reference {order_num}).\n\n"
            "Each part is checked by hand and you will get one quote, usually "
            "within 1 business day. Nothing is charged now; you pay only after "
            "you accept the quote.\n\n"
            f"Follow your submission here: {action_url}\n\n"
            "— Fracktal Works"
        )
        return {
            "category": CATEGORY_ORDER,
            "title": f"Received for Review — {order_num}",
            "subject": f"Received for review — {order_num}",
            "body": body,
            "action_url": action_url,
            "is_customer_facing": True,
        }

    elif event_type == EVENT_PAYMENT_SUCCEEDED:
        order_num = payload.get("orderNumber", "")
        order_id = payload.get("orderId", "")
        amount = payload.get("amount", 0.0)
        action_url = f"{base_url}/order/{order_id}"

        body = (
            f"Hi {name},\n\n"
            f"We have received your payment of Rs.{amount:.2f} for order {order_num}.\n\n"
            "Your order is now confirmed and moving to manufacturing.\n\n"
            f"View order details: {action_url}\n\n"
            "— Fracktal Works"
        )
        return {
            "category": CATEGORY_PAYMENT,
            "title": f"Payment Received — Order {order_num}",
            "subject": f"Payment Receipt — Order {order_num}",
            "body": body,
            "action_url": action_url,
            "is_customer_facing": True,
        }

    elif event_type == EVENT_PAYMENT_FAILED:
        order_num = payload.get("orderNumber", "")
        order_id = payload.get("orderId", "")
        action_url = f"{base_url}/order/{order_id}"

        body = (
            f"Hi {name},\n\n"
            f"We were unable to process your payment for order {order_num}.\n\n"
            "No amount was charged. Please check your payment details or try another payment method.\n\n"
            f"Retry payment here: {action_url}\n\n"
            "— Fracktal Works"
        )
        return {
            "category": CATEGORY_PAYMENT,
            "title": f"Payment Incomplete — Order {order_num}",
            "subject": f"Payment Unsuccessful — Order {order_num}",
            "body": body,
            "action_url": action_url,
            "is_customer_facing": True,
        }

    elif event_type == EVENT_QUOTE_SENT:
        quote_target = payload.get("quoteGroupId") or payload.get("quoteId", "")
        total = payload.get("total", 0.0)
        price_text = payload.get("priceText") or f"Rs.{total:.2f}"
        action_url = f"{base_url}/quote/{quote_target}"

        body = (
            f"Hi {name},\n\n"
            f"A new quote is ready for you: {price_text}.\n\n"
            f"View and review your quote here: {action_url}\n\n"
            "— Fracktal Works"
        )
        return {
            "category": CATEGORY_QUOTE,
            "title": "Your Quote is Ready",
            "subject": "Your Fracktal Works quote is ready",
            "body": body,
            "action_url": action_url,
            "is_customer_facing": True,
        }

    elif event_type == EVENT_QUOTE_ACCEPTED:
        quote_target = payload.get("quoteGroupId") or payload.get("quoteId", "")
        action_url = f"{base_url}/quote/{quote_target}"

        body = (
            f"Hi {name},\n\n"
            f"Thank you for accepting quote {quote_target}. Your order is being prepared for fulfillment.\n\n"
            f"View details: {action_url}\n\n"
            "— Fracktal Works"
        )
        return {
            "category": CATEGORY_QUOTE,
            "title": "Quote Accepted",
            "subject": "Quote Accepted — Fracktal Works",
            "body": body,
            "action_url": action_url,
            "is_customer_facing": True,
        }

    elif event_type == EVENT_QUOTE_REJECTED:
        quote_target = payload.get("quoteGroupId") or payload.get("quoteId", "")
        action_url = f"{base_url}/quote/{quote_target}"

        body = (
            f"Hi {name},\n\n"
            f"We noted that quote {quote_target} was declined. If you would like to adjust specifications or request an alternative configuration, our team is happy to help.\n\n"
            f"View quote: {action_url}\n\n"
            "— Fracktal Works"
        )
        return {
            "category": CATEGORY_QUOTE,
            "title": "Quote Declined",
            "subject": "Quote Declined — Fracktal Works",
            "body": body,
            "action_url": action_url,
            "is_customer_facing": True,
        }

    elif event_type == EVENT_ORDER_SHIPPED:
        order_num = payload.get("orderNumber", "")
        order_id = payload.get("orderId", "")
        tracking_number = payload.get("trackingNumber")
        tracking_url = payload.get("trackingUrl")
        action_url = f"{base_url}/order/{order_id}"

        tracking_info = ""
        if tracking_number:
            tracking_info = f"\nTracking number: {tracking_number}"
        if tracking_url:
            tracking_info += f"\nCarrier tracking link: {tracking_url}"

        body = (
            f"Hi {name},\n\n"
            f"Good news! Your order {order_num} has been shipped.{tracking_info}\n\n"
            f"Track your order here: {action_url}\n\n"
            "— Fracktal Works"
        )
        return {
            "category": CATEGORY_ORDER,
            "title": f"Order {order_num} Shipped",
            "subject": f"Your order {order_num} has shipped",
            "body": body,
            "action_url": action_url,
            "is_customer_facing": True,
        }

    elif event_type == EVENT_ORDER_DELIVERED:
        order_num = payload.get("orderNumber", "")
        order_id = payload.get("orderId", "")
        action_url = f"{base_url}/order/{order_id}"

        body = (
            f"Hi {name},\n\n"
            f"Your order {order_num} has been delivered. We hope you love your parts!\n\n"
            f"Order details: {action_url}\n\n"
            "— Fracktal Works"
        )
        return {
            "category": CATEGORY_ORDER,
            "title": f"Order {order_num} Delivered",
            "subject": f"Your order {order_num} has been delivered",
            "body": body,
            "action_url": action_url,
            "is_customer_facing": True,
        }

    elif event_type == EVENT_ORDER_CANCELLED:
        order_num = payload.get("orderNumber", "")
        order_id = payload.get("orderId", "")
        action_url = f"{base_url}/order/{order_id}"
        unprintable_items = payload.get("unprintableItems") or []
        note = payload.get("note")
        is_paid = payload.get("isPaid")

        if unprintable_items:
            notes_formatted = "\n\n".join(
                f"• {it.get('fileName') or 'Part'}:\n  Engineer Feedback: {it.get('note') or 'Did not meet manufacturing specifications.'}"
                for it in unprintable_items
            )
            if is_paid is None:
                payment_clause = "your order has been cancelled. Our team will contact you about any payment you made."
            elif is_paid:
                payment_clause = "your order has been cancelled and a full refund will be processed to your original payment method."
            else:
                payment_clause = "your order has been cancelled and you will not be charged."
            subject = f"Order Cancelled — {order_num} (Manufacturing Feasibility Review)"
            body = (
                f"Hi {name},\n\n"
                f"Thank you for your order ({order_num}) with Fracktal Works.\n\n"
                "During our engineering review, our technical team determined that one or more parts "
                "in your order cannot be manufactured reliably as currently designed:\n\n"
                f"{notes_formatted}\n\n"
                "How to fix your CAD model:\n"
                "• Wall Thickness: Ensure all walls meet the minimum recommended thickness for your chosen manufacturing process and material.\n"
                "• Watertight Geometry: Verify that your 3D mesh is fully manifold (watertight) with no holes, inverted normals, or self-intersecting faces.\n"
                "• Fragile Features: Thicken or support thin pins, tall delicate posts, or steep unsupported overhangs before exporting.\n\n"
                f"Because these parts cannot be produced to our quality standards, {payment_clause}\n\n"
                "Next Steps & Fixes:\n"
                "You can view your full order and engineer review notes here:\n"
                f"{action_url}\n\n"
                "— Fracktal Works"
            )
        else:
            general_note = f"\n\nReason: {note}" if note else ""
            subject = f"Order Cancelled — {order_num}"
            body = (
                f"Hi {name},\n\n"
                f"Your order {order_num} has been cancelled.{general_note}\n\n"
                f"Order details: {action_url}\n\n"
                "— Fracktal Works"
            )

        return {
            "category": CATEGORY_ORDER,
            "title": f"Order {order_num} Cancelled",
            "subject": subject,
            "body": body,
            "action_url": action_url,
            "is_customer_facing": True,
        }

    elif event_type == EVENT_ORDER_REFUNDED:
        order_num = payload.get("orderNumber", "")
        order_id = payload.get("orderId", "")
        amount = payload.get("refundAmount") or payload.get("total", 0.0)
        action_url = f"{base_url}/order/{order_id}"

        body = (
            f"Hi {name},\n\n"
            f"A refund of Rs.{amount:.2f} for order {order_num} has been processed.\n\n"
            f"Order details: {action_url}\n\n"
            "— Fracktal Works"
        )
        return {
            "category": CATEGORY_ORDER,
            "title": f"Refund Processed — {order_num}",
            "subject": f"Refund Processed — Order {order_num}",
            "body": body,
            "action_url": action_url,
            "is_customer_facing": True,
        }

    elif event_type == EVENT_ORDER_STATUS_CHANGED:
        order_num = payload.get("orderNumber", "")
        order_id = payload.get("orderId", "")
        new_status = payload.get("newStatus", "").replace("_", " ").title()
        action_url = f"{base_url}/order/{order_id}"

        body = (
            f"Hi {name},\n\n"
            f"The status of your order {order_num} has been updated to: {new_status}.\n\n"
            f"Track your order here: {action_url}\n\n"
            "— Fracktal Works"
        )
        return {
            "category": CATEGORY_ORDER,
            "title": f"Order Update — {order_num}",
            "subject": f"Order Update — {order_num} is now {new_status}",
            "body": body,
            "action_url": action_url,
            "is_customer_facing": True,
        }

    elif event_type == EVENT_PROJECT_HELP_REQUESTED:
        project_id = payload.get("projectId", "")
        project_name = payload.get("projectName", "your project")
        action_url = f"{base_url}/project/{project_id}"

        body = (
            f"Hi {name},\n\n"
            f"We've received your request for engineering assistance on '{project_name}'.\n\n"
            "Our application engineering team is reviewing your 3D model and printability requirements.\n"
            "Expected turnaround: within 1 business day.\n\n"
            f"View your project status here: {action_url}\n\n"
            "— Fracktal Works"
        )
        return {
            "category": CATEGORY_PROJECT,
            "title": "Help Request Received",
            "subject": "We're reviewing your part — Fracktal Works",
            "body": body,
            "action_url": action_url,
            "is_customer_facing": True,
        }

    elif event_type == EVENT_MANUAL_REVIEW_REQUIRED:
        action_url = f"{base_url}/orders"
        body = (
            f"Hi {name},\n\n"
            "Your part has been routed for manual engineering review to ensure optimal manufacturing quality.\n"
            "Our team will finalize specifications within 1 business day.\n\n"
            "— Fracktal Works"
        )
        return {
            "category": CATEGORY_REVIEW,
            "title": "Part Under Engineering Review",
            "subject": "Engineering Review in Progress — Fracktal Works",
            "body": body,
            "action_url": action_url,
            "is_customer_facing": True,
        }

    # Customer Fallback
    return {
        "category": CATEGORY_SYSTEM,
        "title": "Notification from Fracktal Works",
        "subject": "Notification from Fracktal Works",
        "body": f"Hi {name},\n\nYou have an update regarding your Fracktal Works account.\n\n— Fracktal Works",
        "action_url": f"{base_url}/orders",
        "is_customer_facing": True,
    }
