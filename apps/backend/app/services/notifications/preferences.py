"""
preferences.py — Channel preference resolution and defaults.
Issue #307: Durable Notification Workflow
"""

import logging
from typing import List

from app.api.core.db import db
from app.services.notifications.constants import (
    CHANNEL_EMAIL,
    CHANNEL_IN_APP,
    CHANNEL_SLACK,
    EVENT_DFM_FAILED,
    EVENT_DFM_MANUAL_REVIEW,
    EVENT_PRODUCTION_HANDOFF_FAILED,
    EVENT_PROJECT_HELP_REQUESTED,
    EVENT_SLICER_FAILED,
    EVENT_SLICER_MANUAL_REVIEW,
)
from app.services.notifications.recipients import ResolvedRecipient

logger = logging.getLogger("uvicorn")

SLACK_ELIGIBLE_EVENTS = {
    EVENT_PROJECT_HELP_REQUESTED,
    EVENT_PRODUCTION_HANDOFF_FAILED,
    EVENT_DFM_FAILED,
    EVENT_DFM_MANUAL_REVIEW,
    EVENT_SLICER_FAILED,
    EVENT_SLICER_MANUAL_REVIEW,
}


async def resolve_channels_for_recipient(
    recipient: ResolvedRecipient,
    event_type: str,
) -> List[str]:
    """
    Resolves enabled delivery channels for a given recipient and event type.
    Policy:
    - Customer with account: email and in_app
    - Guest customer (no user_id): email only
    - Internal staff: in_app and email
    - Slack: only for specific internal events when recipient is internal
    - Overridden by user's NotificationPreference records if present
    """
    # 1. Determine candidate channels based on recipient identity
    candidates: List[str] = []

    if recipient.is_internal:
        if recipient.user_id:
            candidates.append(CHANNEL_IN_APP)
        if recipient.email:
            candidates.append(CHANNEL_EMAIL)
        if event_type in SLACK_ELIGIBLE_EVENTS:
            candidates.append(CHANNEL_SLACK)
    else:
        # Customer
        if recipient.email:
            candidates.append(CHANNEL_EMAIL)
        if recipient.user_id:
            candidates.append(CHANNEL_IN_APP)

    # 2. If no user_id (e.g. guest customer or system email alias), use candidate defaults directly
    if not recipient.user_id:
        return candidates

    # 3. Check database preferences for this user and event type
    try:
        user_prefs = await db.notificationpreference.find_many(
            where={
                "userId": recipient.user_id,
                "eventType": event_type,
            }
        )
        pref_map = {p.channel: p.enabled for p in user_prefs}

        resolved: List[str] = []
        for ch in candidates:
            # If explicit preference exists, use it; otherwise use default True
            if pref_map.get(ch, True):
                resolved.append(ch)
        return resolved
    except Exception as err:
        logger.error(
            f"Failed to lookup notification preferences for user '{recipient.user_id}' on event '{event_type}': {err}. "
            "Falling back to default channels."
        )
        return candidates
