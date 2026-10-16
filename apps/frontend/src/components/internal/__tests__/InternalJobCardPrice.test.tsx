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
});
