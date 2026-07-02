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
import { Download, RefreshCw, Zap, ArrowRight, Eye, X, Calculator, AlertCircle, Loader2, ScanLine, Clock, Layers, Scale } from 'lucide-react';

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

  const [pricing, setPricing]             = useState<PricingBreakdownType | null>(null);
  const [slicerData, setSlicerData]       = useState<SlicerAnalysisResult | null>(null);
  const [isAnalyzing, setIsAnalyzing]     = useState(false);
  const [isCalculating, setIsCalculating] = useState(false);
  const [analyzeError, setAnalyzeError]   = useState<string | null>(null);
  const [calcError, setCalcError]         = useState<string | null>(null);
  const [show3D, setShow3D]               = useState(false);

  /** All required config fields have been selected */
  const isReadyToAnalyze =
    rawFile &&
    selectedMaterial &&
    selectedProcess &&
    selectedInfill &&
    selectedPrecision &&
    selectedPrinter;

  // ── Step 1: Analyze (slicer service) ──────────────────────────────
  const handleAnalyze = async () => {
    if (!isReadyToAnalyze) return;

    setIsAnalyzing(true);
    setAnalyzeError(null);
    setSlicerData(null);
    setPricing(null);
    setCalcError(null);

    try {
      const layerHeight = selectedPrecision.layerHeight;
      const qualityType = LAYER_QUALITY_MAP[layerHeight] ?? 'normal';

      const analysis = await analyzeFile({
        file:          rawFile,
        infillPercent: selectedInfill.percentage,
        layerHeight,
        qualityType,
        supportEnabled: true,
      });

      setSlicerData(analysis);
    } catch (err: any) {
      const msg =
        err?.response?.data?.detail ??
        err?.message ??
        'Slicer service unavailable. Is it running on port 8003?';
      setAnalyzeError(msg);
    } finally {
      setIsAnalyzing(false);
    }
  };

  // ── Step 2: Calculate Price (pricing engine) ───────────────────────
  const handleCalculate = async () => {
    if (!slicerData || !isReadyToAnalyze) return;

    setIsCalculating(true);
    setCalcError(null);
    setPricing(null);

    try {
      const precisionId = PRECISION_ID_MAP[selectedPrecision.name] ?? 'standard';

      const result = await calculatePrice({
        geometry: slicerData.geometry,
        slicer:   slicerData.slicer,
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
        'An unexpected error occurred. Is the pricing engine running?';
      setCalcError(msg);
    } finally {
      setIsCalculating(false);
    }
  };

  const handleReset = () => {
    setPricing(null);
    setSlicerData(null);
    setAnalyzeError(null);
    setCalcError(null);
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
              <button onClick={handleReset} className="btn-secondary group" disabled={isAnalyzing || isCalculating}>
                <RefreshCw className="h-4 w-4 group-hover:rotate-180 transition-transform duration-500" />
                Start Over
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
                  onChange={(v) => { setSelectedProcess(v); setSlicerData(null); setPricing(null); }}
                />
              </div>

              {/* Material Selection */}
              <div className="card-industrial p-5 animate-fade-in" style={{ animationDelay: '200ms' }}>
                <ConfigSelector
                  label="Material"
                  options={mockMaterials}
                  value={selectedMaterial}
                  onChange={(m) => { setSelectedMaterial(m); setSlicerData(null); setPricing(null); setCalcError(null); }}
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
                    onChange={(v) => { setSelectedInfill(v); setSlicerData(null); setPricing(null); setCalcError(null); }}
                  />
                </div>
                <div className="card-industrial p-5 animate-fade-in" style={{ animationDelay: '300ms' }}>
                  <ConfigSelector
                    label="Precision"
                    options={mockPrecisions}
                    value={selectedPrecision}
                    onChange={(v) => { setSelectedPrecision(v); setSlicerData(null); setPricing(null); setCalcError(null); }}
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

              {/* ── Step 1: Analyze Button ──────────────────────────── */}
              <div className="animate-fade-in" style={{ animationDelay: '420ms' }}>
                <button
                  id="btn-analyze-part"
                  onClick={handleAnalyze}
                  disabled={!isReadyToAnalyze || isAnalyzing || isCalculating}
                  className={[
                    'w-full flex items-center justify-center gap-3 rounded-xl px-6 py-4 font-semibold text-base transition-all duration-300',
                    isReadyToAnalyze && !isAnalyzing && !isCalculating
                      ? 'bg-cyan-600 text-white hover:bg-cyan-500 shadow-[0_0_20px_rgba(6,182,212,0.3)] hover:-translate-y-0.5 active:translate-y-0'
                      : 'bg-muted text-muted-foreground cursor-not-allowed opacity-60',
                  ].join(' ')}
                >
                  {isAnalyzing ? (
                    <>
                      <Loader2 className="h-5 w-5 animate-spin" />
                      Slicing &amp; Analyzing…
                    </>
                  ) : slicerData ? (
                    <>
                      <RefreshCw className="h-5 w-5" />
                      Re-Analyze Part
                    </>
                  ) : (
                    <>
                      <ScanLine className="h-5 w-5" />
                      Analyze Part
                    </>
                  )}
                </button>
                {!isReadyToAnalyze && !isAnalyzing && (
                  <p className="text-center text-xs text-muted-foreground mt-2">
                    Select all options above to enable analysis
                  </p>
                )}
              </div>

              {/* Analyze Error */}
              {analyzeError && (
                <div className="flex items-start gap-3 rounded-xl border border-destructive/30 bg-destructive/10 p-4 animate-fade-in">
                  <AlertCircle className="h-5 w-5 text-destructive shrink-0 mt-0.5" />
                  <div>
                    <p className="text-sm font-medium text-destructive">Analysis failed</p>
                    <p className="text-xs text-destructive/80 mt-1">{analyzeError}</p>
                  </div>
                </div>
              )}

              {/* ── Slicer Output Summary ─────────────────────────── */}
              {slicerData && (
                <div className="card-industrial p-4 animate-fade-in border border-cyan-500/20 bg-cyan-500/5">
                  <p className="text-xs font-semibold text-cyan-400 uppercase tracking-wider mb-3 flex items-center gap-1.5">
                    <ScanLine className="h-3.5 w-3.5" />
                    Slicer Output
                  </p>
                  <div className="grid grid-cols-3 gap-3 text-xs">
                    <div className="flex flex-col items-center bg-background/60 rounded-lg px-2 py-2">
                      <span className="text-muted-foreground flex items-center gap-1 mb-1">
                        <Clock className="h-3 w-3" /> Print Time
                      </span>
                      <span className="font-mono text-foreground font-semibold">
                        {Math.floor(slicerData.slicer.printTimeSeconds / 3600)}h{' '}
                        {Math.floor((slicerData.slicer.printTimeSeconds % 3600) / 60)}m
                      </span>
                    </div>
                    <div className="flex flex-col items-center bg-background/60 rounded-lg px-2 py-2">
                      <span className="text-muted-foreground flex items-center gap-1 mb-1">
                        <Scale className="h-3 w-3" /> Filament
                      </span>
                      <span className="font-mono text-foreground font-semibold">
                        {slicerData.slicer.filamentGrams.toFixed(1)}g
                      </span>
                    </div>
                    <div className="flex flex-col items-center bg-background/60 rounded-lg px-2 py-2">
                      <span className="text-muted-foreground flex items-center gap-1 mb-1">
                        <Layers className="h-3 w-3" /> Layers
                      </span>
                      <span className="font-mono text-foreground font-semibold">
                        {slicerData.slicer.layers}
                      </span>
                    </div>
                  </div>
                </div>
              )}

              {/* ── Step 2: Calculate Price Button ───────────────── */}
              {slicerData && (
                <div className="animate-fade-in">
                  <button
                    id="btn-calculate-price"
                    onClick={handleCalculate}
                    disabled={isCalculating || isAnalyzing}
                    className={[
                      'w-full flex items-center justify-center gap-3 rounded-xl px-6 py-4 font-semibold text-base transition-all duration-300',
                      !isCalculating && !isAnalyzing
                        ? 'bg-primary text-primary-foreground hover:bg-primary/90 shadow-glow hover:shadow-glow/80 hover:-translate-y-0.5 active:translate-y-0'
                        : 'bg-muted text-muted-foreground cursor-not-allowed opacity-60',
                    ].join(' ')}
                  >
                    {isCalculating ? (
                      <>
                        <Loader2 className="h-5 w-5 animate-spin" />
                        Calculating Price…
                      </>
                    ) : (
                      <>
                        <Calculator className="h-5 w-5" />
                        Calculate Price
                      </>
                    )}
                  </button>
                </div>
              )}

              {/* Calculation Error */}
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
