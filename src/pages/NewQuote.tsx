// @ts-nocheck
import { useState, useEffect } from 'react';
import { MainLayout } from '../../apps/frontend/src/components/layout/MainLayout';
import { FileUploader } from '../../apps/frontend/src/components/quote/FileUploader';
import { ModelViewer } from '../../apps/frontend/src/components/quote/ModelViewer';
import { ConfigSelector } from '../../apps/frontend/src/components/quote/ConfigSelector';
import { PricingBreakdown } from '../../apps/frontend/src/components/quote/PricingBreakdown';
import { QuantityInput } from '../../apps/frontend/src/components/quote/QuantityInput';
import { useQuoteStore } from '../../apps/frontend/src/store/quoteStore';
import { mockMaterials, mockProcesses, mockInfills, mockPrecisions, mockPrinters } from '../../apps/frontend/src/lib/mockData';
import type { PricingBreakdown as PricingBreakdownType, Material } from '../../apps/frontend/src/types';
import { Download, RefreshCw, Zap, ArrowRight } from 'lucide-react';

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

  // Simulate pricing calculation when selections change
  useEffect(() => {
    if (uploadedFile && selectedMaterial && selectedProcess && selectedInfill && selectedPrecision && selectedPrinter) {
      setIsCalculating(true);
      const timer = setTimeout(() => {
        // Mock pricing calculation
        const materialCost = (selectedMaterial.costPerKg * 0.042) * quantity;
        const machineTimeCost = selectedPrinter.costPerHour * 2.3 * quantity;
        const supportCost = 5 * quantity;
        const startupCost = 10;
        const subtotal = materialCost + machineTimeCost + supportCost + startupCost;
        const margin = subtotal * 0.25;
        const totalPrice = subtotal + margin;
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
              />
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
                      ${material.costPerKg}/kg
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
    </MainLayout>
  );
}
