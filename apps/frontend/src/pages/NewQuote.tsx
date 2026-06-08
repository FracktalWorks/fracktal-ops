import { useState, useEffect } from 'react';
import { MainLayout } from '@/components/layout/MainLayout';
import { FileUploader } from '@/components/quote/FileUploader';
import { ModelViewer } from '@/components/quote/ModelViewer';
import { ConfigSelector } from '@/components/quote/ConfigSelector';
import { PricingBreakdown } from '@/components/quote/PricingBreakdown';
import { QuantityInput } from '@/components/quote/QuantityInput';
import { useQuoteStore } from '@/store/quoteStore';
import { mockMaterials, mockProcesses, mockInfills, mockPrecisions, mockPrinters } from '@/lib/mockData';
import type { PricingBreakdown as PricingBreakdownType, Material } from '@/types';
import { Download, RefreshCw, Zap, ArrowRight, Eye, X } from 'lucide-react';

export default function NewQuote() {
  const {
    uploadedFile,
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

  const [pricing, setPricing] = useState<PricingBreakdownType | null>(null);
  const [isCalculating, setIsCalculating] = useState(false);
  const [show3D, setShow3D] = useState(false);

  // Simulate pricing calculation when selections change
  useEffect(() => {
    if (uploadedFile && selectedMaterial && selectedProcess && selectedInfill && selectedPrecision && selectedPrinter) {
      setIsCalculating(true);
      const timer = setTimeout(() => {
        const volumeCm3 = 15; // simulated volume for mock file
        const pricePerGram = selectedMaterial.costPerKg / 1000;
        const density = selectedMaterial.density;
        
        // Material Cost
        const infillFactor = 0.2 + (selectedInfill.percentage / 100) * 0.8;
        const massGrams = volumeCm3 * density * infillFactor;
        const materialCost = massGrams * pricePerGram * quantity;
        
        // Machine Time Cost (₹100/hr subsequent print hours rate)
        const printTimeHours = volumeCm3 * 0.12 * (0.5 + selectedInfill.percentage / 200) * (0.2 / selectedPrecision.layerHeight);
        const machineTimeCost = printTimeHours * 100 * quantity;
        
        // Support and startup costs
        const supportCost = 10 * quantity;
        const startupCost = 18;
        
        const subtotal = materialCost + machineTimeCost + supportCost + startupCost;
        const margin = subtotal * 0.25;
        
        // Enforce Minimum Operational Cost: ₹100.00 per part
        const rawTotalPrice = subtotal + margin;
        const totalPrice = Math.max(100 * quantity, rawTotalPrice);
        const unitPrice = totalPrice / quantity;

        setPricing({
          materialCost,
          machineTimeCost,
          supportCost,
          startupCost,
          margin,
          unitPrice,
          totalPrice,
        });
        setIsCalculating(false);
      }, 800);

      return () => clearTimeout(timer);
    } else {
      setPricing(null);
    }
  }, [uploadedFile, selectedMaterial, selectedProcess, selectedInfill, selectedPrecision, selectedPrinter, quantity]);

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
              <button className="btn-secondary group">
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
                  onChange={setSelectedMaterial}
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
                    onChange={setSelectedInfill}
                  />
                </div>
                <div className="card-industrial p-5 animate-fade-in" style={{ animationDelay: '300ms' }}>
                  <ConfigSelector
                    label="Precision"
                    options={mockPrecisions}
                    value={selectedPrecision}
                    onChange={setSelectedPrecision}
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

              {/* Pricing */}
              <div className="animate-fade-in" style={{ animationDelay: '450ms' }}>
                <PricingBreakdown
                  pricing={pricing}
                  quantity={quantity}
                  isLoading={isCalculating}
                />
              </div>
            </div>
          </div>
        )}
      </div>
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
