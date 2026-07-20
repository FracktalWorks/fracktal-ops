import { useState } from 'react';
import { 
  Calculator, 
  Save, 
  Truck, 
  Cpu, 
  Settings2, 
  IndianRupee,
  Activity,
  Layers
} from 'lucide-react';
import { useUIStore } from '@/store/uiStore';
import { cn } from '@/lib/utils';

interface PricingConfig {
  default_margin_percent: number;
  minimum_unit_price: number;
  default_rate_per_gram: number;
  shipping_rate_per_kg: number;
  shipping_minimum: number;
  shipping_weight_buffer: number;
  default_printer_cost_per_hour: number;
  startup_cost_base: number;
  price_per_area: number;
  precision_factor_draft: number;
  precision_factor_standard: number;
  precision_factor_high: number;
}

const defaultSettings: PricingConfig = {
  default_margin_percent: 25.0,
  minimum_unit_price: 150.0,
  default_rate_per_gram: 3.5,
  shipping_rate_per_kg: 80.0,
  shipping_minimum: 40.0,
  shipping_weight_buffer: 1.2,
  default_printer_cost_per_hour: 100.0,
  startup_cost_base: 100.0,
  price_per_area: 0.01,
  precision_factor_draft: 0.85,
  precision_factor_standard: 1.0,
  precision_factor_high: 1.4,
};

export default function AdminPricing() {
  const [config, setConfig] = useState<PricingConfig>(defaultSettings);
  const [isSaving, setIsSaving] = useState(false);
  const { addNotification } = useUIStore();

  const handleSave = async () => {
    setIsSaving(true);
    // Mocking an API call
    await new Promise((resolve) => setTimeout(resolve, 800));
    setIsSaving(false);
    
    addNotification({
      title: 'Settings Saved',
      message: 'Global pricing engine configuration updated successfully.',
      type: 'success',
    });
  };

  const handleChange = (key: keyof PricingConfig, value: string) => {
    const numValue = parseFloat(value);
    setConfig((prev) => ({
      ...prev,
      [key]: isNaN(numValue) ? 0 : numValue,
    }));
  };

  return (
    <div className="space-y-8 max-w-6xl pb-12">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-primary/10 shadow-inner">
            <Calculator className="h-6 w-6 text-primary" />
          </div>
          <div>
            <h1 className="text-3xl font-bold tracking-tight text-foreground">Pricing Engine</h1>
            <p className="text-sm text-muted-foreground mt-1">
              Configure global baseline settings and modifiers for automated quoting.
            </p>
          </div>
        </div>
        <div className="flex items-center gap-3">
          <button
            onClick={() => setConfig(defaultSettings)}
            className="btn-secondary whitespace-nowrap"
            disabled={isSaving}
          >
            Reset to Defaults
          </button>
          <button 
            onClick={handleSave} 
            className="btn-primary whitespace-nowrap min-w-[140px]" 
            disabled={isSaving}
          >
            {isSaving ? (
              <div className="flex items-center justify-center gap-2">
                <div className="h-4 w-4 rounded-full border-2 border-white/20 border-t-white animate-spin" />
                Saving...
              </div>
            ) : (
              <div className="flex items-center justify-center gap-2">
                <Save className="h-4 w-4" />
                Save Changes
              </div>
            )}
          </button>
        </div>
      </div>

      <div className="grid gap-6 md:grid-cols-2">
        {/* General Rates */}
        <div className="card-industrial overflow-hidden border border-border/50">
          <div className="bg-muted/30 border-b border-border/50 p-4 flex items-center gap-3">
            <div className="bg-primary/10 p-2 rounded-lg">
              <IndianRupee className="h-4 w-4 text-primary" />
            </div>
            <h2 className="font-semibold text-foreground">Base Rates & Margins</h2>
          </div>
          <div className="p-5 space-y-5">
            <InputField 
              label="Default Margin (%)" 
              value={config.default_margin_percent}
              onChange={(val) => handleChange('default_margin_percent', val)}
              description="Applied when a specific material does not have a custom margin override."
              icon="%"
            />
            <InputField 
              label="Minimum Unit Price" 
              value={config.minimum_unit_price}
              onChange={(val) => handleChange('minimum_unit_price', val)}
              description="The absolute minimum price per part regardless of geometry."
              icon="₹"
            />
            <InputField 
              label="Default Rate per Gram" 
              value={config.default_rate_per_gram}
              onChange={(val) => handleChange('default_rate_per_gram', val)}
              description="Fallback material cost if a material record is missing."
              icon="₹"
            />
          </div>
        </div>

        {/* Shipping & Handling */}
        <div className="card-industrial overflow-hidden border border-border/50">
          <div className="bg-muted/30 border-b border-border/50 p-4 flex items-center gap-3">
            <div className="bg-blue-500/10 p-2 rounded-lg">
              <Truck className="h-4 w-4 text-blue-500" />
            </div>
            <h2 className="font-semibold text-foreground">Shipping & Handling</h2>
          </div>
          <div className="p-5 space-y-5">
            <InputField 
              label="Shipping Rate (per KG)" 
              value={config.shipping_rate_per_kg}
              onChange={(val) => handleChange('shipping_rate_per_kg', val)}
              description="Flat rate applied per kilogram of calculated gross weight."
              icon="₹"
            />
            <InputField 
              label="Minimum Shipping Charge" 
              value={config.shipping_minimum}
              onChange={(val) => handleChange('shipping_minimum', val)}
              description="Minimum shipping fee charged per order."
              icon="₹"
            />
            <InputField 
              label="Weight Buffer Factor" 
              value={config.shipping_weight_buffer}
              onChange={(val) => handleChange('shipping_weight_buffer', val)}
              description="Multiplier for packaging overhead (e.g. 1.2 = 20% extra mass)."
              icon="×"
            />
          </div>
        </div>

        {/* Machine & Labor */}
        <div className="card-industrial overflow-hidden border border-border/50">
          <div className="bg-muted/30 border-b border-border/50 p-4 flex items-center gap-3">
            <div className="bg-emerald-500/10 p-2 rounded-lg">
              <Cpu className="h-4 w-4 text-emerald-500" />
            </div>
            <h2 className="font-semibold text-foreground">Machine & Labor</h2>
          </div>
          <div className="p-5 space-y-5">
            <InputField 
              label="Default Hourly Machine Rate" 
              value={config.default_printer_cost_per_hour}
              onChange={(val) => handleChange('default_printer_cost_per_hour', val)}
              description="Fallback machine rate when no specific printer is selected."
              icon="₹"
            />
            <InputField 
              label="Base Startup Cost" 
              value={config.startup_cost_base}
              onChange={(val) => handleChange('startup_cost_base', val)}
              description="Per-job setup cost, amortized across the quantity of parts."
              icon="₹"
            />
            <InputField 
              label="Surface Finishing (per mm²)" 
              value={config.price_per_area}
              onChange={(val) => handleChange('price_per_area', val)}
              description="Labor cost fallback for finishing and support removal."
              icon="₹"
            />
          </div>
        </div>

        {/* Precision Multipliers */}
        <div className="card-industrial overflow-hidden border border-border/50">
          <div className="bg-muted/30 border-b border-border/50 p-4 flex items-center gap-3">
            <div className="bg-purple-500/10 p-2 rounded-lg">
              <Layers className="h-4 w-4 text-purple-500" />
            </div>
            <h2 className="font-semibold text-foreground">Precision Multipliers</h2>
          </div>
          <div className="p-5 space-y-5">
            <InputField 
              label="Draft Precision Multiplier" 
              value={config.precision_factor_draft}
              onChange={(val) => handleChange('precision_factor_draft', val)}
              description="Modifies machine and startup cost for Draft quality."
              icon="×"
            />
            <InputField 
              label="Standard Precision Multiplier" 
              value={config.precision_factor_standard}
              onChange={(val) => handleChange('precision_factor_standard', val)}
              description="Modifies machine and startup cost for Standard quality."
              icon="×"
            />
            <InputField 
              label="High Precision Multiplier" 
              value={config.precision_factor_high}
              onChange={(val) => handleChange('precision_factor_high', val)}
              description="Modifies machine and startup cost for High quality."
              icon="×"
            />
          </div>
        </div>
      </div>
    </div>
  );
}

// ── Components ───────────────────────────────────────────────────────────────

interface InputFieldProps {
  label: string;
  value: number;
  onChange: (val: string) => void;
  description?: string;
  icon?: string;
}

function InputField({ label, value, onChange, description, icon }: InputFieldProps) {
  return (
    <div className="space-y-1.5">
      <label className="text-sm font-medium text-foreground">{label}</label>
      <div className="relative">
        {icon && (
          <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none">
            <span className="text-muted-foreground sm:text-sm font-medium">{icon}</span>
          </div>
        )}
        <input
          type="number"
          step="any"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className={cn(
            "block w-full rounded-xl border border-border/60 bg-background/50 py-2.5 text-sm text-foreground shadow-sm transition-all focus:border-primary focus:ring-1 focus:ring-primary outline-none",
            icon ? "pl-8 pr-4" : "px-4"
          )}
        />
      </div>
      {description && (
        <p className="text-[13px] text-muted-foreground leading-snug">{description}</p>
      )}
    </div>
  );
}
