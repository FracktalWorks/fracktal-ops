import { useState } from 'react';
import { cn } from '@/lib/utils';
<<<<<<< HEAD
import type { PricingBreakdown as PricingBreakdownType, SlicerAnalysisResult } from '@/types';
import { ChevronDown, Package, Clock, Layers, Rocket, Percent, Calculator, Sparkles, SquareAsterisk, AlertCircle } from 'lucide-react';
=======
import type { PricingBreakdown as PricingBreakdownType } from '@/types';
import { ChevronDown, ChevronUp, Package, Clock, Layers, Rocket, Percent, Calculator, Sparkles } from 'lucide-react';
>>>>>>> 0e844a61 (first commit)

interface PricingBreakdownProps {
  pricing: PricingBreakdownType | null;
  quantity: number;
  isLoading?: boolean;
<<<<<<< HEAD
  slicerData?: SlicerAnalysisResult | null;
}

export function PricingBreakdown({ pricing, quantity, isLoading, slicerData }: PricingBreakdownProps) {
=======
}

export function PricingBreakdown({ pricing, quantity, isLoading }: PricingBreakdownProps) {
>>>>>>> 0e844a61 (first commit)
  const [showDebug, setShowDebug] = useState(false);

  if (isLoading) {
    return (
      <div className="card-industrial p-6 overflow-hidden relative">
        {/* Shimmer effect */}
        <div className="absolute inset-0 -translate-x-full animate-shimmer bg-gradient-to-r from-transparent via-primary/5 to-transparent" style={{ backgroundSize: '200% 100%' }} />
        
        <div className="space-y-4 relative">
          <div className="flex items-center gap-3">
            <div className="h-8 w-8 bg-muted rounded-lg animate-pulse" />
            <div className="h-5 w-32 bg-muted rounded animate-pulse" />
          </div>
          <div className="space-y-3">
            {[1, 2, 3, 4, 5].map((i) => (
              <div key={i} className="flex justify-between items-center">
                <div className="flex items-center gap-2">
                  <div className="h-4 w-4 bg-muted rounded animate-pulse" />
                  <div className="h-4 w-24 bg-muted rounded animate-pulse" />
                </div>
                <div className="h-4 w-16 bg-muted rounded animate-pulse" />
              </div>
            ))}
          </div>
          <div className="pt-4 border-t border-border space-y-3">
            <div className="flex justify-between">
              <div className="h-4 w-20 bg-muted rounded animate-pulse" />
              <div className="h-5 w-20 bg-muted rounded animate-pulse" />
            </div>
            <div className="flex justify-between">
              <div className="h-5 w-24 bg-muted rounded animate-pulse" />
              <div className="h-8 w-28 bg-primary/20 rounded animate-pulse" />
            </div>
          </div>
        </div>
      </div>
    );
  }

  if (!pricing) {
    return (
      <div className="card-industrial p-6">
        <div className="text-center py-10">
          <div className="mx-auto h-14 w-14 rounded-2xl bg-muted flex items-center justify-center mb-4">
            <Calculator className="h-7 w-7 text-muted-foreground" />
          </div>
          <p className="text-muted-foreground text-sm">
            Select material, process, and configuration to see pricing
          </p>
          <p className="text-xs text-muted-foreground/60 mt-2">
            Prices update automatically as you configure
          </p>
        </div>
      </div>
    );
  }

  const breakdownItems = [
<<<<<<< HEAD
    { icon: Package,        label: 'Material Cost',   value: pricing.material_cost,    color: 'text-blue-400' },
    { icon: Clock,          label: 'Machine Time',    value: pricing.machineTime_price, color: 'text-amber-400' },
    { icon: Layers,         label: 'Support Cost',    value: pricing.support_cost,      color: 'text-purple-400' },
    { icon: Rocket,         label: 'Labor Cost',      value: pricing.labor_cost,        color: 'text-emerald-400' },
    { icon: Percent,        label: 'Margin',          value: pricing.margin_price,      color: 'text-primary' },
=======
    { icon: Package, label: 'Material Cost', value: pricing.materialCost, color: 'text-blue-400' },
    { icon: Clock, label: 'Machine Time', value: pricing.machineTimeCost, color: 'text-amber-400' },
    { icon: Layers, label: 'Support Cost', value: pricing.supportCost, color: 'text-purple-400' },
    { icon: Rocket, label: 'Startup Cost', value: pricing.startupCost, color: 'text-emerald-400' },
    { icon: Percent, label: 'Margin', value: pricing.margin, color: 'text-primary' },
>>>>>>> 0e844a61 (first commit)
  ];

  return (
    <div className="card-industrial overflow-hidden">
      <div className="p-6 space-y-5">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-primary/10">
              <Calculator className="h-4 w-4 text-primary" />
            </div>
            <h3 className="font-semibold text-foreground">Pricing Breakdown</h3>
          </div>
          <Sparkles className="h-4 w-4 text-primary/50" />
        </div>
        
        <div className="space-y-3">
          {breakdownItems.map((item, index) => (
            <div 
              key={item.label} 
              className="flex items-center justify-between py-1 group animate-fade-in"
              style={{ animationDelay: `${index * 50}ms` }}
            >
              <div className="flex items-center gap-3 text-muted-foreground">
                <item.icon className={cn('h-4 w-4', item.color)} />
                <span className="text-sm">{item.label}</span>
              </div>
              <span className="font-mono text-sm text-foreground tabular-nums">
<<<<<<< HEAD
                ₹{item.value.toLocaleString()}
=======
                ${item.value.toFixed(2)}
>>>>>>> 0e844a61 (first commit)
              </span>
            </div>
          ))}
        </div>

        <div className="pt-5 border-t border-border space-y-3">
<<<<<<< HEAD
          {pricing.minimumApplied && (
            <div className="flex items-center gap-2 rounded-lg bg-amber-500/10 border border-amber-500/20 px-3 py-2">
              <AlertCircle className="h-3.5 w-3.5 text-amber-400 shrink-0" />
              <span className="text-xs text-amber-400">Minimum price floor applied</span>
            </div>
          )}
          <div className="flex items-center justify-between">
            <span className="text-sm text-muted-foreground">Unit Price</span>
            <span className="font-mono font-semibold text-foreground">
              ₹{pricing.unit_price.toLocaleString('en-IN', { maximumFractionDigits: 2 })}
=======
          <div className="flex items-center justify-between">
            <span className="text-sm text-muted-foreground">Unit Price</span>
            <span className="font-mono font-semibold text-foreground">
              ${pricing.unitPrice.toFixed(2)}
>>>>>>> 0e844a61 (first commit)
            </span>
          </div>
          <div className="flex items-center justify-between">
            <span className="font-medium text-foreground">
              Total <span className="text-muted-foreground font-normal">({quantity} {quantity === 1 ? 'unit' : 'units'})</span>
            </span>
            <div className="relative">
              <span className="font-mono font-bold text-gradient text-2xl">
<<<<<<< HEAD
                ₹{pricing.total_price.toLocaleString('en-IN', { maximumFractionDigits: 2 })}
=======
                ${pricing.totalPrice.toFixed(2)}
>>>>>>> 0e844a61 (first commit)
              </span>
              <div className="absolute -inset-2 bg-primary/10 blur-xl rounded-full -z-10" />
            </div>
          </div>
        </div>
      </div>

<<<<<<< HEAD
      {/* Debug Section — dev builds only; this component is customer-facing in production */}
      {import.meta.env.DEV && (
        <>
          <button
            onClick={() => setShowDebug(!showDebug)}
            className="w-full flex items-center justify-between px-6 py-3 border-t border-border text-sm text-muted-foreground hover:bg-muted/30 transition-colors group"
          >
            <span className="flex items-center gap-2">
              <span className="font-mono text-xs">{ }</span>
              Slicer Debug
            </span>
            <ChevronDown className={cn(
              'h-4 w-4 transition-transform duration-200',
              showDebug && 'rotate-180'
            )} />
          </button>

          <div className={cn(
            'overflow-hidden transition-all duration-300',
            showDebug ? 'max-h-64 opacity-100' : 'max-h-0 opacity-0'
          )}>
            <div className="px-6 pb-4">
              <div className="rounded-lg bg-muted/30 border border-border/50 p-4 font-mono text-xs space-y-2">
                {(slicerData ? [
                  { key: 'print_time_s',       value: slicerData.slicer.printTimeSeconds.toFixed(0) },
                  { key: 'filament_grams',     value: slicerData.slicer.filamentGrams.toFixed(2) },
                  { key: 'filament_meters',    value: slicerData.slicer.filamentMeters.toFixed(2) },
                  { key: 'support_vol_mm3',    value: slicerData.slicer.supportVolumeMm3.toFixed(0) },
                  { key: 'infill_vol_mm3',     value: slicerData.slicer.infillVolumeMm3.toFixed(0) },
                  { key: 'layers',             value: String(slicerData.slicer.layers) },
                  { key: 'volume_mm3',         value: slicerData.geometry.volumeMm3.toFixed(0) },
                  { key: 'surface_area_mm2',   value: slicerData.geometry.surfaceAreaMm2.toFixed(0) },
                  { key: 'triangle_count',     value: String(slicerData.geometry.triangleCount) },
                ] : [
                  { key: 'print_time_s',    value: '—' },
                  { key: 'filament_grams',  value: '—' },
                  { key: 'support_vol_mm3', value: '—' },
                  { key: 'layers',          value: '—' },
                ]).map((item) => (
                  <div key={item.key} className="flex justify-between items-center">
                    <span className="text-muted-foreground">{item.key}</span>
                    <span className="text-primary">{item.value}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </>
      )}
=======
      {/* Debug Section */}
      <button
        onClick={() => setShowDebug(!showDebug)}
        className="w-full flex items-center justify-between px-6 py-3 border-t border-border text-sm text-muted-foreground hover:bg-muted/30 transition-colors group"
      >
        <span className="flex items-center gap-2">
          <span className="font-mono text-xs">{ }</span>
          Debug Variables
        </span>
        <ChevronDown className={cn(
          'h-4 w-4 transition-transform duration-200',
          showDebug && 'rotate-180'
        )} />
      </button>
      
      <div className={cn(
        'overflow-hidden transition-all duration-300',
        showDebug ? 'max-h-48 opacity-100' : 'max-h-0 opacity-0'
      )}>
        <div className="px-6 pb-4">
          <div className="rounded-lg bg-muted/30 border border-border/50 p-4 font-mono text-xs space-y-2">
            {[
              { key: 'print_time_seconds', value: '8340' },
              { key: 'filament_grams', value: '42.3' },
              { key: 'support_volume_mm3', value: '15500' },
              { key: 'layers', value: '243' },
            ].map((item) => (
              <div key={item.key} className="flex justify-between items-center">
                <span className="text-muted-foreground">{item.key}</span>
                <span className="text-primary">{item.value}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
>>>>>>> 0e844a61 (first commit)
    </div>
  );
}
