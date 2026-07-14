import { ChevronDown } from 'lucide-react';
import { cn } from '@/lib/utils';

export type UnitType = 'mm' | 'cm' | 'in' | 'ft' | 'm';

interface UnitsSelectProps {
  value: UnitType;
  onChange: (unit: UnitType) => void;
  className?: string;
}

const unitLabels: Record<UnitType, string> = {
  mm: 'Millimeters',
  cm: 'Centimeters',
  in: 'Inches',
  ft: 'Feet',
  m: 'Meters',
};

const unitShortLabels: Record<UnitType, string> = {
  mm: 'mm',
  cm: 'cm',
  in: 'in',
  ft: 'ft',
  m: 'm',
};

// Conversion factors from mm
const conversionFactors: Record<UnitType, number> = {
  mm: 1,
  cm: 0.1,
  in: 0.0393701,
  ft: 0.00328084,
  m: 0.001,
};

export function convertDimension(valueMm: number, toUnit: UnitType): number {
  return valueMm * conversionFactors[toUnit];
}

export function formatDimension(valueMm: number, unit: UnitType, decimals: number = 2): string {
  const converted = convertDimension(valueMm, unit);
  return `${converted.toFixed(decimals)}${unitShortLabels[unit]}`;
}

export function formatDimensions(
  boundingBox: [number, number, number],
  unit: UnitType,
  decimals: number = 2
): string {
  return boundingBox
    .map((dim) => formatDimension(dim, unit, decimals))
    .join(' × ');
}

export function UnitsSelect({ value, onChange, className }: UnitsSelectProps) {
  return (
    <div className={cn('relative inline-flex', className)}>
      <select
        value={value}
        onChange={(e) => onChange(e.target.value as UnitType)}
        className={cn(
          'appearance-none bg-secondary text-foreground text-sm font-medium',
          'pl-3 pr-8 py-1.5 rounded-lg border border-border/50',
          'outline-none cursor-pointer shadow-sm',
          'hover:bg-secondary/80 transition-colors',
          'focus:ring-2 focus:ring-primary/20'
        )}
      >
        {Object.entries(unitLabels).map(([key, label]) => (
          <option key={key} value={key}>
            {label}
          </option>
        ))}
      </select>
      <ChevronDown className="absolute right-2 top-1/2 -translate-y-1/2 h-4 w-4 text-gray-400 pointer-events-none" />
    </div>
  );
}
