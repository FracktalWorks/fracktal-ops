from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional, Any
from app.api.routes.app_settings import get_app_setting

@dataclass
class RetentionDecision:
    retained: bool
    reason: str
    retention_class: str
    eligible_at: Optional[datetime] = None

class RetentionPolicy:
    POLICY_VERSION = "v1"

    async def get_quote_retention_days(self) -> int:
        val = await get_app_setting("quote_retention_days", default="35")
        try:
            return max(1, int(val))
        except ValueError:
            return 35

    async def get_delivered_order_retention_days(self) -> int:
        val = await get_app_setting("delivered_order_retention_days", default="21")
        try:
            return max(1, int(val))
        except ValueError:
            return 21

    def evaluate_quote(self, quote: Any, quote_retention_days: int, now: datetime) -> RetentionDecision:
        cutoff = now - timedelta(days=quote_retention_days)
        if hasattr(quote, 'expiresAt') and quote.expiresAt and quote.expiresAt > now:
            return RetentionDecision(True, "Quote is active and not expired", "active_quote", quote.expiresAt)
        if hasattr(quote, 'createdAt') and quote.createdAt and quote.createdAt > cutoff:
            eligible_at = quote.createdAt + timedelta(days=quote_retention_days)
            return RetentionDecision(True, "Quote is within retention window", "active_quote", eligible_at)
        return RetentionDecision(False, "Quote has expired beyond retention window", "unreferenced_upload")

    def evaluate_order(self, order: Any, delivered_retention_days: int, quote_retention_days: int, now: datetime) -> RetentionDecision:
        status = getattr(order, 'status', None)
        created_at = getattr(order, 'createdAt', None)
        updated_at = getattr(order, 'updatedAt', None)
        
        if status in ("cancelled", "refunded"):
            cutoff = now - timedelta(days=quote_retention_days)
            if created_at and created_at > cutoff:
                eligible_at = created_at + timedelta(days=quote_retention_days)
                return RetentionDecision(True, f"Order {status} within quote retention window", f"{status}_order", eligible_at)
            return RetentionDecision(False, f"Order {status} past retention window", f"{status}_order")
            
        if status == "delivered":
            cutoff = now - timedelta(days=delivered_retention_days)
            delivered_at = getattr(order, 'deliveredAt', None) or updated_at
            if delivered_at and delivered_at > cutoff:
                eligible_at = delivered_at + timedelta(days=delivered_retention_days)
                return RetentionDecision(True, "Delivered order within retention window", "delivered_order", eligible_at)
            return RetentionDecision(False, "Delivered order past retention window", "delivered_order")
            
        # Active order
        return RetentionDecision(True, f"Order is active ({status})", "production_order")

    def evaluate_project(self, project: Any, quote_retention_days: int, now: datetime) -> RetentionDecision:
        cutoff = now - timedelta(days=quote_retention_days)
        updated_at = getattr(project, 'updatedAt', None) or getattr(project, 'createdAt', None)
        if updated_at and updated_at > cutoff:
            eligible_at = updated_at + timedelta(days=quote_retention_days)
            return RetentionDecision(True, "Project is active/recently updated", "active_project", eligible_at)
        return RetentionDecision(False, "Project is abandoned/inactive past retention window", "abandoned_project")
