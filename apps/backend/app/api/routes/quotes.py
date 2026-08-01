"""
quotes.py — Internal Quote Line Items endpoints
================================================
Refactored to handle QuoteLineItem models directly without a parent Quote.
"""

from typing import List, Optional, Any
from datetime import datetime
import uuid
from fastapi import APIRouter, HTTPException, status, Depends
from pydantic import BaseModel
from app.api.core.db import db
from app.api.routes.auth import require_role

router = APIRouter()

def is_valid_uuid(val: str) -> bool:
    try:
        uuid.UUID(str(val))
        return True
    except ValueError:
        return False

# ──────────────────────────────────────────────
# Pydantic Schemas
# ──────────────────────────────────────────────

class QuoteLineItemCreate(BaseModel):
    id: Optional[str] = None
    customerId: Optional[str] = None
    orderId: Optional[str] = None
    projectId: Optional[str] = None
    status: Optional[str] = "draft"  # draft | sent | accepted | rejected
    materialId: Optional[str] = None
    processId: Optional[str] = None
    printerId: Optional[str] = None
    color: Optional[str] = None
    quantity: int = 1
    supportType: str = "none"
    supportDensity: Optional[float] = None
    
    printTimeSeconds: Optional[int] = None
    filamentGrams: Optional[float] = None
    layers: Optional[int] = None
    supportVolumeMm3: Optional[float] = None
    infillVolumeMm3: Optional[float] = None
    shellVolumeMm3: Optional[float] = None
    
    folderPath: Optional[str] = None
    
    materialCost: Optional[float] = None
    machineTimeCost: Optional[float] = None
    supportCost: Optional[float] = None
    laborCost: Optional[float] = None
    
    calculatedPrice: float = 0.0
    taxAmount: float = 0.0
    shippingPrice: float = 150.0
    internalNotes: Optional[str] = None
    createdAt: Optional[datetime] = None

class QuoteLineItemUpdate(BaseModel):
    customerId: Optional[str] = None
    orderId: Optional[str] = None
    projectId: Optional[str] = None
    status: Optional[str] = None
    materialId: Optional[str] = None
    processId: Optional[str] = None
    printerId: Optional[str] = None
    color: Optional[str] = None
    quantity: Optional[int] = None
    supportType: Optional[str] = None
    supportDensity: Optional[float] = None
    printTimeSeconds: Optional[int] = None
    filamentGrams: Optional[float] = None
    layers: Optional[int] = None
    supportVolumeMm3: Optional[float] = None
    infillVolumeMm3: Optional[float] = None
    shellVolumeMm3: Optional[float] = None
    folderPath: Optional[str] = None
    materialCost: Optional[float] = None
    machineTimeCost: Optional[float] = None
    supportCost: Optional[float] = None
    laborCost: Optional[float] = None
    calculatedPrice: Optional[float] = None
    taxAmount: Optional[float] = None
    shippingPrice: Optional[float] = None
    internalNotes: Optional[str] = None

class QuoteLineItemResponse(BaseModel):
    id: str
    customerId: Optional[str] = None
    orderId: Optional[str] = None
    projectId: Optional[str] = None
    status: Optional[str] = None
    materialId: Optional[str] = None
    processId: Optional[str] = None
    printerId: Optional[str] = None
    color: Optional[str] = None
    quantity: int
    supportType: str
    supportDensity: Optional[float] = None
    printTimeSeconds: Optional[int] = None
    filamentGrams: Optional[float] = None
    layers: Optional[int] = None
    supportVolumeMm3: Optional[float] = None
    infillVolumeMm3: Optional[float] = None
    shellVolumeMm3: Optional[float] = None
    folderPath: Optional[str] = None
    materialCost: Optional[float] = None
    machineTimeCost: Optional[float] = None
    supportCost: Optional[float] = None
    laborCost: Optional[float] = None
    calculatedPrice: float
    taxAmount: float
    shippingPrice: float
    internalNotes: Optional[str] = None
    createdAt: datetime
    
    # Optional Relations
    customer: Optional[Any] = None
    order: Optional[Any] = None
    project: Optional[Any] = None
    material: Optional[Any] = None
    process: Optional[Any] = None
    printer: Optional[Any] = None

# ──────────────────────────────────────────────────────────────────────────────
# GET /api/quotes/  — list all quote line items
# ──────────────────────────────────────────────────────────────────────────────

@router.get("/", dependencies=[Depends(require_role(["internal", "admin"]))])
async def list_quote_line_items(
    customer_id: Optional[str] = None,
    order_id: Optional[str] = None,
    project_id: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
):
    """Return all quote line items."""
    try:
        where: Any = {}
        if customer_id:
            where["customerId"] = customer_id
        if order_id:
            where["orderId"] = order_id
        if project_id:
            where["projectId"] = project_id

        items = await db.quotelineitem.find_many(
            where=where if where else None,
            order={"createdAt": "desc"},
            take=limit,
            skip=offset,
            include={
                "customer": True,
                "order": True,
                "project": True,
                "material": True,
                "printer": True,
                "process": True,
            },
        )
        total = await db.quotelineitem.count(where=where if where else None)

        # Serialise
        result = []
        for item in items:
            result.append(_serialize_line_item(item))

        return {"quotes": result, "total": total}

    except Exception as e:
        import logging
        logging.getLogger("uvicorn").error(f"Failed to fetch quote line items: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch quote line items: {str(e)}",
        )

# ──────────────────────────────────────────────────────────────────────────────
# GET /api/quotes/{item_id}
# ──────────────────────────────────────────────────────────────────────────────

@router.get("/{item_id}", dependencies=[Depends(require_role(["internal", "admin"]))])
async def get_quote_line_item(item_id: str):
    try:
        item = await db.quotelineitem.find_unique(
            where={"id": item_id},
            include={
                "customer": True,
                "order": True,
                "project": True,
                "material": True,
                "printer": True,
                "process": True,
            },
        )
        if not item:
            raise HTTPException(status_code=404, detail="Item not found")
        return _serialize_line_item(item)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# ──────────────────────────────────────────────────────────────────────────────
# POST /api/quotes/  — create new line items (can accept a list)
# ──────────────────────────────────────────────────────────────────────────────

@router.post("/", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_role(["internal", "admin"]))])
async def create_quote_line_items(body: List[QuoteLineItemCreate]):
    try:
        created = []
        for item in body:
            data = {
                "quantity": item.quantity,
                "status": item.status,
                "supportType": item.supportType,
                "supportDensity": item.supportDensity,
                "printTimeSeconds": item.printTimeSeconds,
                "filamentGrams": item.filamentGrams,
                "layers": item.layers,
                "supportVolumeMm3": item.supportVolumeMm3,
                "infillVolumeMm3": item.infillVolumeMm3,
                "shellVolumeMm3": item.shellVolumeMm3,
                "folderPath": item.folderPath,
                "materialCost": item.materialCost,
                "machineTimeCost": item.machineTimeCost,
                "supportCost": item.supportCost,
                "laborCost": item.laborCost,
                "calculatedPrice": item.calculatedPrice,
                "taxAmount": item.taxAmount,
                "shippingPrice": item.shippingPrice,
                "internalNotes": item.internalNotes,
                "color": item.color,
            }
            if item.id:
                data["id"] = item.id
            if item.createdAt:
                data["createdAt"] = item.createdAt
                
            if item.customerId and is_valid_uuid(item.customerId):
                data["customer"] = {"connect": {"id": item.customerId}}
            if item.orderId and is_valid_uuid(item.orderId):
                data["order"] = {"connect": {"id": item.orderId}}
            if item.projectId and is_valid_uuid(item.projectId):
                data["project"] = {"connect": {"id": item.projectId}}
            if item.materialId and is_valid_uuid(item.materialId):
                data["material"] = {"connect": {"id": item.materialId}}
            if item.processId and is_valid_uuid(item.processId):
                data["process"] = {"connect": {"id": item.processId}}
            if item.printerId and is_valid_uuid(item.printerId):
                data["printer"] = {"connect": {"id": item.printerId}}
                
            import typing
            new_item = await db.quotelineitem.create(
                data=typing.cast(typing.Any, data),
                include={"customer": True, "material": True}
            )
            created.append(_serialize_line_item(new_item))
            
        return {"items": created}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# ──────────────────────────────────────────────────────────────────────────────
# PATCH /api/quotes/{item_id}  — update a line item
# ──────────────────────────────────────────────────────────────────────────────

@router.patch("/{item_id}", dependencies=[Depends(require_role(["internal", "admin"]))])
async def update_quote_line_item(item_id: str, body: QuoteLineItemUpdate):
    try:
        update_data = body.model_dump(exclude_unset=True)
        if not update_data:
            return await get_quote_line_item(item_id)
            
        import typing
        # Extract connections
        connections: typing.Dict[str, typing.Any] = {}
        for key in ["customerId", "orderId", "projectId", "materialId", "processId", "printerId"]:
            if key in update_data:
                val = update_data.pop(key)
                if val and is_valid_uuid(val):
                    connections[key.replace("Id", "")] = {"connect": {"id": val}}
                else:
                    connections[key.replace("Id", "")] = {"disconnect": True}
                    
        import typing
        data: typing.Any = {**update_data, **connections}
        
        updated = await db.quotelineitem.update(
            where={"id": item_id},
            data=data,
            include={
                "customer": True,
                "order": True,
                "project": True,
                "material": True,
                "printer": True,
                "process": True,
            },
        )
        return _serialize_line_item(updated)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

def _serialize_line_item(item):
    if not item:
        return None
    d = dict(item)
    
    # Format ISO strings
    if getattr(item, "createdAt", None):
        d["createdAt"] = item.createdAt.isoformat()
        
    if getattr(item, "customer", None):
        d["customer"] = {
            "id": item.customer.id,
            "name": item.customer.name,
            "email": item.customer.email,
        }
    if getattr(item, "order", None):
        d["order"] = {
            "id": item.order.id,
            "orderNumber": item.order.orderNumber,
        }
    if getattr(item, "project", None):
        d["project"] = {
            "id": item.project.id,
            "name": item.project.name,
            "status": item.project.status,
        }
    if getattr(item, "material", None):
        d["material"] = {
            "id": item.material.id,
            "name": item.material.name,
        }
    if getattr(item, "process", None):
        d["process"] = {
            "id": item.process.id,
            "name": item.process.name,
        }
    if getattr(item, "printer", None):
        d["printer"] = {
            "id": item.printer.id,
            "name": item.printer.name,
        }
        
    return d
