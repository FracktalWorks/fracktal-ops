"""
Manual Invoice PDF Generation Test Script
==========================================
Generates a sample PDF invoice using the backend invoice service
and saves it to apps/backend/uploads/sample_invoice.pdf for inspection.
"""

from app.invoices import render_invoice_html, generate_pdf_bytes_from_html
from pathlib import Path

def main():
    sample_context = {
        "invoice_number": "INV-2026-0001",
        "date": "2026-08-22",
        "due_date": "2026-08-29",
        "quote_id": "FW-SAMPLE-QUOTE-888",
        "order_number": "FW-ORD-101",
        "project_name": "Prototyping Housing",
        "payment_method": "Razorpay Online",
        "payment_status": "Paid",
        "bill_to": {
            "name": "Acme Innovations Ltd",
            "company": "Acme Group",
            "email": "purchasing@acme.com",
            "phone": "+91 98765 43210",
            "address": "123 Industrial Area, Phase 2",
            "city": "Bengaluru",
            "state": "Karnataka",
            "pincode": "560001"
        },
        "rows": [
            {
                "description": "Enclosure Top Cover (STL)",
                "details": "FDM • Tough PLA • Black • 20% infill",
                "qty": 5,
                "unit_price": 450.00,
                "total": 2250.00
            },
            {
                "description": "Custom Mounting Bracket",
                "details": "FDM • PETG • Clear • High Precision",
                "qty": 2,
                "unit_price": 850.00,
                "total": 1700.00
            }
        ],
        "subtotal": 3950.00,
        "shipping_price": 150.00,
        "tax_amount": 711.00,
        "total_amount": 4811.00,
        "notes": "Thank you for partnering with Fracktal Works! Goods once sold cannot be returned without prior RMA approval."
    }

    print("1. Rendering Jinja2 Invoice HTML...")
    html = render_invoice_html(sample_context)

    print("2. Converting HTML to PDF bytes...")
    pdf_bytes = generate_pdf_bytes_from_html(html)

    output_dir = Path("uploads")
    output_dir.mkdir(exist_ok=True)
    output_file = output_dir / "sample_invoice.pdf"

    with open(output_file, "wb") as f:
        f.write(pdf_bytes)

    print(f"\n[SUCCESS] Generated PDF invoice ({len(pdf_bytes)} bytes) saved to:")
    print(f"   {output_file.resolve()}")

if __name__ == "__main__":
    main()
