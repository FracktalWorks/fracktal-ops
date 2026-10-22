import { describe, it, expect, beforeEach } from 'vitest';
import { useCustomerJobStore } from '../customerJobStore';
import type { AnalyzedFile } from '@/types/customer';

const mockFile: AnalyzedFile = {
  id: 'file-1',
  name: 'bracket.stl',
  size: 1024,
  type: 'model/stl',
  url: 'blob:fake-url',
  uploadedAt: new Date(),
  geometryHash: 'hash123',
  volumeMm3: 15000,
  surfaceAreaMm2: 4500,
  boundingBox: [50, 50, 20],
  triangleCount: 500,
  isManifold: true,
  analysisStatus: 'ready',
};

describe('customerJobStore', () => {
  beforeEach(() => {
    useCustomerJobStore.setState({
      currentJob: null,
      cart: [],
      orders: [],
      quotes: [],
      checkoutInfo: null,
    });
  });

  it('creates a new draft job with createJob', () => {
    const store = useCustomerJobStore.getState();
    store.createJob();
    const { currentJob } = useCustomerJobStore.getState();
    expect(currentJob).not.toBeNull();
    expect(currentJob?.status).toBe('draft');
    expect(currentJob?.items).toEqual([]);
  });

  it('adds files to current job and initializes configuration', () => {
    const store = useCustomerJobStore.getState();
    store.addFilesToJob([mockFile]);
    const { currentJob } = useCustomerJobStore.getState();

    expect(currentJob?.items.length).toBe(1);
    expect(currentJob?.items[0].file.name).toBe('bracket.stl');
    expect(currentJob?.items[0].config.materialId).toBe('PLA');
    expect(currentJob?.items[0].pricing).toBeUndefined();
  });

  it('updates item configuration cleanly', () => {
    const store = useCustomerJobStore.getState();
    store.addFilesToJob([mockFile]);
    const itemId = useCustomerJobStore.getState().currentJob!.items[0].id;

    store.updateItemConfig(itemId, { quantity: 5, infillPercent: 50 });
    const updatedItem = useCustomerJobStore.getState().currentJob!.items[0];

    expect(updatedItem.config.quantity).toBe(5);
    expect(updatedItem.config.infillPercent).toBe(50);
  });

  it('updates item pricing with updateItemPricing', () => {
    const store = useCustomerJobStore.getState();
    store.addFilesToJob([mockFile]);
    const itemId = useCustomerJobStore.getState().currentJob!.items[0].id;

    store.updateItemPricing(itemId, { unitPrice: 250, totalPrice: 250 });
    const item = useCustomerJobStore.getState().currentJob!.items[0];

    expect(item.pricing).toBeDefined();
    expect(item.pricing?.unitPrice).toBe(250);
    expect(item.pricing?.totalPrice).toBe(250);
  });

  it('CRITICAL REGRESSION: addToCart skips unpriced items', () => {
    const store = useCustomerJobStore.getState();
    store.addFilesToJob([mockFile]);
    const itemId = useCustomerJobStore.getState().currentJob!.items[0].id;

    // Item has no pricing set
    store.addToCart([itemId]);

    const { cart } = useCustomerJobStore.getState();
    expect(cart.length).toBe(0);
  });

  it('addToCart adds priced items to cart and computes totals', () => {
    const store = useCustomerJobStore.getState();
    store.addFilesToJob([mockFile]);
    const itemId = useCustomerJobStore.getState().currentJob!.items[0].id;

    store.updateItemPricing(itemId, { unitPrice: 300, totalPrice: 300 });
    store.addToCart([itemId]);

    const { cart } = useCustomerJobStore.getState();
    expect(cart.length).toBe(1);
    expect(cart[0].jobItemId).toBe(itemId);
    expect(cart[0].unitPrice).toBe(300);
    expect(cart[0].totalPrice).toBe(300);
    expect(useCustomerJobStore.getState().getCartTotal()).toBe(300);
  });

  it('updates cart quantity and recalculates total', () => {
    const store = useCustomerJobStore.getState();
    store.addFilesToJob([mockFile]);
    const itemId = useCustomerJobStore.getState().currentJob!.items[0].id;

    store.updateItemPricing(itemId, { unitPrice: 100, totalPrice: 100 });
    store.addToCart([itemId]);

    store.updateCartQuantity(itemId, 4);
    expect(useCustomerJobStore.getState().cart[0].quantity).toBe(4);
    expect(useCustomerJobStore.getState().cart[0].totalPrice).toBe(400);
    expect(useCustomerJobStore.getState().getCartTotal()).toBe(400);
  });

  it('removes item from cart and clears cart', () => {
    const store = useCustomerJobStore.getState();
    store.addFilesToJob([mockFile]);
    const itemId = useCustomerJobStore.getState().currentJob!.items[0].id;

    store.updateItemPricing(itemId, { unitPrice: 150, totalPrice: 150 });
    store.addToCart([itemId]);

    store.removeFromCart(itemId);
    expect(useCustomerJobStore.getState().cart.length).toBe(0);

    store.addToCart([itemId]);
    expect(useCustomerJobStore.getState().cart.length).toBe(1);
    store.clearCart();
    expect(useCustomerJobStore.getState().cart.length).toBe(0);
  });
});

describe('Optimise Model: the part points at the rotated file (H1)', () => {
  it('swaps in the new file id and its link, and clears the stale price', () => {
    const store = useCustomerJobStore.getState();
    store.createJob();
    store.addFilesToJob([{ ...mockFile, id: 'item-file-1', url: 'https://h/api/files/quote/aa.stl' } as AnalyzedFile]);
    const itemId = useCustomerJobStore.getState().currentJob!.items[0].id;
    useCustomerJobStore.getState().swapFileIdInJob(itemId, 'new-db-id', 'item-file-1', 'https://h/api/files/quote/bb.stl?exp=1&sig=x');
    const item = useCustomerJobStore.getState().currentJob!.items[0];
    expect(item.file.id).toBe('new-db-id');
    expect(item.file.url).toBe('https://h/api/files/quote/bb.stl?exp=1&sig=x');
    expect((item.config as any).fileUrl).toBe('https://h/api/files/quote/bb.stl?exp=1&sig=x');
    expect(item.pricing).toBeUndefined();
  });
});
