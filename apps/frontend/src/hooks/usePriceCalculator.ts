import { useEffect, useRef, useState } from 'react';
import type { MaterialOption } from '@/types/customer';

export interface PriceCalculatorInput {
  material: Pick<MaterialOption, 'pricePerGram' | 'density'> | null;
  color: string;
  infillPercent: number;
  quantity: number;
  volumeMm3?: number;
}

export interface PriceCalculatorResult {
  unitPrice: number;
  totalPrice: number;
  isRecalculating: boolean;
}

const RECALCULATION_DELAY_MS = 300;

const colorMultiplier = (color: string) => {
  const normalizedColor = color.trim().toLowerCase();

  if (normalizedColor === 'black' || normalizedColor === 'gray' || normalizedColor === 'grey') {
    return 1.04;
  }

  if (normalizedColor === 'white' || normalizedColor === 'clear') {
    return 1;
  }

  if (normalizedColor === 'red' || normalizedColor === 'blue' || normalizedColor === 'green') {
    return 1.06;
  }

  return 1.08;
};

const calculatePricing = ({ material, color, infillPercent, quantity, volumeMm3 }: PriceCalculatorInput) => {
  const safeQuantity = Math.max(1, quantity || 1);
  const safeInfill = Math.min(100, Math.max(10, infillPercent || 10));
  const pricePerGram = material?.pricePerGram ?? 8;
  const density = material?.density ?? 1.24;

  const volumeCm3 = (volumeMm3 || 18560) / 1000;
  const infillFactor = 0.2 + (safeInfill / 100) * 0.8;
  const massGrams = volumeCm3 * density * infillFactor;

  const colorMult = colorMultiplier(color);
  const materialCost = massGrams * pricePerGram * colorMult;

  // print hours cost ₹100.00/hr
  const printTimeHours = volumeCm3 * 0.12 * (0.5 + safeInfill / 200);
  const printingCost = printTimeHours * 100;

  const finishingCost = 20;
  const quantityEfficiency = Math.max(0.8, 1 - Math.log2(safeQuantity + 1) * 0.025);
  const setupFee = 18;

  const rawUnitPrice = (materialCost + printingCost + finishingCost) * quantityEfficiency + setupFee;
  // Minimum operational cost: ₹100.00
  const unitPrice = Math.max(100, Number(rawUnitPrice.toFixed(2)));
  const totalPrice = Number((unitPrice * safeQuantity).toFixed(2));

  return { unitPrice, totalPrice };
};

export function usePriceCalculator({ material, color, infillPercent, quantity, volumeMm3 }: PriceCalculatorInput): PriceCalculatorResult {
  const [pricing, setPricing] = useState(() => calculatePricing({ material, color, infillPercent, quantity, volumeMm3 }));
  const [isRecalculating, setIsRecalculating] = useState(false);
  const isFirstRender = useRef(true);

  useEffect(() => {
    if (isFirstRender.current) {
      isFirstRender.current = false;
      return;
    }

    setPricing(calculatePricing({ material, color, infillPercent, quantity, volumeMm3 }));
    setIsRecalculating(true);

    const timer = window.setTimeout(() => {
      setIsRecalculating(false);
    }, RECALCULATION_DELAY_MS);

    return () => window.clearTimeout(timer);
  }, [material, color, infillPercent, quantity, volumeMm3]);

  return {
    unitPrice: pricing.unitPrice,
    totalPrice: pricing.totalPrice,
    isRecalculating,
  };
}