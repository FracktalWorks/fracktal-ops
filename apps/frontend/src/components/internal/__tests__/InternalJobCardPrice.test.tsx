import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';

vi.mock('@/components/quote/ModelViewer', () => ({ ModelViewer: () => null }));
vi.mock('@/components/parts/ModelThumbnail', () => ({ ModelThumbnail: () => null }));

import { InternalJobCard } from '../InternalJobCard';

const item: any = {
  id: 'p1',
  file: { id: 'f1', name: 'croc.stl', size: 1, type: '.stl', url: 'https://x/api/files/quote/c.stl', uploadedAt: new Date(),
          geometryHash: '', volumeMm3: 0, surfaceAreaMm2: 0, boundingBox: [1, 1, 1], triangleCount: 0, isManifold: true, analysisStatus: 'ready' },
  config: { quantity: 2, color: 'Black', infillPercent: 20 },
  pricing: { calculatedPrice: 0, finalPrice: 0, breakdown: { material_cost: 0, machineTime_price: 0, support_cost: 0, post_processing_cost: 0 }, margin_price: 0, marginPercent: 0 },
  pricingError: 'This part takes too long to slice automatically with these settings, so it needs a manual review',
  addedAt: new Date(),
};

describe('quote builder part card: staff price a part by hand', () => {
  it('says why it has no price and takes a unit price', () => {
    const onOverridePrice = vi.fn();
    render(<InternalJobCard item={item} machines={[]} processes={[]} onRemove={vi.fn()} onUpdateConfig={vi.fn()} onOverridePrice={onOverridePrice} />);
    const price = screen.getByTestId('part-price-p1');
    expect(price).toHaveTextContent("Couldn't be priced automatically");
    expect(price).toHaveTextContent('Needs a price');

    const input = screen.getByLabelText('Unit price for croc.stl');
    fireEvent.change(input, { target: { value: '1250.50' } });
    fireEvent.blur(input);
    expect(onOverridePrice).toHaveBeenCalledWith(1250.5);
  });

  it('shows the line total once priced', () => {
    render(<InternalJobCard item={{ ...item, pricingError: undefined, pricing: { ...item.pricing, calculatedPrice: 500, finalPrice: 1000 } }}
      machines={[]} processes={[]} onRemove={vi.fn()} onUpdateConfig={vi.fn()} onOverridePrice={vi.fn()} />);
    expect(screen.getByTestId('part-price-p1')).toHaveTextContent('× 2 = ₹1,000.00');
  });

  // ratata.stl (2026-10-26) read "0.0 cm³ · 10 × 10 × 10 mm", Mass 0.0 g,
  // Layers 50: placeholders and made-up figures shown as measurements.
  it('shows no made-up size or slice figures for a part that was never sliced', () => {
    const estimate = { estimate: true, printTimeSeconds: 1800, filamentGrams: 0, filamentMeters: 0, massGrams: 0,
                       layers: 50, supportVolumeMm3: 0, infillVolumeMm3: 0, shellVolumeMm3: 0 };
    render(<InternalJobCard item={{ ...item, slicerOutput: estimate }}
      machines={[]} processes={[]} onRemove={vi.fn()} onUpdateConfig={vi.fn()} onOverridePrice={vi.fn()} />);
    expect(screen.getByTestId('size-not-measured')).toBeInTheDocument();
    expect(screen.queryByText(/cm³/)).not.toBeInTheDocument();
    expect(screen.queryByText('Mass')).not.toBeInTheDocument();
  });

  it('shows the slice figures once the part has been sliced', () => {
    const real = { printTimeSeconds: 1800, filamentGrams: 53.8, filamentMeters: 18, massGrams: 53.8,
                   layers: 174, supportVolumeMm3: 0, infillVolumeMm3: 1, shellVolumeMm3: 1 };
    render(<InternalJobCard item={{ ...item, file: { ...item.file, volumeMm3: 118300 }, slicerOutput: real }}
      machines={[]} processes={[]} onRemove={vi.fn()} onUpdateConfig={vi.fn()} onOverridePrice={vi.fn()} />);
    expect(screen.getByText('118.3 cm³')).toBeInTheDocument();
    expect(screen.getByText('53.8 g')).toBeInTheDocument();
  });

  it('greys out card, disables pricing, and shows banner when marked cannotPrint', () => {
    const onToggleCannotPrint = vi.fn();
    const onOverridePrice = vi.fn();
    const unprintableItem = {
      ...item,
      cannotPrint: true,
      cannotPrintReason: 'Wall thickness is below minimum 0.8mm',
      pricing: { calculatedPrice: 0, finalPrice: 0, breakdown: { material_cost: 0, machineTime_price: 0, support_cost: 0, post_processing_cost: 0 }, margin_price: 0, marginPercent: 0 },
    };

    render(
      <InternalJobCard
        item={unprintableItem}
        machines={[]}
        processes={[]}
        onRemove={vi.fn()}
        onUpdateConfig={vi.fn()}
        onOverridePrice={onOverridePrice}
        onToggleCannotPrint={onToggleCannotPrint}
      />
    );

    // Banner is visible with reason and excluded indicator
    const banner = screen.getByTestId('cannot-print-banner-p1');
    expect(banner).toBeInTheDocument();
    expect(banner).toHaveTextContent(/cannot be printed: wall thickness is below minimum 0.8mm/i);
    expect(banner).toHaveTextContent('₹0.00 (Excluded)');

    // Price section shows Cannot Print · ₹0.00 (Excluded) badge
    const priceBadge = screen.getByTestId('cannot-print-price-p1');
    expect(priceBadge).toBeInTheDocument();
    expect(priceBadge).toHaveTextContent('Cannot Print · ₹0.00 (Excluded)');

    // Unit price input is disabled and has 0.00 value
    const input = screen.getByLabelText('Unit price for croc.stl') as HTMLInputElement;
    expect(input.disabled).toBe(true);
    expect(input.value).toBe('0.00');

    // Toggle button allows switching back
    const toggleBtn = screen.getByTestId('cannot-print-toggle-p1');
    expect(toggleBtn).toHaveTextContent('Cannot Print ✓');
    fireEvent.click(toggleBtn);
    expect(onToggleCannotPrint).toHaveBeenCalledWith(false);

    // Editable part configuration controls and Slice button are disabled
    expect(screen.getByLabelText('Process for croc.stl')).toBeDisabled();
    expect(screen.getByLabelText('Material for croc.stl')).toBeDisabled();
    expect(screen.getByLabelText('Color for croc.stl')).toBeDisabled();
    expect(screen.getByLabelText('Resolution for croc.stl')).toBeDisabled();
    expect(screen.getByLabelText('Density for croc.stl')).toBeDisabled();
    expect(screen.getByLabelText('Quantity for croc.stl')).toBeDisabled();
  });

  it('resets color to the first supported color when changing material', () => {
    const onUpdateConfig = vi.fn();
    const materials = [
      { id: 'mat-pla', name: 'PLA', colors: ['Black', 'White'], pricePerGram: 3, family: 'fdm' },
      { id: 'mat-petg', name: 'PETG', colors: ['Clear', 'Orange'], pricePerGram: 4, family: 'fdm' },
    ];
    const configuredItem = {
      ...item,
      config: { ...item.config, materialId: 'mat-pla', color: 'Black' },
    };

    render(
      <InternalJobCard
        item={configuredItem}
        machines={[]}
        processes={[{ id: 'proc-fdm', name: 'FDM', isActive: true, family: 'fdm', baseMultiplier: 1 }]}
        materials={materials}
        infillOptions={[{ id: 'inf-20', percent: 20, name: 'Standard' }]}
        precisionOptions={[{ id: 'prec-std', name: 'Standard', layerHeight: 0.2 }]}
        onRemove={vi.fn()}
        onUpdateConfig={onUpdateConfig}
        onOverridePrice={vi.fn()}
      />
    );

    fireEvent.change(screen.getByLabelText('Material for croc.stl'), {
      target: { value: 'mat-petg' },
    });

    expect(onUpdateConfig).toHaveBeenCalledWith({
      materialId: 'mat-petg',
      color: 'Clear',
    });
  });

  it('disables the Slice & price button when marked cannotPrint', () => {
    render(
      <InternalJobCard
        item={{ ...item, cannotPrint: true }}
        machines={[]}
        processes={[]}
        onRemove={vi.fn()}
        onUpdateConfig={vi.fn()}
        onAnalyze={vi.fn()}
        onOverridePrice={vi.fn()}
      />
    );

    expect(screen.getByRole('button', { name: 'Slice & price' })).toBeDisabled();
  });
});
