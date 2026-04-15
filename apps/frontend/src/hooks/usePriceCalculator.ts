import { useEffect, useRef, useState } from 'react';
import type { MaterialOption } from '@/types/customer';

export interface PriceCalculatorInput {
  material: Pick<MaterialOption, 'pricePerGram'> | null;
  color: string;
  infillPercent: number;
  quantity: number;
}

export interface PriceCalculatorResult {
  unitPrice: number;
  totalPrice: number;
  isRecalculating: boolean;
}

const BASE_WEIGHT_GRAMS = 42;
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

const calculatePricing = ({ material, color, infillPercent, quantity }: PriceCalculatorInput) => {
  const safeQuantity = Math.max(1, quantity || 1);
  const safeInfill = Math.min(100, Math.max(10, infillPercent || 10));
  const pricePerGram = material?.pricePerGram ?? 0;

  const infillFactor = 0.35 + (safeInfill / 100) * 0.75;
  const quantityEfficiency = Math.max(0.8, 1 - Math.log2(safeQuantity + 1) * 0.025);
  const setupFee = 18;

  const rawUnitPrice = BASE_WEIGHT_GRAMS * pricePerGram * infillFactor * colorMultiplier(color) * quantityEfficiency + setupFee;
  const unitPrice = Number(rawUnitPrice.toFixed(2));
  const totalPrice = Number((unitPrice * safeQuantity).toFixed(2));

  return { unitPrice, totalPrice };
};

export function usePriceCalculator({ material, color, infillPercent, quantity }: PriceCalculatorInput): PriceCalculatorResult {
  const [pricing, setPricing] = useState(() => calculatePricing({ material, color, infillPercent, quantity }));
  const [isRecalculating, setIsRecalculating] = useState(false);
  const isFirstRender = useRef(true);

  useEffect(() => {
    if (isFirstRender.current) {
      isFirstRender.current = false;
      return;
    }

    setPricing(calculatePricing({ material, color, infillPercent, quantity }));
    setIsRecalculating(true);

    const timer = window.setTimeout(() => {
      setIsRecalculating(false);
    }, RECALCULATION_DELAY_MS);

    return () => window.clearTimeout(timer);
  }, [material, color, infillPercent, quantity]);

  return {
    unitPrice: pricing.unitPrice,
    totalPrice: pricing.totalPrice,
    isRecalculating,
  };
}