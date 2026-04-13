import { MainLayout } from '@/components/layout/MainLayout';
import { Code2, Play, Save, RotateCcw, AlertCircle, CheckCircle } from 'lucide-react';

const defaultPricingEquation = `// Fracktal OPS Pricing Engine
// Variables available: material, printer, slicerOutput, quantity

const materialCost = (slicerOutput.filamentGrams / 1000) * material.costPerKg;
const printTimeHours = slicerOutput.printTimeSeconds / 3600;
const machineTimeCost = printTimeHours * printer.costPerHour;
const supportCost = (slicerOutput.supportVolumeMm3 / 1000) * material.costPerKg * material.supportFactor;
const startupCost = 10; // Fixed startup cost

const subtotal = (materialCost + machineTimeCost + supportCost + startupCost) * quantity;
const margin = subtotal * 0.25; // 25% margin
const totalPrice = subtotal + margin;
const unitPrice = totalPrice / quantity;

return {
  materialCost,
  machineTimeCost,
  supportCost,
  startupCost,
  margin,
  unitPrice,
  totalPrice,
};`;

export default function AdminPricing() {
  return (
    <MainLayout>
      <div className="space-y-6">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-3xl font-bold text-foreground">Pricing Engine</h1>
            <p className="mt-1 text-muted-foreground">
              Configure the pricing equation used for quote calculations
            </p>
          </div>
          <div className="flex gap-3">
            <button className="btn-secondary">
              <RotateCcw className="h-4 w-4" />
              Reset to Default
            </button>
            <button className="btn-primary">
              <Save className="h-4 w-4" />
              Save Changes
            </button>
          </div>
        </div>

        <div className="grid gap-6 lg:grid-cols-3">
          {/* Code Editor */}
          <div className="lg:col-span-2 space-y-4">
            <div className="card-industrial overflow-hidden">
              <div className="flex items-center justify-between border-b border-border px-4 py-3">
                <div className="flex items-center gap-2">
                  <Code2 className="h-4 w-4 text-primary" />
                  <span className="font-medium text-foreground">pricing-equation.js</span>
                </div>
                <button className="btn-secondary text-xs py-1.5 px-3">
                  <Play className="h-3 w-3" />
                  Test Run
                </button>
              </div>
              <div className="p-4">
                <textarea
                  defaultValue={defaultPricingEquation}
                  className="w-full h-[400px] bg-background font-mono text-sm text-foreground p-4 rounded-lg border border-border focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary resize-none"
                  spellCheck={false}
                />
              </div>
            </div>

            {/* Validation Status */}
            <div className="card-industrial p-4">
              <div className="flex items-center gap-3">
                <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-success/10">
                  <CheckCircle className="h-4 w-4 text-success" />
                </div>
                <div>
                  <p className="font-medium text-foreground">Equation Valid</p>
                  <p className="text-sm text-muted-foreground">
                    Last validated: Just now • Version 1.0
                  </p>
                </div>
              </div>
            </div>
          </div>

          {/* Variables Reference */}
          <div className="space-y-4">
            <div className="card-industrial p-5">
              <h3 className="font-semibold text-foreground mb-4">Available Variables</h3>
              <div className="space-y-4 text-sm">
                <div>
                  <p className="font-mono text-primary">material</p>
                  <ul className="mt-1 space-y-1 text-muted-foreground">
                    <li>• costPerKg</li>
                    <li>• density</li>
                    <li>• speedFactor</li>
                    <li>• supportFactor</li>
                  </ul>
                </div>
                <div>
                  <p className="font-mono text-primary">printer</p>
                  <ul className="mt-1 space-y-1 text-muted-foreground">
                    <li>• costPerHour</li>
                    <li>• nozzleDiameter</li>
                    <li>• buildVolume</li>
                  </ul>
                </div>
                <div>
                  <p className="font-mono text-primary">slicerOutput</p>
                  <ul className="mt-1 space-y-1 text-muted-foreground">
                    <li>• printTimeSeconds</li>
                    <li>• filamentGrams</li>
                    <li>• supportVolumeMm3</li>
                    <li>• layers</li>
                    <li>• volumeMm3</li>
                    <li>• surfaceAreaMm2</li>
                  </ul>
                </div>
                <div>
                  <p className="font-mono text-primary">quantity</p>
                  <p className="mt-1 text-muted-foreground">Number of units</p>
                </div>
              </div>
            </div>

            <div className="card-industrial p-5">
              <div className="flex items-start gap-3">
                <AlertCircle className="h-5 w-5 text-warning shrink-0 mt-0.5" />
                <div>
                  <p className="font-medium text-foreground">Sandbox Execution</p>
                  <p className="text-sm text-muted-foreground mt-1">
                    Pricing equations run in an isolated sandbox for security. 
                    Only approved variables are accessible.
                  </p>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </MainLayout>
  );
}
