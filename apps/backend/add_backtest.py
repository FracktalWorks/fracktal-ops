import sys

with open("app/api/routes/engine_config.py", "r") as f:
    content = f.read()

# Add import if missing
if "from app.services.pricing_engine import calculate_price" not in content:
    content = content.replace("from app.services import config as engine_config", "from app.services import config as engine_config\nfrom app.services.pricing_engine import calculate_price")

if "class BacktestRequest" not in content:
    endpoint_code = """

# ── Back-Test (Task D2) ──────────────────────────────────────────────────────

class BacktestRequest(BaseModel):
    orderItemId: str

@router.post("/backtest")
async def backtest_price(body: BacktestRequest):
    order_item = await db.orderitem.find_unique(
        where={"id": body.orderItemId},
        include={
            "jobItem": {
                "include": {
                    "file": True,
                    "material": True,
                    "precisionOption": True,
                    "infillOption": True
                }
            },
            "order": {
                "include": {
                    "quoteLineItems": {
                        "include": {
                            "process": True,
                            "material": True
                        }
                    }
                }
            }
        }
    )
    if not order_item or not order_item.jobItem:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "OrderItem or JobItem not found")

    file_data = order_item.jobItem.file
    geometry = {
        "volumeMm3": file_data.volumeMm3 or 0.0,
        "surfaceAreaMm2": file_data.surfaceAreaMm2 or 0.0,
        "boundingBox": [file_data.boundingBoxX or 0, file_data.boundingBoxY or 0, file_data.boundingBoxZ or 0],
        "triangleCount": file_data.triangleCount or 0,
        "isManifold": file_data.isManifold or False
    }

    # Match slicer data from QuoteLineItem
    matched_qli = None
    if order_item.order and order_item.order.quoteLineItems:
        for qli in order_item.order.quoteLineItems:
            qli_process = qli.process.name if qli.process else None
            qli_material = qli.material.name if qli.material else None
            if qli_process == order_item.processName and qli_material == order_item.materialName:
                matched_qli = qli
                break

    slicer = {
        "printTimeSeconds": matched_qli.printTimeSeconds if matched_qli else 0.0,
        "filamentGrams": matched_qli.filamentGrams if matched_qli else 0.0,
        "filamentMeters": 0.0,
        "filamentVolumeMm3": (matched_qli.filamentGrams * 1000.0 / 1.24) if matched_qli and matched_qli.filamentGrams else 0.0, # naive fallback
        "layers": matched_qli.layers if matched_qli else 0,
        "supportVolumeMm3": matched_qli.supportVolumeMm3 if matched_qli else 0.0,
        "infillVolumeMm3": matched_qli.infillVolumeMm3 if matched_qli else 0.0,
        "shellVolumeMm3": matched_qli.shellVolumeMm3 if matched_qli else 0.0,
    }

    # Fetch process directly to get ProcessFamily
    process = None
    if matched_qli and matched_qli.process:
        process = matched_qli.process

    config = {
        "materialId": order_item.jobItem.materialId,
        "precisionId": order_item.jobItem.precisionOption.label if order_item.jobItem.precisionOption else "standard",
        "quantity": order_item.quantity,
        "printerId": matched_qli.printerId if matched_qli else None,
        "processId": process.id if process else None,
    }
    
    # We need resolved models to match how the calculate endpoint does it
    resolved_material = order_item.jobItem.material.model_dump() if order_item.jobItem.material else None
    
    resolved_process = None
    if process:
        resolved_process = process.model_dump()
        
    resolved_printer = None
    if matched_qli and matched_qli.printerId:
        p = await db.printer.find_unique(where={"id": matched_qli.printerId})
        if p:
            resolved_printer = p.model_dump()

    resolved_config = await engine_config.get_config()

    payload = {
        "geometry": geometry,
        "slicer": slicer,
        "config": config,
        "resolvedMaterial": resolved_material,
        "resolvedPrinter": resolved_printer,
        "resolvedProcess": resolved_process,
        "resolvedConfig": resolved_config
    }

    try:
        price_data = calculate_price(payload)
        return {
            "oldPrice": order_item.totalPrice,
            "newPrice": price_data["total_price"],
            "breakdown": price_data["break_down"],
            "processBreakdown": price_data.get("processBreakdown")
        }
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to backtest price: {str(e)}",
        )
"""
    with open("app/api/routes/engine_config.py", "a") as f:
        f.write(endpoint_code)

print("Done")
