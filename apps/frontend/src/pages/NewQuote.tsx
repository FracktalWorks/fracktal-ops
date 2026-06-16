import { useState } from 'react';
import { MainLayout } from '@/components/layout/MainLayout';
import { FileUploader } from '@/components/quote/FileUploader';
import { ModelViewer } from '@/components/quote/ModelViewer';
import { ConfigSelector } from '@/components/quote/ConfigSelector';
import { PricingBreakdown } from '@/components/quote/PricingBreakdown';
import { QuantityInput } from '@/components/quote/QuantityInput';
import { useQuoteStore } from '@/store/quoteStore';
import { mockMaterials, mockProcesses, mockInfills, mockPrecisions, mockPrinters } from '@/lib/mockData';
import { analyzeFile, calculatePrice } from '@/lib/api';
import type { PricingBreakdown as PricingBreakdownType, Material, SlicerAnalysisResult } from '@/types';
import { Download, RefreshCw, Zap, ArrowRight, Eye, X, Calculator, AlertCircle, Loader2 } from 'lucide-react';

/** Maps precision name → pricing-engine precisionId */
const PRECISION_ID_MAP: Record<string, string> = {
  Draft:    'draft',
  Standard: 'standard',
  Fine:     'high',
  Ultra:    'high',
};

/** Maps precision layerHeight (mm) → slicer qualityType */
const LAYER_QUALITY_MAP: Record<number, string> = {
  0.3:  'draft',
  0.2:  'normal',
  0.1:  'high',
  0.05: 'high',
};

export default function NewQuote() {
  const {
    uploadedFile,
    rawFile,
    selectedMaterial,
    selectedProcess,
    selectedInfill,
    selectedPrecision,
    selectedPrinter,
    quantity,
    setSelectedMaterial,
    setSelectedProcess,
    setSelectedInfill,
    setSelectedPrecision,
    setSelectedPrinter,
  } = useQuoteStore();

  const [pricing, setPricing]         = useState<PricingBreakdownType | null>(null);
  const [slicerData, setSlicerData]   = useState<SlicerAnalysisResult | null>(null);
  const [isCalculating, setIsCalculating] = useState(false);
  const [calcError, setCalcError]     = useState<string | null>(null);
  const [show3D, setShow3D]           = useState(false);

  /** All required config fields have been selected */
  const isReadyToCalculate =
    rawFile &&
    selectedMaterial &&
    selectedProcess &&
    selectedInfill &&
    selectedPrecision &&
    selectedPrinter;

  const handleCalculate = async () => {
    if (!isReadyToCalculate) return;

    setIsCalculating(true);
    setCalcError(null);
    setPricing(null);
    setSlicerData(null);

    try {
      // ── Step 1: send STL to slicer-service /analyze ──────────────────────
      const layerHeight  = selectedPrecision.layerHeight;
      const qualityType  = LAYER_QUALITY_MAP[layerHeight] ?? 'normal';

      const analysis = await analyzeFile({
        file:          rawFile,
        infillPercent: selectedInfill.percentage,
        layerHeight,
        qualityType,
        supportEnabled: true, // always compute support volume for pricing
      });

      setSlicerData(analysis);

      // ── Step 2: merge analysis + user config → /calculate ────────────────
      const precisionId = PRECISION_ID_MAP[selectedPrecision.name] ?? 'standard';

      const result = await calculatePrice({
        geometry: analysis.geometry,
        slicer:   analysis.slicer,
        config: {
          materialId:    selectedMaterial.name,
          infillPercent: selectedInfill.percentage,
          precisionId,
          quantity,
        },
      });

      setPricing(result);
    } catch (err: any) {
      const msg =
        err?.response?.data?.detail ??
        err?.message ??
        'An unexpected error occurred. Are both microservices running?';
      setCalcError(msg);
    } finally {
      setIsCalculating(false);
    }
  };

  const handleRecalculate = () => {
    setPricing(null);
    setSlicerData(null);
    setCalcError(null);
    handleCalculate();
  };

  return (
    <MainLayout>
      <div className="space-y-6">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div className="animate-fade-in">
            <div className="flex items-center gap-3 mb-1">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
                <Zap className="h-5 w-5 text-primary" />
              </div>
              <h1 className="text-3xl font-bold text-foreground">New Quote</h1>
            </div>
            <p className="text-muted-foreground ml-[52px]">
              Upload a 3D model to generate an instant quote
            </p>
          </div>
          {pricing && (
            <div className="flex gap-3 animate-fade-in">
              <button onClick={handleRecalculate} className="btn-secondary group" disabled={isCalculating}>
                <RefreshCw className="h-4 w-4 group-hover:rotate-180 transition-transform duration-500" />
                Recalculate
              </button>
              <button className="btn-primary group">
                <Download className="h-4 w-4" />
                Export PDF
                <ArrowRight className="h-4 w-4 opacity-0 -ml-2 group-hover:opacity-100 group-hover:ml-0 transition-all" />
              </button>
            </div>
          )}
        </div>

        {/* Upload Section - Only show when no file */}
        {!uploadedFile && (
          <div className="animate-fade-in">
            <FileUploader />
          </div>
        )}

        {/* Main Content */}
        {uploadedFile && (
          <div className="grid gap-6 lg:grid-cols-2">
            {/* Left Column - 3D Viewer */}
            <div className="space-y-4 animate-fade-in" style={{ animationDelay: '100ms' }}>
              <ModelViewer
                className="h-[520px]"
                fileUrl={uploadedFile.url}
                fileName={uploadedFile.name}
                materialDensity={selectedMaterial?.density}
              />
              <div className="flex gap-2">
                <button
                  onClick={() => setShow3D(true)}
                  className="btn-primary flex items-center"
                  aria-label="View 3D model in fullscreen"
                >
                  <Eye className="h-4 w-4 mr-2" />
                  View 3D
                </button>
              </div>
              <FileUploader />
            </div>

            {/* Right Column - Configuration */}
            <div className="space-y-4">
              {/* Process Selection */}
              <div className="card-industrial p-5 animate-fade-in" style={{ animationDelay: '150ms' }}>
                <ConfigSelector
                  label="Process"
                  options={mockProcesses}
                  value={selectedProcess}
                  onChange={setSelectedProcess}
                />
              </div>

              {/* Material Selection */}
              <div className="card-industrial p-5 animate-fade-in" style={{ animationDelay: '200ms' }}>
                <ConfigSelector
                  label="Material"
                  options={mockMaterials}
                  value={selectedMaterial}
                  onChange={(m) => { setSelectedMaterial(m); setPricing(null); setCalcError(null); }}
                  renderExtra={(material: Material) => (
                    <span className="text-xs font-mono text-primary/80 bg-primary/10 px-2 py-0.5 rounded">
                      ₹{material.costPerKg}/kg
                    </span>
                  )}
                />
              </div>

              {/* Infill & Precision */}
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="card-industrial p-5 animate-fade-in" style={{ animationDelay: '250ms' }}>
                  <ConfigSelector
                    label="Infill"
                    options={mockInfills}
                    value={selectedInfill}
                    onChange={(v) => { setSelectedInfill(v); setPricing(null); setCalcError(null); }}
                  />
                </div>
                <div className="card-industrial p-5 animate-fade-in" style={{ animationDelay: '300ms' }}>
                  <ConfigSelector
                    label="Precision"
                    options={mockPrecisions}
                    value={selectedPrecision}
                    onChange={(v) => { setSelectedPrecision(v); setPricing(null); setCalcError(null); }}
                  />
                </div>
              </div>

              {/* Printer Selection */}
              <div className="card-industrial p-5 animate-fade-in" style={{ animationDelay: '350ms' }}>
                <ConfigSelector
                  label="Printer"
                  options={mockPrinters}
                  value={selectedPrinter}
                  onChange={setSelectedPrinter}
                />
              </div>

              {/* Quantity */}
              <div className="card-industrial p-5 animate-fade-in" style={{ animationDelay: '400ms' }}>
                <QuantityInput />
              </div>

              {/* ── Calculate Button ─────────────────────────────────────── */}
              <div className="animate-fade-in" style={{ animationDelay: '420ms' }}>
                <button
                  id="btn-calculate-price"
                  onClick={handleCalculate}
                  disabled={!isReadyToCalculate || isCalculating}
                  className={[
                    'w-full flex items-center justify-center gap-3 rounded-xl px-6 py-4 font-semibold text-base transition-all duration-300',
                    isReadyToCalculate && !isCalculating
                      ? 'bg-primary text-primary-foreground hover:bg-primary/90 shadow-glow hover:shadow-glow/80 hover:-translate-y-0.5 active:translate-y-0'
                      : 'bg-muted text-muted-foreground cursor-not-allowed opacity-60',
                  ].join(' ')}
                >
                  {isCalculating ? (
                    <>
                      <Loader2 className="h-5 w-5 animate-spin" />
                      Analyzing &amp; Calculating…
                    </>
                  ) : (
                    <>
                      <Calculator className="h-5 w-5" />
                      Calculate Price
                    </>
                  )}
                </button>
                {!isReadyToCalculate && !isCalculating && (
                  <p className="text-center text-xs text-muted-foreground mt-2">
                    Select all options above to enable pricing
                  </p>
                )}
              </div>

              {/* Error Banner */}
              {calcError && (
                <div className="flex items-start gap-3 rounded-xl border border-destructive/30 bg-destructive/10 p-4 animate-fade-in">
                  <AlertCircle className="h-5 w-5 text-destructive shrink-0 mt-0.5" />
                  <div>
                    <p className="text-sm font-medium text-destructive">Calculation failed</p>
                    <p className="text-xs text-destructive/80 mt-1">{calcError}</p>
                  </div>
                </div>
              )}

              {/* Pricing */}
              <div className="animate-fade-in" style={{ animationDelay: '450ms' }}>
                <PricingBreakdown
                  pricing={pricing}
                  quantity={quantity}
                  isLoading={isCalculating}
                  slicerData={slicerData}
                />
              </div>
            </div>
          </div>
        )}
      </div>

      {/* 3D Fullscreen Modal */}
      {show3D && uploadedFile && (
        <div className="fixed inset-0 z-50 flex items-center justify-center">
          <div className="absolute inset-0 bg-black/60 backdrop-blur-md" onClick={() => setShow3D(false)} />
          <div className="relative w-[95vw] md:w-[85vw] max-w-4xl h-[60vh] md:h-[80vh] max-h-[750px] bg-background rounded-xl border border-border shadow-2xl overflow-hidden">
            <button
              onClick={() => setShow3D(false)}
              className="absolute top-6 right-6 z-40 p-2 rounded bg-background/80 backdrop-blur hover:bg-muted/70"
            >
              <X className="h-5 w-5" />
            </button>
            <ModelViewer className="w-full h-full" fileUrl={uploadedFile.url} fileName={uploadedFile.name} materialDensity={selectedMaterial?.density} />
          </div>
        </div>
      )}
    </MainLayout>
  );
}
