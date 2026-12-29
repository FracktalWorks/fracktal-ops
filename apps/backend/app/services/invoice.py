"""
invoice.py — order invoice PDF generation.

Part of the P1-4 payments backlog remainder: quote-sent and
order-confirmation emails previously carried no PDF invoice, just a
bare-text status ping (see email.py's send_email(attachments=...), which
already supported attachments with nothing real to attach). This
generates a real, simple invoice PDF for a given Order (with its items
already included) and hands it back as raw bytes for
email.py/send_email_async's `attachments` param.

Library choice: reportlab, not weasyprint/xhtml2pdf. reportlab is
dependency-light (pure Python + Pillow, no system libraries like
weasyprint's Cairo/Pango/GTK stack, which is a real deployment risk on a
slim containerized Python image), is the most widely used PDF library
in the Python ecosystem, and this invoice's
layout (a header block + one itemized table + totals) is exactly
reportlab's Platypus flowable model's sweet spot -- nothing here needs
HTML/CSS-to-PDF conversion.

Deliberately simple: one page, no logo/branding assets, no multi-currency
handling beyond the existing Rs./INR convention already used in
email.py's plain-text bodies and customer.py's confirmation email.
"""

import re
from datetime import datetime, timezone
from io import BytesIO
from typing import Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_RIGHT

from app.services.local_time import format_ist_date
from app.services.money import rupees_of

COMPANY_NAME = "Fracktal Works"
COMPANY_TAGLINE = "Automated 3D-Printing Manufacturing"


def order_summary_filename(order) -> str:
    """The PDF's file name, the same for the download and every email
    attachment: order-summary-<order number>.pdf, with anything outside
    [A-Za-z0-9_.-] replaced so it is a safe file name."""
    order_num = getattr(order, "orderNumber", None) or getattr(order, "id", None)
    safe = re.sub(r"[^a-zA-Z0-9_\-\.]", "_", str(order_num or "")).strip("._-") or "order"
    return f"order-summary-{safe}.pdf"


def _money(value: Optional[float]) -> str:
    return f"Rs.{(value or 0.0):,.2f}"


def generate_invoice_pdf(
    order,
    *,
    customer_name: Optional[str] = None,
    customer_email: Optional[str] = None,
) -> bytes:
    """
    Renders a simple invoice PDF for `order` (a Prisma Order row with its
    `items` relation already loaded -- callers must fetch with
    include={"items": True}, same as every other order-with-items read in
    this codebase) and returns the raw PDF bytes.

    Deliberately tolerant of missing/None fields (a real Order should
    always have orderNumber/subtotal/taxAmount/totalAmount/items, but this
    is best-effort email-attachment generation, not a billing-critical
    path -- a missing field renders as a blank/zero rather than raising
    and blocking the email send that's calling this).
    """
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title=f"Order Summary {getattr(order, 'orderNumber', '')}",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("InvoiceTitle", parent=styles["Title"], fontSize=20, spaceAfter=2)
    small_right = ParagraphStyle("SmallRight", parent=styles["Normal"], alignment=TA_RIGHT, fontSize=9)
    normal = styles["Normal"]

    elements = []

    # ── Company header ──────────────────────────────────────────────
    elements.append(Paragraph(COMPANY_NAME, title_style))
    elements.append(Paragraph(COMPANY_TAGLINE, normal))
    elements.append(Spacer(1, 10 * mm))

    # ── Order / customer meta ───────────────────────────────────────
    from app.services.customer_snapshot import resolve_order_customer_identity

    identity = resolve_order_customer_identity(order)
    order_number = getattr(order, "orderNumber", "") or ""
    created_at = getattr(order, "createdAt", None)
    date_str = format_ist_date(created_at if isinstance(created_at, datetime) else datetime.now(timezone.utc))

    resolved_name = customer_name or identity["name"] or "N/A"
    resolved_email = customer_email or identity["email"]
    resolved_company = identity["company"]
    resolved_phone = identity["phone"]
    resolved_address = identity["formatted_address"]

    meta_table_data = [
        ["Order summary for:", order_number],
        ["Date:", date_str],
        ["Customer:", resolved_name],
    ]
    if resolved_company:
        meta_table_data.append(["Company:", resolved_company])
    if resolved_email:
        meta_table_data.append(["Email:", resolved_email])
    if resolved_phone:
        meta_table_data.append(["Phone:", resolved_phone])
    if resolved_address:
        meta_table_data.append(["Delivery address:", resolved_address])

    meta_table = Table(meta_table_data, colWidths=[35 * mm, 120 * mm])
    meta_table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 10),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    elements.append(meta_table)
    elements.append(Spacer(1, 8 * mm))

    # ── Itemized parts table ────────────────────────────────────────
    header = ["Part", "Material", "Qty", "Unit Price", "Total"]
    rows = [header]
    items = list(getattr(order, "items", None) or [])
    for item in items:
        part_name = getattr(item, "fileName", None) or "Unnamed part"
        material = getattr(item, "materialName", None) or "N/A"
        process = getattr(item, "processName", None)
        material_label = f"{material} ({process})" if process else material
        qty = getattr(item, "quantity", 0) or 0
        unit_price = rupees_of(item, "unitPrice")
        total_price = rupees_of(item, "totalPrice")
        rows.append([part_name, material_label, str(qty), _money(unit_price), _money(total_price)])

    if len(rows) == 1:
        rows.append(["(no items)", "", "", "", ""])

    items_table = Table(rows, colWidths=[60 * mm, 55 * mm, 15 * mm, 25 * mm, 25 * mm], repeatRows=1)
    items_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f2937")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
                ("ALIGN", (2, 0), (-1, 0), "RIGHT"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#d1d5db")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f9fafb")]),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    elements.append(items_table)
    elements.append(Spacer(1, 8 * mm))

    # ── Totals ───────────────────────────────────────────────────────
    # Read from the paise columns: the amounts the payment was taken for (#449 M2).
    subtotal = rupees_of(order, "subtotal")
    tax_amount = rupees_of(order, "taxAmount")
    delivery_cost = rupees_of(order, "deliveryCost")
    total_amount = rupees_of(order, "totalAmount")

    adjustments = list(getattr(order, "adjustments", None) or [])
    totals_data = []
    if adjustments:
        parts_total = round(sum(rupees_of(it, "totalPrice") for it in items), 2)
        totals_data.append(["Parts:", _money(parts_total)])
        for adj in adjustments:
            desc = (getattr(adj, "description", None) if not isinstance(adj, dict) else adj.get("description")) or "Adjustment"
            amt = rupees_of(adj, "amount") if not isinstance(adj, dict) else float(adj.get("amount") or 0.0)
            formatted_amt = f"-{_money(abs(amt))}" if amt < 0 else _money(amt)
            totals_data.append([f"{desc}:", formatted_amt])

    totals_data.extend([
        ["Subtotal:", _money(subtotal)],
        ["GST:", _money(tax_amount)],
        ["Delivery:", _money(delivery_cost)],
        ["Total:", _money(total_amount)],
    ])
    totals_table = Table(totals_data, colWidths=[130 * mm, 30 * mm], hAlign="RIGHT")
    totals_table.setStyle(
        TableStyle(
            [
                ("FONTSIZE", (0, 0), (-1, -1), 10),
                ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, -1), (-1, -1), 12),
                ("LINEABOVE", (0, -1), (-1, -1), 0.75, colors.HexColor("#1f2937")),
                ("TOPPADDING", (0, -1), (-1, -1), 6),
            ]
        )
    )
    elements.append(totals_table)
    elements.append(Spacer(1, 10 * mm))
    elements.append(Paragraph("Thank you for choosing Fracktal Works.", small_right))

    doc.build(elements)
    return buffer.getvalue()
