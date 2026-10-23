import { describe, it, expect } from 'vitest';
import { defaultMaterial } from '../defaultMaterial';

// Production's list on 2026-10-23, in the order the API returned it.
const production = [
  { name: 'ULTEM-1010', pricePerGram: 220 },
  { name: 'ULTEM-9085', pricePerGram: 250 },
  { name: 'TPU-95A', pricePerGram: 30 },
  { name: 'PLA+', pricePerGram: 8 },
  { name: 'PLA ', pricePerGram: 8 },
  { name: 'PETG', pricePerGram: 15 },
  { name: 'PEEK', pricePerGram: 650 },
];

describe('defaultMaterial', () => {
  it('starts a new part on the cheapest material, not the first listed', () => {
    expect(defaultMaterial(production).name.trim()).toBe('PLA');
  });

  it('breaks price ties alphabetically, whatever the list order', () => {
    expect(defaultMaterial([...production].reverse()).name.trim()).toBe('PLA');
  });

  it('puts a material without a price last', () => {
    expect(defaultMaterial([{ name: 'Mystery', pricePerGram: null }, { name: 'PETG', pricePerGram: 15 }]).name).toBe('PETG');
    expect(defaultMaterial([{ name: 'Only', pricePerGram: undefined }]).name).toBe('Only');
  });
});
