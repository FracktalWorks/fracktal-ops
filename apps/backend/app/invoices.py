"""
invoices.py — Invoice PDF Generation Service & Router (Wave 2)
==============================================================
Server-side HTML -> PDF invoice generator for quote emails and transactional invoicing.
- Renders Jinja2 HTML invoice template (`app/templates/invoice.html`).
- Converts HTML to PDF via WeasyPrint (with xhtml2pdf fallback).
- Stores PDF via `storage_service.store_file(...)` under `invoices/` prefix.
- Returns public/proxied PDF URL and byte length.
"""

import os
import time
import logging
from typing import Optional, Dict, Any, List
from pathlib import Path
from datetime import datetime

from fastapi import APIRouter, HTTPException, status, Request, Depends
from pydantic import BaseModel

from app.api.core.db import db
from app.services.storage_service import storage_service
from app.api.routes.auth import get_current_user_optional

logger = logging.getLogger("uvicorn")

router = APIRouter()

# Jinja2 environment setup
from jinja2 import Environment, FileSystemLoader, select_autoescape

TEMPLATES_DIR = Path(__file__).parent / "templates"
if not TEMPLATES_DIR.exists():
    TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)

jinja_env = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=select_autoescape(["html", "xml"])
)


# ──────────────────────────────────────────────
# Pydantic Request / Response Schemas
# ──────────────────────────────────────────────

class InvoiceGenerateRequest(BaseModel):
    quoteId: str

class InvoiceGenerateResponse(BaseModel):
    pdfUrl: str
    bytesLength: int


# ──────────────────────────────────────────────
# Helper Functions
# ──────────────────────────────────────────────

def render_invoice_html(context: Dict[str, Any]) -> str:
    """
    Render Jinja2 HTML invoice template with context variables.
    """
    template_file = "invoice.html"
    try:
        template = jinja_env.get_template(template_file)
        return template.render(**context)
    except Exception as e:
        logger.error(f"Failed to render Jinja2 invoice template: {e}")
        # Fallback inline HTML template if template file missing or fails
        return f"""
        <!DOCTYPE html>
        <html>
        <head><title>Invoice {context.get('invoice_number', '')}</title></head>
        <body style="font-family: sans-serif; padding: 20px;">
            <h1>INVOICE {context.get('invoice_number', '')}</h1>
            <p><strong>Date:</strong> {context.get('date', '')}</p>
            <p><strong>Billed To:</strong> {context.get('bill_to', {}).get('name', 'Customer')}</p>
            <hr />
            <p><strong>Total Amount:</strong> &#8377;{context.get('total_amount', 0.0):.2f}</p>
        </body>
        </html>
        """


def generate_pdf_bytes_from_html(html: str) -> bytes:
    """
    Convert HTML string into PDF bytes payload.
    Primary converter: WeasyPrint (HTML -> PDF).
    Fallback: xhtml2pdf (pisa) if WeasyPrint C-libraries are unavailable.
    Fallback 2: Built-in minimal valid PDF byte generator.
    """
    # 1. Try WeasyPrint
    try:
        import weasyprint
        return weasyprint.HTML(string=html).write_pdf()
    except Exception as weasy_err:
        logger.warning(f"WeasyPrint PDF conversion unavailable or failed: {weasy_err}. Trying xhtml2pdf fallback.")

    # 2. Try xhtml2pdf fallback
    try:
        from xhtml2pdf import pisa
        import io
        pdf_stream = io.BytesIO()
        pisa_status = pisa.CreatePDF(html, dest=pdf_stream)
        if not pisa_status.err:
            return pdf_stream.getvalue()
        logger.warning(f"xhtml2pdf error status: {pisa_status.err}")
    except Exception as pisa_err:
        logger.warning(f"xhtml2pdf fallback failed: {pisa_err}")

    # 3. Fallback PDF generator (Minimal valid PDF structure)
    logger.info("Using minimal PDF byte builder fallback for local dev.")
    pdf_text = f"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj 2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj 3 0 obj<</Type/Page/MediaBox[0 0 595 842]/Parent 2 0 R/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>endobj 4 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj 5 0 obj<</Length 100>>stream\nBT /F1 12 Tf 50 750 Td (INVOICE - FRACKTAL WORKS) Tj 0 -20 Td (Generated PDF Document) Tj ET\nendstream\nendobj\nxref\n0 6\n0000000000 65535 f\n0000000009 00000 n\n0000000056 00000 n\n0000000111 00000 n\n0000000238 00000 n\n0000000305 00000 n\ntrailer <</Size 6/Root 1 0 R>>\nstartxref\n455\n%%EOF"
    return pdf_text.encode("utf-8")


def build_invoice_context_from_quote(entity: Dict[str, Any], entity_type: str = "quote") -> Dict[str, Any]:
    """
    Build dictionary context for Jinja2 template from DB record (QuoteLineItem, Order, or Project).
    """
    quote_id = str(entity.get("id", "UNKNOWN"))
    inv_num = f"INV-{quote_id[:8].upper()}"

    created_at = entity.get("createdAt")
    date_str = created_at.strftime("%Y-%m-%d") if isinstance(created_at, datetime) else datetime.utcnow().strftime("%Y-%m-%d")

    customer = entity.get("customer") or {}
    user = entity.get("user") or {}

    bill_to = {
        "name": customer.get("name") or user.get("name") or "Valued Customer",
        "email": customer.get("email") or user.get("email") or "N/A",
        "phone": customer.get("phone") or user.get("phone") or "",
        "company": customer.get("company") or user.get("company") or "",
        "address": customer.get("address") or "",
        "city": customer.get("city") or "",
        "state": customer.get("state") or "",
        "pincode": customer.get("pincode") or "",
    }

    rows: List[Dict[str, Any]] = []

    if entity_type == "order":
        items = entity.get("items") or []
        for item in items:
            mat = item.get("materialName") or ""
            proc = item.get("processName") or "FDM"
            color = item.get("color") or ""
            infill = item.get("infillLabel") or ""
            details = " • ".join(filter(None, [proc, mat, color, infill]))

            rows.append({
                "description": item.get("fileName") or "3D Printed Part",
                "details": details,
                "qty": item.get("quantity", 1),
                "unit_price": float(item.get("unitPrice", 0.0)),
                "total": float(item.get("totalPrice", 0.0)),
            })
        subtotal = float(entity.get("subtotal", 0.0))
        shipping = float(entity.get("deliveryCost", 150.0))
        tax = float(entity.get("taxAmount", 0.0))
        total = float(entity.get("totalAmount", subtotal + shipping + tax))
        notes = entity.get("notes") or "Thank you for your order!"
        order_num = entity.get("orderNumber")
        proj_name = entity.get("projectName")
        pay_method = str(entity.get("paymentMethod", "")).upper()
        status_val = str(entity.get("status", "Confirmed"))

    else:
        # QuoteLineItem or Project
        mat_obj = entity.get("material") or {}
        proc_obj = entity.get("process") or {}
        mat_name = mat_obj.get("name") if isinstance(mat_obj, dict) else getattr(mat_obj, "name", None)
        proc_name = proc_obj.get("name") if isinstance(proc_obj, dict) else getattr(proc_obj, "name", None)
        
        details = " • ".join(filter(None, [proc_name, mat_name, entity.get("color")]))
        calc_price = float(entity.get("calculatedPrice", 0.0))
        qty = int(entity.get("quantity", 1))

        rows.append({
            "description": f"Custom 3D Print ({quote_id[:8]})",
            "details": details,
            "qty": qty,
            "unit_price": calc_price / qty if qty > 0 else calc_price,
            "total": calc_price,
        })
        subtotal = calc_price
        shipping = float(entity.get("shippingPrice", 150.0))
        tax = float(entity.get("taxAmount", 0.0))
        total = subtotal + shipping + tax
        notes = entity.get("internalNotes") or "Generated Instant Quote Invoice."
        order_num = None
        proj_name = None
        pay_method = "ONLINE"
        status_val = str(entity.get("status", "Draft"))

    return {
        "invoice_number": inv_num,
        "date": date_str,
        "due_date": date_str,
        "quote_id": quote_id,
        "order_number": order_num,
        "project_name": proj_name,
        "payment_method": pay_method,
        "payment_status": status_val,
        "bill_to": bill_to,
        "rows": rows,
        "subtotal": subtotal,
        "shipping_price": shipping,
        "tax_amount": tax,
        "total_amount": total,
        "notes": notes,
    }


# ──────────────────────────────────────────────
# POST /api/invoices/generate API Endpoint
# ──────────────────────────────────────────────

@router.post("/generate", response_model=InvoiceGenerateResponse, status_code=status.HTTP_200_OK)
async def generate_invoice(
    body: InvoiceGenerateRequest,
    request: Request,
    current_user: Optional[Dict[str, Any]] = Depends(get_current_user_optional)
):
    """
    Generate server-side HTML -> PDF invoice for a QuoteLineItem, Order, or Project.
    Stores the PDF via StorageService (`invoices/invoice-{quoteId}-{timestamp}.pdf`).
    Returns PDF URL and byte length.
    """
    quote_id = body.quoteId.strip()
    if not quote_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="quoteId must be a non-empty string"
        )

    entity = None
    entity_type = "quote"

    # 1. Search in QuoteLineItem
    try:
        q_item = await db.quotelineitem.find_unique(
            where={"id": quote_id},
            include={"customer": True, "material": True, "process": True}
        )
        if q_item:
            entity = q_item.dict() if hasattr(q_item, "dict") else q_item
            entity_type = "quote"
    except Exception:
        pass

    # 2. Search in Order if not found in QuoteLineItem
    if not entity:
        try:
            order = await db.order.find_unique(
                where={"id": quote_id},
                include={"items": True, "customer": True, "user": True}
            )
            if not order and not quote_id.startswith("INV-"):
                # Search by orderNumber
                order = await db.order.find_unique(
                    where={"orderNumber": quote_id},
                    include={"items": True, "customer": True, "user": True}
                )
            if order:
                entity = order.dict() if hasattr(order, "dict") else order
                entity_type = "order"
        except Exception:
            pass

    # 3. Search in Project if not found
    if not entity:
        try:
            proj = await db.project.find_unique(
                where={"id": quote_id},
                include={"quoteLineItems": True}
            )
            if proj:
                entity = proj.dict() if hasattr(proj, "dict") else proj
                entity_type = "project"
        except Exception:
            pass

    # 4. If not found -> 404
    if not entity:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Quote or Order not found with ID '{quote_id}'."
        )

    try:
        # Build context, render HTML, generate PDF
        context = build_invoice_context_from_quote(entity, entity_type=entity_type)
        html = render_invoice_html(context)
        pdf_bytes = generate_pdf_bytes_from_html(html)

        if not pdf_bytes or len(pdf_bytes) == 0:
            raise ValueError("Generated PDF payload is empty.")

        # Store via StorageService under invoices/ prefix
        timestamp = int(time.time())
        clean_filename = f"invoices/invoice-{quote_id[:12]}-{timestamp}.pdf"
        
        success, err_msg = storage_service.store_file(clean_filename, pdf_bytes, "application/pdf")
        if not success:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to store invoice PDF: {err_msg}"
            )

        # Build public proxy URL
        pdf_url = str(request.url_for("get_file", filename=clean_filename))

        # TODO: Integrate this generated PDF URL with transactional emails / notifications pipeline (P1-5)

        return InvoiceGenerateResponse(
            pdfUrl=pdf_url,
            bytesLength=len(pdf_bytes)
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to generate invoice for quoteId '{quote_id}': {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Invoice PDF generation failed: {str(e)}"
        )
