import os
import httpx
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from models import DFMAnalyzeResponse, GeometryOutput, SlicerOutput
from dfm_logic import run_pre_slice_checks, run_post_slice_checks, evaluate_dfm_report

app = FastAPI(
    title="Fracktal DFM Engine",
    description="Automated Design for Manufacturing (DFM) analysis for 3D printing",
    version="0.1.0"
)

# CORS Setup
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

SLICER_SERVICE_URL = os.getenv("SLICER_SERVICE_URL", "http://localhost:8002")

@app.get("/health")
def health_check():
    return {"status": "ok", "service": "dfm-service"}

@app.post("/analyze", response_model=DFMAnalyzeResponse)
async def analyze_dfm(
    file: UploadFile = File(...),
    printerId: str = Form("fdmprinter"),
    infillPercent: int = Form(20),
    layerHeight: float = Form(0.2),
    qualityType: str = Form("normal"),
    speedPrint: float = Form(None),
    supportEnabled: bool = Form(False),
    materialId: str = Form("PLA"),
):
    if not file.filename.lower().endswith(".stl"):
        raise HTTPException(status_code=400, detail="Only STL files are supported")

    # Read the file content to be able to forward it and run initial checks
    file_content = await file.read()
    
    # 1. Forward to Slicer Service
    slicer_data = None
    geometry_data = None
    
    async with httpx.AsyncClient() as client:
        files_payload = {
            "file": (file.filename, file_content, file.content_type or "application/octet-stream")
        }
        form_data = {
            "printerId": printerId,
            "infillPercent": infillPercent,
            "layerHeight": layerHeight,
            "qualityType": qualityType,
            "supportEnabled": supportEnabled
        }
        if speedPrint is not None:
            form_data["speedPrint"] = speedPrint
            
        try:
            response = await client.post(
                f"{SLICER_SERVICE_URL}/analyze",
                files=files_payload,
                data={k: str(v) for k, v in form_data.items()},
                timeout=300.0
            )
            if response.status_code != 200:
                raise HTTPException(
                    status_code=response.status_code,
                    detail=f"Slicer service error: {response.text}"
                )
            
            slicer_response = response.json()
            geometry_data = GeometryOutput(**slicer_response["geometry"])
            slicer_data = SlicerOutput(**slicer_response["slicer"])
            
        except httpx.RequestError as e:
            raise HTTPException(
                status_code=503,
                detail=f"Failed to communicate with slicer service: {str(e)}"
            )

    # 2. Run DFM checks
    config = {
        "printerId": printerId,
        "infillPercent": infillPercent,
        "layerHeight": layerHeight,
        "qualityType": qualityType,
        "speedPrint": speedPrint,
        "supportEnabled": supportEnabled,
        "materialId": materialId,
    }
    
    pre_checks = run_pre_slice_checks(geometry_data, config)
    post_checks = run_post_slice_checks(slicer_data, geometry_data, config)
    
    # 3. Generate DFM report
    dfm_report = evaluate_dfm_report(
        pre_checks=pre_checks,
        post_checks=post_checks,
        geometry=geometry_data,
        slicer=slicer_data
    )
    
    return DFMAnalyzeResponse(
        geometry=geometry_data,
        slicer=slicer_data,
        dfm=dfm_report
    )

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8005,
        reload=True
    )
