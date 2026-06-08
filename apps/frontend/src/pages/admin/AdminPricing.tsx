import { useState } from 'react';
import { Code2, Play, CheckCircle, AlertCircle, Save } from 'lucide-react';
import { cn } from '@/lib/utils';

const defaultPricingCode = `// Pricing Equation
// Available variables: volume, surfaceArea, material, infill, precision, quantity

function calculatePrice(params) {
  const { volume, surfaceArea, material, infill, precision, quantity } = params;
  
  // Material cost
  const materialCost = volume * material.pricePerGram * material.density; // using material density
  
  // Machine time cost (based on volume and precision)
  const printTime = volume * (1 / precision.layerHeight) * 0.001;
  const machineTimeCost = printTime * 150; // ₹150/hour
  
  // Support cost estimate
  const supportCost = surfaceArea * 0.02;
  
  // Startup cost
  const startupCost = 100;
  
  // Calculate base price
  const baseCost = materialCost + machineTimeCost + supportCost + startupCost;
  
  // Apply margin
  const margin = baseCost * 0.35;
  const unitPrice = baseCost + margin;
  
  // Quantity discount
  const discount = quantity >= 10 ? 0.1 : quantity >= 5 ? 0.05 : 0;
  const finalUnitPrice = unitPrice * (1 - discount);
  
  return {
    unitPrice: Math.round(finalUnitPrice),
    totalPrice: Math.round(finalUnitPrice * quantity),
    breakdown: {
      materialCost: Math.round(materialCost),
      machineTimeCost: Math.round(machineTimeCost),
      supportCost: Math.round(supportCost),
      startupCost,
      margin: Math.round(margin),
    }
  };
}`;

export default function AdminPricing() {
  const [code, setCode] = useState(defaultPricingCode);
  const [isValid, setIsValid] = useState(true);
  const [testResult, setTestResult] = useState<string | null>(null);

  const handleValidate = () => {
    try {
      // Basic syntax check
      new Function(code);
      setIsValid(true);
      setTestResult('Syntax valid! Ready to save.');
    } catch (error: any) {
      setIsValid(false);
      setTestResult(`Error: ${error.message}`);
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
            <Code2 className="h-5 w-5 text-primary" />
          </div>
          <div>
            <h1 className="text-3xl font-bold text-foreground">Pricing Engine</h1>
            <p className="text-muted-foreground">
              Configure the pricing calculation equation
            </p>
          </div>
        </div>
        <div className="flex gap-3">
          <button onClick={handleValidate} className="btn-secondary">
            <Play className="h-4 w-4" />
            Validate
          </button>
          <button className="btn-primary" disabled={!isValid}>
            <Save className="h-4 w-4" />
            Save Changes
          </button>
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        {/* Code Editor */}
        <div className="lg:col-span-2 space-y-4">
          <div className="card-industrial overflow-hidden">
            <div className="p-4 border-b border-border flex items-center justify-between">
              <h2 className="font-semibold text-foreground">Pricing Equation</h2>
              <div className="flex items-center gap-2">
                {isValid ? (
                  <span className="flex items-center gap-1 text-xs text-success">
                    <CheckCircle className="h-3 w-3" />
                    Valid
                  </span>
                ) : (
                  <span className="flex items-center gap-1 text-xs text-destructive">
                    <AlertCircle className="h-3 w-3" />
                    Invalid
                  </span>
                )}
              </div>
            </div>
            <div className="p-4">
              <textarea
                value={code}
                onChange={(e) => setCode(e.target.value)}
                className="w-full h-[500px] font-mono text-sm bg-slate-900 text-slate-100 p-4 rounded-lg border border-slate-700 focus:outline-none focus:ring-2 focus:ring-primary resize-none"
                spellCheck={false}
              />
            </div>
            {testResult && (
              <div
                className={cn(
                  'p-4 border-t border-border',
                  isValid ? 'bg-success/10' : 'bg-destructive/10'
                )}
              >
                <p className={cn('text-sm', isValid ? 'text-success' : 'text-destructive')}>
                  {testResult}
                </p>
              </div>
            )}
          </div>
        </div>

        {/* Variables Reference */}
        <div className="space-y-4">
          <div className="card-industrial p-5 space-y-4">
            <h2 className="font-semibold text-foreground">Available Variables</h2>
            <div className="space-y-3 text-sm">
              <div>
                <p className="font-mono text-primary">volume</p>
                <p className="text-xs text-muted-foreground">Part volume in cm³</p>
              </div>
              <div>
                <p className="font-mono text-primary">surfaceArea</p>
                <p className="text-xs text-muted-foreground">Surface area in cm²</p>
              </div>
              <div>
                <p className="font-mono text-primary">material</p>
                <p className="text-xs text-muted-foreground">
                  Material object with pricePerGram, density
                </p>
              </div>
              <div>
                <p className="font-mono text-primary">infill</p>
                <p className="text-xs text-muted-foreground">Infill object with percent</p>
              </div>
              <div>
                <p className="font-mono text-primary">precision</p>
                <p className="text-xs text-muted-foreground">
                  Precision object with layerHeight
                </p>
              </div>
              <div>
                <p className="font-mono text-primary">quantity</p>
                <p className="text-xs text-muted-foreground">Number of parts</p>
              </div>
            </div>
          </div>

          <div className="card-industrial p-5 space-y-4">
            <h2 className="font-semibold text-foreground">Expected Return</h2>
            <div className="font-mono text-xs bg-slate-900 text-slate-300 p-3 rounded-lg">
              <pre>{`{
  unitPrice: number,
  totalPrice: number,
  breakdown: {
    materialCost: number,
    machineTimeCost: number,
    supportCost: number,
    startupCost: number,
    margin: number
  }
}`}</pre>
            </div>
          </div>

          <div className="card-industrial p-4 bg-amber-500/10 border-amber-500/20">
            <p className="text-sm text-amber-500">
              <strong>Note:</strong> Changes to the pricing equation will affect all new
              quotes. Existing quotes will not be recalculated.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
