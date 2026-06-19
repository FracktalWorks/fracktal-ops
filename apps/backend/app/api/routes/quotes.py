"""
quotes.py — Internal Quote endpoints
======================================
Handles quote creation, calculation (via pricing engine), and sending to customer.

Endpoints
---------
GET  /api/quotes/                        — list all quotes (with customer + line items)
GET  /api/quotes/{quote_id}              — single quote detail
POST /api/quotes/                        — create a new quote + line items
POST /api/quotes/{quote_id}/calculate    — call pricing engine → store results back in DB
PATCH /api/quotes/{quote_id}/send        — mark quote as 'sent' (Send to Customer)
"""

import os
import httpx
import time
from typing import List, Optional, Any
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from app.api.core.db import db

router = APIRouter()

PRICING_ENGINE_URL = os.getenv("PRICING_ENGINE_URL", "http://localhost:8004")


# ──────────────────────────────────────────────
# Pydantic Schemas
# ──────────────────────────────────────────────

class QuoteLineItemCreate(BaseModel):
    fileId: Optional[str] = None
    materialId: Optional[str] = None
    processId: Optional[str] = None
    printerId: Optional[str] = None
    infillOptionId: Optional[str] = None
    precisionOptionId: Optional[str] = None
    color: Optional[str] = None
    quantity: int = 1
    supportType: str = "none"
    label: Optional[str] = None
    folderPath: Optional[str] = None
    internalNotes: Optional[str] = None
    # Geometry / slicer data needed for /calculate later
    volumeMm3: Optional[float] = None
    surfaceAreaMm2: Optional[float] = None
    printTimeSeconds: Optional[int] = None
    filamentGrams: Optional[float] = None
    filamentMeters: Optional[float] = None
    layers: Optional[int] = None
    supportVolumeMm3: Optional[float] = None
    infillVolumeMm3: Optional[float] = None
    shellVolumeMm3: Optional[float] = None
    # Pricing placeholders (will be filled by /calculate)
    calculatedPrice: float = 0.0
    finalPrice: float = 0.0


class CustomLineItemCreate(BaseModel):
    description: str
    category: str = "other"
    quantity: int = 1
    unitPrice: float
    totalPrice: float


class QuoteCreate(BaseModel):
    customerId: str
    createdById: str
    validUntil: str  # ISO date string
    status: Optional[str] = "draft"
    internalNotes: Optional[str] = None
    customerNotes: Optional[str] = None
    discountAmount: float = 0.0
    subtotal: float = 0.0
    taxAmount: float = 0.0
    totalAmount: float = 0.0
    lineItems: List[QuoteLineItemCreate] = []
    customLineItems: List[CustomLineItemCreate] = []


class SendQuoteBody(BaseModel):
    pass  # No body needed, just changes status


# ──────────────────────────────────────────────────────────────────────────────
# GET /api/quotes/  — list all quotes
# ──────────────────────────────────────────────────────────────────────────────

@router.get("/")
async def list_quotes(
    status_filter: Optional[str] = None,
    customer_email: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
):
    """Return all quotes, newest first. Optionally filter by status or customer email."""
    try:
        where: dict = {}
        if status_filter:
            where["status"] = status_filter
        if customer_email:
            where["customer"] = {"is": {"email": {"equals": customer_email, "mode": "insensitive"}}}

        quotes = await db.quote.find_many(
            where=where if where else None,
            order={"createdAt": "desc"},
            take=limit,
            skip=offset,
            include={
                "customer": True,
                "createdBy": True,
                "lineItems": {
                    "include": {
                        "material": True,
                        "file": True,
                        "infillOption": True,
                        "precisionOption": True,
                        "printer": True,
                        "process": True,
                    }
                },
            },
        )
        total = await db.quote.count(where=where if where else None)

        # Build a serialisable list
        result = []
        for q in quotes:
            result.append(_serialize_quote(q))

        return {"quotes": result, "total": total}

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch quotes: {str(e)}",
        )


# ──────────────────────────────────────────────────────────────────────────────
# GET /api/quotes/{quote_id}  — single quote
# ──────────────────────────────────────────────────────────────────────────────

@router.get("/{quote_id}")
async def get_quote(quote_id: str):
    """Fetch one quote by UUID with all relations."""
    try:
        quote = await db.quote.find_unique(
            where={"id": quote_id},
            include={
                "customer": True,
                "createdBy": True,
                "order": True,
                "lineItems": {
                    "include": {
                        "material": True,
                        "file": True,
                        "infillOption": True,
                        "precisionOption": True,
                        "printer": True,
                        "process": True,
                    }
                },
            },
        )
        if not quote:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Quote '{quote_id}' not found.",
            )
        return _serialize_quote(quote)

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch quote: {str(e)}",
        )


# ──────────────────────────────────────────────────────────────────────────────
# POST /api/quotes/  — create a new quote
# ──────────────────────────────────────────────────────────────────────────────

@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_quote(body: QuoteCreate):
    """
    Create a new quote record with optional line items.
    Line item prices default to 0 until /calculate is called.
    """
    from datetime import datetime

    try:
        # Parse validUntil
        valid_until = datetime.fromisoformat(body.validUntil.replace("Z", "+00:00"))

        # Build line item data
        line_items_data = []
        for li in body.lineItems:
            item_data: dict = {
                "quantity": li.quantity,
                "supportType": li.supportType,
                "calculatedPrice": li.calculatedPrice,
                "finalPrice": li.finalPrice,
                "color": li.color,
                "label": li.label,
                "folderPath": li.folderPath,
                "internalNotes": li.internalNotes,
            }
            # Geometry / slicer snapshots
            if li.printTimeSeconds is not None:
                item_data["printTimeSeconds"] = li.printTimeSeconds
            if li.filamentGrams is not None:
                item_data["filamentGrams"] = li.filamentGrams
            if li.filamentMeters is not None:
                item_data["filamentMeters"] = li.filamentMeters
            if li.layers is not None:
                item_data["layers"] = li.layers
            if li.supportVolumeMm3 is not None:
                item_data["supportVolumeMm3"] = li.supportVolumeMm3
            if li.infillVolumeMm3 is not None:
                item_data["infillVolumeMm3"] = li.infillVolumeMm3
            if li.shellVolumeMm3 is not None:
                item_data["shellVolumeMm3"] = li.shellVolumeMm3
            # FK relations
            if li.fileId:
                item_data["file"] = {"connect": {"id": li.fileId}}
            if li.materialId:
                item_data["material"] = {"connect": {"id": li.materialId}}
            if li.processId:
                item_data["process"] = {"connect": {"id": li.processId}}
            if li.printerId:
                item_data["printer"] = {"connect": {"id": li.printerId}}
            if li.infillOptionId:
                item_data["infillOption"] = {"connect": {"id": li.infillOptionId}}
            if li.precisionOptionId:
                item_data["precisionOption"] = {"connect": {"id": li.precisionOptionId}}
            line_items_data.append(item_data)

        # Handle fallback IDs
        customer_id = body.customerId
        if not customer_id or customer_id == 'fallback-customer-id' or customer_id == 'test-customer-id':
            first_cust = await db.customer.find_first()
            if first_cust:
                customer_id = first_cust.id

        user_id = body.createdById
        if not user_id or user_id == 'fallback-user-id' or user_id == 'test-user-id':
            first_user = await db.internaluser.find_first()
            if first_user:
                user_id = first_user.id

        quote = await db.quote.create(
            data={
                "customer": {"connect": {"id": customer_id}},
                "createdBy": {"connect": {"id": user_id}},
                "status": body.status or "draft",
                "validUntil": valid_until,
                "subtotal": body.subtotal,
                "taxAmount": body.taxAmount,
                "totalAmount": body.totalAmount,
                "discountAmount": body.discountAmount,
                "internalNotes": body.internalNotes,
                "customerNotes": body.customerNotes,
                "lineItems": {"create": line_items_data} if line_items_data else None,
            },
            include={
                "customer": True,
                "createdBy": True,
                "lineItems": True,
            },
        )

        return _serialize_quote(quote)

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create quote: {str(e)}",
        )


# ──────────────────────────────────────────────────────────────────────────────
# POST /api/quotes/{quote_id}/calculate
# ──────────────────────────────────────────────────────────────────────────────

@router.post("/{quote_id}/calculate")
async def calculate_quote(quote_id: str):
    """
    For each line item in the quote that has geometry/slicer data + a material:
      1. Call the pricing engine POST /calculate
      2. Store calculated prices back in quote_line_items
      3. Recompute subtotal / taxAmount / totalAmount on the quote
      4. Update quote status to 'pending_review'
    """
    try:
        quote = await db.quote.find_unique(
            where={"id": quote_id},
            include={
                "lineItems": {
                    "include": {
                        "material": True,
                        "infillOption": True,
                        "precisionOption": True,
                        "file": True,
                    }
                },
            },
        )
        if not quote:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Quote '{quote_id}' not found.",
            )

        updated_items = []

        async with httpx.AsyncClient(timeout=30.0) as client:
            for item in quote.lineItems:
                # Skip items without enough data for pricing
                material_name = item.material.name if item.material else None
                if not material_name:
                    updated_items.append({"id": item.id, "skipped": True})
                    continue

                # Build pricing engine request from stored geometry/slicer data
                volume_mm3 = item.file.volumeMm3 if item.file else None
                surface_area = item.file.surfaceAreaMm2 if item.file else None
                bounding_box = (
                    [
                        item.file.boundingBoxX or 10,
                        item.file.boundingBoxY or 10,
                        item.file.boundingBoxZ or 10,
                    ]
                    if item.file
                    else [10, 10, 10]
                )
                triangle_count = item.file.triangleCount if item.file else 100
                is_manifold = item.file.isManifold if item.file else True

                infill_pct = item.infillOption.percent if item.infillOption else 20

                # If missing geometry but we have a folderPath, call slicer!
                if not volume_mm3 and item.folderPath:
                    try:
                        async with httpx.AsyncClient() as dl_client:
                            file_resp = await dl_client.get(item.folderPath)
                            if file_resp.status_code == 200:
                                slicer_url = os.getenv("SLICER_API_URL", "http://localhost:8003")
                                files = {'file': (item.label or 'model.stl', file_resp.content, 'application/octet-stream')}
                                data = {'infillPercent': str(infill_pct)}
                                analyze_resp = await client.post(f"{slicer_url}/analyze", data=data, files=files)
                                if analyze_resp.status_code == 200:
                                    analysis = analyze_resp.json()
                                    volume_mm3 = analysis["geometry"]["volumeMm3"]
                                    surface_area = analysis["geometry"]["surfaceAreaMm2"]
                                    bounding_box = analysis["geometry"]["boundingBox"]
                                    triangle_count = analysis["geometry"]["triangleCount"]
                                    is_manifold = analysis["geometry"]["isManifold"]
                                    
                                    print_time = analysis["slicer"]["printTimeSeconds"]
                                    filament_grams = analysis["slicer"]["filamentGrams"]
                                    filament_meters = analysis["slicer"]["filamentMeters"]
                                    layers = analysis["slicer"]["layers"]
                                    support_vol = analysis["slicer"]["supportVolumeMm3"]
                                    infill_vol = analysis["slicer"]["infillVolumeMm3"]
                                    shell_vol = analysis["slicer"]["shellVolumeMm3"]
                    except Exception as e:
                        print(f"Failed to analyze URL {item.folderPath}: {e}")

                # Fall back to rough estimates if STILL geometry missing
                volume_mm3 = volume_mm3 or 5000.0
                surface_area = surface_area or 2000.0

                print_time = print_time if locals().get('print_time') is not None else (item.printTimeSeconds or max(1800, int(volume_mm3 * 0.12)))
                filament_grams = filament_grams if locals().get('filament_grams') is not None else (item.filamentGrams or max(5.0, volume_mm3 / 1000 * 1.24))
                filament_meters = filament_meters if locals().get('filament_meters') is not None else (item.filamentMeters or max(1.0, filament_grams / 3))
                layers = layers if locals().get('layers') is not None else (item.layers or 100)
                support_vol = support_vol if locals().get('support_vol') is not None else (item.supportVolumeMm3 or 0.0)
                infill_vol = infill_vol if locals().get('infill_vol') is not None else (item.infillVolumeMm3 or (volume_mm3 * 0.6))
                shell_vol = shell_vol if locals().get('shell_vol') is not None else (item.shellVolumeMm3 or (volume_mm3 * 0.15))

                payload = {
                    "geometry": {
                        "volumeMm3": volume_mm3,
                        "surfaceAreaMm2": surface_area,
                        "boundingBox": bounding_box,
                        "triangleCount": triangle_count,
                        "isManifold": is_manifold,
                    },
                    "slicer": {
                        "printTimeSeconds": print_time,
                        "filamentGrams": filament_grams,
                        "filamentMeters": filament_meters,
                        "layers": layers,
                        "supportVolumeMm3": support_vol,
                        "infillVolumeMm3": infill_vol,
                        "shellVolumeMm3": shell_vol,
                    },
                    "config": {
                        "materialId": material_name,
                        "infillPercent": infill_pct,
                        "precisionId": "standard",
                        "quantity": item.quantity,
                    },
                }

                try:
                    resp = await client.post(
                        f"{PRICING_ENGINE_URL}/calculate", json=payload
                    )
                    resp.raise_for_status()
                    price_data = resp.json()
                except Exception as calc_err:
                    # If pricing engine is down, skip this item
                    updated_items.append(
                        {"id": item.id, "error": str(calc_err)}
                    )
                    continue

                unit_price = price_data.get("unitPrice", 0)
                total_price = price_data.get("totalPrice", 0)
                margin = price_data.get("margin", 0)
                margin_pct = price_data.get("marginPercent", 0)
                breakdown = price_data.get("breakdown", {})

                # Update line item in DB
                await db.quotelineitem.update(
                    where={"id": item.id},
                    data={
                        "calculatedPrice": unit_price,
                        "finalPrice": total_price,
                        "margin": margin,
                        "marginPercent": margin_pct,
                        "materialCost": breakdown.get("materialCost"),
                        "machineTimeCost": breakdown.get("machineTimeCost"),
                        "supportCost": breakdown.get("supportCost"),
                    },
                )

                updated_items.append(
                    {
                        "id": item.id,
                        "unitPrice": unit_price,
                        "totalPrice": total_price,
                        "margin": margin,
                        "marginPercent": margin_pct,
                    }
                )

        # Recompute quote totals from updated line items
        fresh_items = await db.quotelineitem.find_many(where={"quoteId": quote_id})
        subtotal = sum(i.finalPrice for i in fresh_items)
        tax = round(subtotal * 0.18, 2)
        discount = quote.discountAmount or 0
        total = round(subtotal - discount + tax, 2)
        total_margin = sum((i.margin or 0) for i in fresh_items)
        margin_pct_overall = (total_margin / subtotal * 100) if subtotal > 0 else 0

        updated_quote = await db.quote.update(
            where={"id": quote_id},
            data={
                "subtotal": subtotal,
                "taxAmount": tax,
                "totalAmount": total,
                "status": "pending_review",
            },
            include={
                "customer": True,
                "createdBy": True,
                "lineItems": {
                    "include": {
                        "material": True,
                        "file": True,
                        "infillOption": True,
                        "precisionOption": True,
                    }
                },
            },
        )

        return {
            "message": "Calculation complete",
            "quote": _serialize_quote(updated_quote),
            "lineItemResults": updated_items,
            "totals": {
                "subtotal": subtotal,
                "taxAmount": tax,
                "totalAmount": total,
                "margin": total_margin,
                "marginPercent": margin_pct_overall,
            },
        }

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Calculate failed: {str(e)}",
        )


# ──────────────────────────────────────────────────────────────────────────────
# PATCH /api/quotes/{quote_id}/send  — Send to Customer
# ──────────────────────────────────────────────────────────────────────────────

@router.patch("/{quote_id}/send")
async def send_quote_to_customer(quote_id: str):
    """
    Mark a quote as 'sent'. In a real system this would also trigger an email.
    """
    try:
        existing = await db.quote.find_unique(where={"id": quote_id})
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Quote '{quote_id}' not found.",
            )

        quote = await db.quote.update(
            where={"id": quote_id},
            data={"status": "sent"},
            include={"customer": True, "createdBy": True},
        )

        return {
            "message": "Quote sent to customer successfully",
            "quote": _serialize_quote(quote),
        }

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to send quote: {str(e)}",
        )


# ──────────────────────────────────────────────────────────────────────────────
# Helper: safely serialize a Prisma Quote model to a plain dict
# ──────────────────────────────────────────────────────────────────────────────

def _serialize_quote(quote) -> dict:
    """Convert a Prisma Quote object to a JSON-safe dict."""

    def _safe(obj):
        """Recursively convert Prisma models / datetimes to primitives."""
        if obj is None:
            return None
        if isinstance(obj, (str, int, float, bool)):
            return obj
        if hasattr(obj, "isoformat"):  # datetime
            return obj.isoformat()
        if isinstance(obj, list):
            return [_safe(i) for i in obj]
        if hasattr(obj, "__dict__"):
            return {k: _safe(v) for k, v in obj.__dict__.items() if not k.startswith("_")}
        return str(obj)

    return _safe(quote)
