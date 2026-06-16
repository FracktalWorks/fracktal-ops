import { create } from 'zustand';
import type { Quote, Material, Process, Infill, Precision, Printer, UploadedFile } from '@/types';

interface QuoteState {
  // Current quote being created
  currentQuote: Partial<Quote> | null;
  uploadedFile: UploadedFile | null;
  rawFile: File | null;           // actual File object for multipart upload
  
  // Selections
  selectedMaterial: Material | null;
  selectedProcess: Process | null;
  selectedInfill: Infill | null;
  selectedPrecision: Precision | null;
  selectedPrinter: Printer | null;
  quantity: number;
  
  // Actions
  setUploadedFile: (file: UploadedFile | null, raw?: File | null) => void;
  setCurrentQuote: (quote: Partial<Quote> | null) => void;
  setSelectedMaterial: (material: Material | null) => void;
  setSelectedProcess: (process: Process | null) => void;
  setSelectedInfill: (infill: Infill | null) => void;
  setSelectedPrecision: (precision: Precision | null) => void;
  setSelectedPrinter: (printer: Printer | null) => void;
  setQuantity: (qty: number) => void;
  resetQuote: () => void;
}

export const useQuoteStore = create<QuoteState>((set) => ({
  currentQuote: null,
  uploadedFile: null,
  rawFile: null,
  selectedMaterial: null,
  selectedProcess: null,
  selectedInfill: null,
  selectedPrecision: null,
  selectedPrinter: null,
  quantity: 1,
  
  setUploadedFile: (file, raw = null) => set({ uploadedFile: file, rawFile: raw }),
  setCurrentQuote: (quote) => set({ currentQuote: quote }),
  setSelectedMaterial: (material) => set({ selectedMaterial: material }),
  setSelectedProcess: (process) => set({ selectedProcess: process }),
  setSelectedInfill: (infill) => set({ selectedInfill: infill }),
  setSelectedPrecision: (precision) => set({ selectedPrecision: precision }),
  setSelectedPrinter: (printer) => set({ selectedPrinter: printer }),
  setQuantity: (qty) => set({ quantity: qty }),
  resetQuote: () => set({
    currentQuote: null,
    uploadedFile: null,
    rawFile: null,
    selectedMaterial: null,
    selectedProcess: null,
    selectedInfill: null,
    selectedPrecision: null,
    selectedPrinter: null,
    quantity: 1,
  }),
}));
