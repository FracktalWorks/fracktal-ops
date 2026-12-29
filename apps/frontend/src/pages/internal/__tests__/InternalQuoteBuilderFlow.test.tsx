import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

const { searchCustomersMock } = vi.hoisted(() => ({
  searchCustomersMock: vi.fn().mockResolvedValue({ customers: [], total: 0 }),
}));

vi.mock('@/lib/api', async (importOriginal) => ({ ...(await importOriginal<typeof import('@/lib/api')>()),
  calculatePrice: vi.fn(),
  uploadFiles: vi.fn(),
  analyzeFile: vi.fn(),
  searchCustomers: searchCustomersMock,
  getAuthHeaders: () => ({ Authorization: 'Bearer t' }),
}));
vi.mock('@/hooks/useReferenceData', () => ({
  useMachinesQuery: () => ({ data: [] }),
  useProcessesQuery: () => ({ data: [] }),
  useMaterialsQuery: () => ({ data: [] }),
  useInfillOptionsQuery: () => ({ data: [] }),
  usePrecisionOptionsQuery: () => ({ data: [] }),
  QUERY_KEYS: { materials: ['materials'], precisionOptions: ['precision'] },
}));
const { invalidateQuotesMock, invalidateOrdersMock, invalidateOrderMock } = vi.hoisted(() => ({
  invalidateQuotesMock: vi.fn(),
  invalidateOrdersMock: vi.fn(),
  invalidateOrderMock: vi.fn(),
}));

vi.mock('@/hooks/useInternalData', () => ({
  useInvalidateInternalData: () => ({
    invalidateQuotes: invalidateQuotesMock,
    invalidateOrders: invalidateOrdersMock,
    invalidateOrder: invalidateOrderMock,
  }),
}));
const { toastMock } = vi.hoisted(() => ({ toastMock: vi.fn() }));
vi.mock('@/hooks/use-toast', () => ({ toast: toastMock }));
vi.mock('@/components/quote/ModelViewer', () => ({ ModelViewer: () => null }));
vi.mock('@/components/parts/ModelThumbnail', () => ({ ModelThumbnail: () => null }));

import { calculatePrice } from '@/lib/api';
import { useInternalQuoteStore } from '@/store/internalQuoteStore';
import InternalQuoteBuilder from '../InternalQuoteBuilder';

const slice = {
  printTimeSeconds: 3600, filamentGrams: 53.8, filamentMeters: 18, massGrams: 53.8, layers: 174,
  supportVolumeMm3: 0, infillVolumeMm3: 1000, shellVolumeMm3: 2000,
};
const pricing = (unit: number, qty = 1) => ({
  calculatedPrice: unit, finalPrice: unit * qty,
  breakdown: { material_cost: 1, machineTime_price: 1, support_cost: 0, post_processing_cost: 0 },
  margin_price: 0, marginPercent: 0,
});
const file = (id: string, name: string, volumeMm3 = 0) => ({
  id, name, size: 1, type: '.stl', url: `https://x/api/files/quote/${id}.stl`, uploadedAt: new Date(),
  geometryHash: '', volumeMm3, surfaceAreaMm2: 0, boundingBox: [10, 10, 10] as [number, number, number],
  triangleCount: 0, isManifold: true, analysisStatus: 'ready' as const,
});

const orderB = {
  id: 'order-B', customerId: 'c1', customer: { id: 'c1', name: 'Pavan', email: 'p@example.com', company: 'XYZ.Co' },
  deliveryCost: 0,
  items: [{
    id: 'item-b1', fileName: 'bracket.stl', folderPath: 'https://x/api/files/quote/b1.stl', quantity: 1,
    quoteLine: {
      id: 'ql-b1', slicerJson: slice, calculatedPrice: 1478.35, configJson: { infillPercent: 20 },
      uploadedFile: { volumeMm3: 118300, boundingBoxX: 224, boundingBoxY: 80, boundingBoxZ: 35 },
    },
  }],
};

const orderWithUnprintable = {
  id: 'order-unprintable',
  customerId: 'c1',
  customer: { id: 'c1', name: 'Aniket', email: 'a@example.com' },
  deliveryCost: 0,
  items: [
    {
      id: 'item-printable',
      fileName: 'bracket.stl',
      folderPath: 'https://x/api/files/quote/bracket.stl',
      quantity: 1,
      unitPrice: 1000,
      totalPrice: 1000,
      quoteLine: {
        id: 'ql-p',
        slicerJson: slice,
        calculatedPrice: 1000,
        configJson: { infillPercent: 20 },
      },
    },
    {
      id: 'item-unprintable',
      fileName: 'PH011.stl',
      folderPath: 'https://x/api/files/quote/ph011.stl',
      quantity: 1,
      unitPrice: 0,
      totalPrice: 0,
      cannotPrint: true,
      reviewReason: 'Cannot be printed: Wall thickness 0.4mm is below minimum',
      operatorNotes: 'Wall thickness 0.4mm is below minimum',
      quoteLine: {
        id: 'ql-unp',
        slicerJson: slice,
        calculatedPrice: 8516.01,
        configJson: { infillPercent: 20 },
      },
    },
  ],
};

function renderBuilder(query = '') {
  const client = new QueryClient();
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[`/dashboard/quote/new${query}`]}>
        <Routes>
          <Route path="/dashboard/quote/new" element={<InternalQuoteBuilder />} />
          <Route path="/dashboard/quotes" element={<p>quotes list</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  invalidateQuotesMock.mockReset().mockResolvedValue(undefined);
  invalidateOrdersMock.mockReset().mockResolvedValue(undefined);
  invalidateOrderMock.mockReset().mockResolvedValue(undefined);
  vi.mocked(calculatePrice).mockReset();
  toastMock.mockReset();
  useInternalQuoteStore.setState({ currentInternalQuote: null });
  window.fetch = vi.fn(async (url: any) => ({
    ok: true,
    json: async () => {
      const u = String(url);
      if (u.includes('/orders/order-B')) return orderB;
      if (u.includes('/orders/order-unprintable')) return orderWithUnprintable;
      return {};
    },
  })) as any;
});

describe('quote builder: saving (2026-10-26)', () => {
  // Save & Send failed with a 422: the server refused a print time of 10387.4 s.
  it('sends whole seconds and layers, and no made-up figures', async () => {
    const store = useInternalQuoteStore.getState();
    store.createQuote();
    store.addItemsToQuote([file('s1', 'sliced.stl', 5000), file('h1', 'ratata.stl', 0)], { price: false });
    store.setItemAnalysis('s1', { ...slice, printTimeSeconds: 10387.4, layers: 538.6 } as any, pricing(125) as any);
    store.overrideItemPrice('h1', 1233);
    const posts: any[] = [];
    window.fetch = vi.fn(async (url: any, init: any) => {
      if (String(url).endsWith('/api/quotes/') && init?.method === 'POST') posts.push(JSON.parse(init.body));
      return { ok: true, json: async () => ({ items: [] }) };
    }) as any;
    renderBuilder();

    await act(async () => { fireEvent.click(screen.getAllByRole('button', { name: /save as draft|save draft/i })[0]); });

    await waitFor(() => expect(posts).toHaveLength(1));
    const [sliced, hand] = posts[0].items;
    expect(sliced).toMatchObject({ printTimeSeconds: 10387, layers: 539 });
    expect(hand.printTimeSeconds).toBeUndefined(); // ratata.stl was never sliced
  });

  it("says why the server refused a save, not just the status code", async () => {
    const store = useInternalQuoteStore.getState();
    store.createQuote();
    store.addItemsToQuote([file('h2', 'part.stl', 0)], { price: false });
    store.overrideItemPrice('h2', 100);
    window.fetch = vi.fn(async () => ({
      ok: false, status: 422,
      json: async () => ({ detail: [{ loc: ['body', 0, 'printTimeSeconds'], msg: 'Input should be a valid integer' }] }),
    })) as any;
    const alertSpy = vi.spyOn(window, 'alert').mockImplementation(() => {});
    renderBuilder();

    await act(async () => { fireEvent.click(screen.getAllByRole('button', { name: /save as draft|save draft/i })[0]); });

    await waitFor(() => expect(toastMock).toHaveBeenCalled());
    expect(toastMock.mock.calls[0][0]).toMatchObject({ title: "Couldn't save the draft", variant: 'destructive' });
    expect(toastMock.mock.calls[0][0].description).toContain('printTimeSeconds: Input should be a valid integer (HTTP 422)');
    expect(alertSpy).not.toHaveBeenCalled();
    alertSpy.mockRestore();
  });
});

describe('quote builder: one quote per order (2026-10-26)', () => {
  it("opening another order shows that order's parts, not the last quote's", async () => {
    const store = useInternalQuoteStore.getState();
    store.createQuote(undefined, 'order-A');
    store.addItemsToQuote([file('a1', 'order-a-part.stl')], { price: false });

    renderBuilder('?orderId=order-B');

    await waitFor(() => expect(screen.getByText('bracket.stl')).toBeInTheDocument());
    expect(screen.queryByText('order-a-part.stl')).not.toBeInTheDocument();
    expect(useInternalQuoteStore.getState().currentInternalQuote!.sourceOrderId).toBe('order-B');
  });

  it("does not re-price a part that comes with the customer's saved slice", async () => {
    renderBuilder('?orderId=order-B');
    await waitFor(() => expect(screen.getByText('bracket.stl')).toBeInTheDocument());
    const [part] = useInternalQuoteStore.getState().currentInternalQuote!.items;
    expect(part.pricing.calculatedPrice).toBe(1478.35);
    expect(calculatePrice).not.toHaveBeenCalled();
  });

  it("shows a sliced part's measured size from its upload", async () => {
    renderBuilder('?orderId=order-B');
    await waitFor(() => expect(screen.getByText('118.3 cm³')).toBeInTheDocument());
    expect(screen.getByText('224 × 80 × 35 mm')).toBeInTheDocument();
    expect(screen.queryByTestId('size-not-measured')).not.toBeInTheDocument();
  });

  // Priced by the retired estimator on 12-14 Oct 2026, not a real slice: it
  // must be sliced before the quote goes out.
  it('a provisional price blocks Send until Calculate slices the part', async () => {
    const provisional = {
      ...orderB,
      items: [{ ...orderB.items[0], quoteLine: { ...orderB.items[0].quoteLine, engineSnapshotJson: { provisional: true } } }],
    };
    window.fetch = vi.fn(async () => ({ ok: true, json: async () => provisional })) as any;
    vi.mocked(calculatePrice).mockResolvedValue({
      unit_price: 1500, total_price: 1500, material_cost: 1, machineTime_price: 1, support_cost: 0,
      post_processing_cost: 0, margin_price: 0, marginPercent: 0,
    } as any);
    renderBuilder('?orderId=order-B');
    await waitFor(() => expect(screen.getByText('bracket.stl')).toBeInTheDocument());
    expect(screen.getByRole('button', { name: /save & send to customer/i })).toBeDisabled();

    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /^calculate$/i })); });
    await waitFor(() => expect(calculatePrice).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(screen.getByRole('button', { name: /save & send to customer/i })).toBeEnabled());
  });
});

describe('quote builder: a part priced by hand in the summary (2026-10-26)', () => {
  it('keeps the hand price out of the cost breakdown and the margin', () => {
    const store = useInternalQuoteStore.getState();
    store.createQuote();
    store.addItemsToQuote([file('s1', 'sliced.stl', 5000), file('h1', 'ratata.stl', 0)], { price: false });
    store.setItemAnalysis('s1', slice as any, {
      calculatedPrice: 125, finalPrice: 125, margin_price: 25, marginPercent: 25,
      breakdown: { material_cost: 40, machineTime_price: 40, support_cost: 0, post_processing_cost: 20 },
    } as any);
    store.overrideItemPrice('h1', 1233);
    renderBuilder();

    expect(screen.getByTestId('breakdown-scope')).toHaveTextContent('the 1 automatically priced part');
    expect(screen.getByTestId('hand-priced-total')).toHaveTextContent('ratata.stl');
    expect(screen.getByTestId('hand-priced-total')).toHaveTextContent('₹1,233.00');
    expect(screen.getByTestId('margin-scope')).toBeInTheDocument();
    expect(screen.getByText(/25% on cost/)).toBeInTheDocument();
  });

  it('a hand price on a part priced automatically drops its old split, margin and engine result', () => {
    const store = useInternalQuoteStore.getState();
    store.createQuote();
    store.addItemsToQuote([file('s2', 'gear.stl', 5000)], { price: false });
    store.setItemAnalysis('s2', slice as any, {
      calculatedPrice: 125, finalPrice: 125, margin_price: 25, marginPercent: 25,
      breakdown: { material_cost: 40, machineTime_price: 40, support_cost: 0, post_processing_cost: 20 },
      engineSnapshotJson: { total_price: 125 },
    } as any);
    store.overrideItemPrice('s2', 300);
    const { pricing } = useInternalQuoteStore.getState().currentInternalQuote!.items[0];
    expect(pricing.calculatedPrice).toBe(300);
    expect(pricing.margin_price).toBe(0);
    expect(pricing.breakdown.material_cost).toBe(0);
    expect(pricing.engineSnapshotJson).toBeUndefined();
  });
});

describe('quote builder: Calculate', () => {
  function offlineQuote() {
    const store = useInternalQuoteStore.getState();
    store.createQuote();
    store.addItemsToQuote([file('p1', 'gear.stl', 5000), file('p2', 'hand.stl', 5000), file('p4', 'big.stl', 5000)], { price: false });
    store.updateItemConfig('p1', { quantity: 3, rotationXDeg: 90 });
    store.setItemAnalysis('p1', slice as any, pricing(90, 3) as any);
    store.setItemAnalysis('p2', slice as any, pricing(50) as any);
    store.overrideItemPrice('p2', 777);
    store.setItemAnalysis('p4', slice as any, pricing(400) as any);
  }
  const reprice = () => vi.mocked(calculatePrice).mockResolvedValue({
    unit_price: 100, total_price: 300, material_cost: 1, machineTime_price: 1, support_cost: 0,
    post_processing_cost: 0, margin_price: 0, marginPercent: 0,
  } as any);

  // 2026-10-26: Calculate re-sliced every part, minutes on large meshes, to
  // get the same prices back.
  it('re-prices nothing when no part changed, and shows the summary without it', async () => {
    offlineQuote();
    reprice();
    renderBuilder();
    expect(screen.queryByText('Ready to quote.')).not.toBeInTheDocument();
    expect(screen.getByText('Cost Breakdown')).toBeInTheDocument();

    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /^calculate$/i })); });
    expect(calculatePrice).not.toHaveBeenCalled();
  });

  it('a changed part blocks Send until Calculate', async () => {
    offlineQuote();
    reprice();
    act(() => { useInternalQuoteStore.getState().updateItemConfig('p1', { infillPercent: 40 }); });
    renderBuilder();
    expect(screen.getByRole('button', { name: /save & send to customer/i })).toBeDisabled();

    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /^calculate$/i })); });
    await waitFor(() => expect(screen.getByRole('button', { name: /save & send to customer/i })).toBeEnabled());
  });

  it("saves the unit price for a part ordered 3 times, priced in the customer's orientation", async () => {
    offlineQuote();
    reprice();
    act(() => { useInternalQuoteStore.getState().updateItemConfig('p1', { infillPercent: 40 }); });
    renderBuilder();

    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /^calculate$/i })); });

    await waitFor(() => expect(calculatePrice).toHaveBeenCalledTimes(1));
    // Only the changed part, sliced the way the customer turned it.
    expect(vi.mocked(calculatePrice).mock.calls[0][0].config).toMatchObject({ infillPercent: 40, rotationXDeg: 90 });
    const items = useInternalQuoteStore.getState().currentInternalQuote!.items;
    expect(items.find((i) => i.id === 'p1')!.pricing.calculatedPrice).toBe(100);
    expect(items.find((i) => i.id === 'p1')!.pricing.finalPrice).toBe(300);
    // The hand-priced part was not re-priced.
    expect(items.find((i) => i.id === 'p2')!.pricing.calculatedPrice).toBe(777);
  });

  it('asks for a part, not a price, when the quote has no parts (#626)', () => {
    useInternalQuoteStore.getState().createQuote();
    renderBuilder();
    expect(screen.getByText('Add a part to see the quote summary.')).toBeInTheDocument();
    expect(screen.queryByText("Some parts don't have a price yet.")).not.toBeInTheDocument();
    expect(screen.queryByText('Price every part to see the full summary.')).not.toBeInTheDocument();
  });

  it('saving a quote with no parts shows a toast, not a browser alert (#626)', async () => {
    useInternalQuoteStore.getState().createQuote();
    const alertSpy = vi.spyOn(window, 'alert').mockImplementation(() => {});
    const fetchSpy = vi.fn();
    window.fetch = fetchSpy as any;
    renderBuilder();

    await act(async () => { fireEvent.click(screen.getAllByRole('button', { name: /save as draft|save draft/i })[0]); });

    await waitFor(() => expect(toastMock).toHaveBeenCalled());
    expect(toastMock.mock.calls[0][0]).toMatchObject({
      title: "Couldn't save the draft",
      description: 'At least one printable part is required to save a quote.',
      variant: 'destructive',
    });
    expect(alertSpy).not.toHaveBeenCalled();
    expect(fetchSpy).not.toHaveBeenCalled();
    alertSpy.mockRestore();
  });

  it('shows the summary once every part has a price, including one priced by hand', () => {
    const store = useInternalQuoteStore.getState();
    store.createQuote();
    store.addItemsToQuote([file('p3', 'ratata.stl', 0)], { price: false });
    renderBuilder();
    expect(screen.getByText("Some parts don't have a price yet.")).toBeInTheDocument();

    act(() => { useInternalQuoteStore.getState().overrideItemPrice('p3', 2122); });
    expect(screen.queryByText("Some parts don't have a price yet.")).not.toBeInTheDocument();
  });

  it('greys out unprintable parts and excludes them from quote totals when loading an order', async () => {
    renderBuilder('?orderId=order-unprintable');

    // Wait for the unprintable item to load and be identified
    await waitFor(() => {
      expect(screen.getByTestId('cannot-print-banner-item-unprintable')).toBeInTheDocument();
    });

    // Verify banner text shows the reason
    expect(screen.getByTestId('cannot-print-banner-item-unprintable')).toHaveTextContent(
      /wall thickness 0.4mm is below minimum/i
    );

    // Verify unit price input is disabled and 0.00
    const unpInput = screen.getByLabelText('Unit price for PH011.stl') as HTMLInputElement;
    expect(unpInput.disabled).toBe(true);
    expect(unpInput.value).toBe('0.00');

    // Verify quote summary counts only printable parts
    expect(screen.getByText('Parts (1)')).toBeInTheDocument();

    // Verify quote store state
    const quote = useInternalQuoteStore.getState().currentInternalQuote!;
    const unpItem = quote.items.find((i) => i.id === 'item-unprintable')!;
    expect(unpItem.cannotPrint).toBe(true);
    expect(unpItem.pricing.finalPrice).toBe(0);

    const printableItem = quote.items.find((i) => i.id === 'item-printable')!;
    expect(printableItem.cannotPrint).toBeFalsy();
    expect(printableItem.pricing.finalPrice).toBe(1000);
    expect(quote.subtotal).toBe(1000);
  });
});

describe('quote builder: customLineItems & discount persistence (#553)', () => {
  it('save sends customLineItems, discountPercent, and discountReason', async () => {
    const store = useInternalQuoteStore.getState();
    store.createQuote();
    store.addItemsToQuote([file('s1', 'bracket.stl', 5000)], { price: false });
    store.setItemAnalysis('s1', slice as any, pricing(1000) as any);
    store.addCustomLineItem({
      description: 'Rush Processing',
      quantity: 2,
      unitPrice: 250,
      totalPrice: 500,
      category: 'rush',
    });
    store.setDiscount(10, 'Repeat customer');

    const posts: any[] = [];
    window.fetch = vi.fn(async (url: any, init: any) => {
      if (String(url).endsWith('/api/quotes/') && init?.method === 'POST') posts.push(JSON.parse(init.body));
      return { ok: true, json: async () => ({ items: [] }) };
    }) as any;
    renderBuilder();

    await act(async () => { fireEvent.click(screen.getAllByRole('button', { name: /save as draft|save draft/i })[0]); });

    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0].customLineItems).toHaveLength(1);
    expect(posts[0].customLineItems[0]).toMatchObject({
      description: 'Rush Processing',
      category: 'rush',
      quantity: 2,
      unitPrice: 250,
      totalPrice: 500,
    });
    expect(posts[0].discountPercent).toBe(10);
    expect(posts[0].discountReason).toBe('Repeat customer');
    expect(posts[0].items).toHaveLength(1);
  });

  it('saving an order with deliveryCost > 0 does not auto-add a Delivery custom line (server owns delivery)', async () => {
    const orderWithDelivery = { ...orderB, deliveryCost: 40 };
    const posts: any[] = [];
    window.fetch = vi.fn(async (url: any, init: any) => {
      const u = String(url);
      if (u.endsWith('/api/quotes/') && init?.method === 'POST') {
        posts.push(JSON.parse(init.body));
        return { ok: true, json: async () => ({ items: [{ id: 'q1', quoteGroupId: 'g1' }] }) };
      }
      if (u.includes('/send') && init?.method === 'POST') {
        return { ok: true, json: async () => ({ emailSent: true }) };
      }
      return { ok: true, json: async () => orderWithDelivery };
    }) as any;

    renderBuilder('?orderId=order-B');
    await waitFor(() => expect(screen.getByText('bracket.stl')).toBeInTheDocument());

    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /save & send to customer/i })); });

    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0].customLineItems).toEqual([]);
  });

  it('re-saving after removing customLineItems and clearing discount sends clean empty/zero values', async () => {
    const store = useInternalQuoteStore.getState();
    store.createQuote();
    store.addItemsToQuote([file('s1', 'bracket.stl', 5000)], { price: false });
    store.setItemAnalysis('s1', slice as any, pricing(1000) as any);
    store.addCustomLineItem({
      description: 'Vapor Smoothing',
      quantity: 1,
      unitPrice: 300,
      totalPrice: 300,
      category: 'finishing',
    });
    store.setDiscount(15, 'Promo');

    const addedId = useInternalQuoteStore.getState().currentInternalQuote!.customLineItems[0].id;
    store.removeCustomLineItem(addedId);
    store.setDiscount(0);

    const posts: any[] = [];
    window.fetch = vi.fn(async (url: any, init: any) => {
      if (String(url).endsWith('/api/quotes/') && init?.method === 'POST') posts.push(JSON.parse(init.body));
      return { ok: true, json: async () => ({ items: [] }) };
    }) as any;
    renderBuilder();

    await act(async () => { fireEvent.click(screen.getAllByRole('button', { name: /save as draft|save draft/i })[0]); });

    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0].customLineItems).toEqual([]);
    expect(posts[0].discountPercent).toBe(0);
    expect(posts[0].discountReason).toBeUndefined();
  });

  it('Save & Send posts customLineItems/discount and calls /send before resetting', async () => {
    const store = useInternalQuoteStore.getState();
    store.createQuote();
    store.addItemsToQuote([file('s1', 'bracket.stl', 5000)], { price: false });
    store.setItemAnalysis('s1', slice as any, pricing(1000) as any);
    store.addCustomLineItem({
      description: 'Design Fix',
      quantity: 1,
      unitPrice: 200,
      totalPrice: 200,
      category: 'design',
    });
    store.setDiscount(5, 'VIP');

    const callOrder: string[] = [];
    window.fetch = vi.fn(async (url: any, init: any) => {
      const u = String(url);
      if (u.endsWith('/api/quotes/') && init?.method === 'POST') {
        callOrder.push('POST /api/quotes/');
        return { ok: true, json: async () => ({ items: [{ id: 'q1', quoteGroupId: 'grp-1' }] }) };
      }
      if (u.endsWith('/api/quotes/groups/grp-1/send') && init?.method === 'POST') {
        callOrder.push('POST /send');
        return { ok: true, json: async () => ({ emailSent: true }) };
      }
      return { ok: true, json: async () => ({}) };
    }) as any;
    renderBuilder();

    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /save & send to customer/i })); });

    await waitFor(() => expect(callOrder).toEqual(['POST /api/quotes/', 'POST /send']));
  });
});

function deferred<T = void>() {
  let resolve!: (val: T) => void;
  let reject!: (err?: any) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

describe('quote builder: cache invalidation & send ordering (#554)', () => {
  it('grouped send: does not invalidate before /send resolves and awaits invalidation before navigating', async () => {
    const sendGate = deferred<any>();
    const invGate = deferred<void>();
    invalidateQuotesMock.mockReturnValue(invGate.promise);
    invalidateOrdersMock.mockResolvedValue(undefined);
    invalidateOrderMock.mockResolvedValue(undefined);

    window.fetch = vi.fn(async (url: any, init: any) => {
      const u = String(url);
      if (u.endsWith('/api/quotes/') && init?.method === 'POST') {
        return { ok: true, json: async () => ({ items: [{ id: 'q1', quoteGroupId: 'grp-554' }] }) };
      }
      if (u.endsWith('/api/quotes/groups/grp-554/send') && init?.method === 'POST') {
        return sendGate.promise;
      }
      return { ok: true, json: async () => orderB };
    }) as any;

    renderBuilder('?orderId=order-B');
    await waitFor(() => expect(screen.getByText('bracket.stl')).toBeInTheDocument());

    fireEvent.click(screen.getByRole('button', { name: /save & send to customer/i }));

    await waitFor(() => {
      expect(vi.mocked(window.fetch).mock.calls.some(([u]) => String(u).includes('/groups/grp-554/send'))).toBe(true);
    });
    expect(invalidateQuotesMock).not.toHaveBeenCalled();
    expect(invalidateOrdersMock).not.toHaveBeenCalled();
    expect(invalidateOrderMock).not.toHaveBeenCalled();
    expect(screen.queryByText('quotes list')).not.toBeInTheDocument();

    await act(async () => {
      sendGate.resolve({ ok: true, json: async () => ({ emailSent: true }) });
    });
    await waitFor(() => expect(invalidateQuotesMock).toHaveBeenCalledTimes(1));
    expect(invalidateOrdersMock).toHaveBeenCalledTimes(1);
    expect(invalidateOrderMock).toHaveBeenCalledWith('order-B');
    expect(screen.queryByText('quotes list')).not.toBeInTheDocument();

    await act(async () => {
      invGate.resolve();
    });
    await waitFor(() => expect(screen.getByText('quotes list')).toBeInTheDocument());
  });

  it('individual send (no quoteGroupId, no orderId): waits for every /send before invalidating quotes only', async () => {
    const store = useInternalQuoteStore.getState();
    store.createQuote();
    store.addItemsToQuote([file('p1', 'a.stl', 1000), file('p2', 'b.stl', 1000)], { price: false });
    store.setItemAnalysis('p1', slice as any, pricing(100) as any);
    store.setItemAnalysis('p2', slice as any, pricing(200) as any);

    const send1 = deferred<any>();
    const send2 = deferred<any>();
    const invGate = deferred<void>();
    invalidateQuotesMock.mockReturnValue(invGate.promise);

    window.fetch = vi.fn(async (url: any, init: any) => {
      const u = String(url);
      if (u.endsWith('/api/quotes/') && init?.method === 'POST') {
        return { ok: true, json: async () => ({ items: [{ id: 'ind-1' }, { id: 'ind-2' }] }) };
      }
      if (u.endsWith('/api/quotes/ind-1/send')) return send1.promise;
      if (u.endsWith('/api/quotes/ind-2/send')) return send2.promise;
      return { ok: true, json: async () => ({}) };
    }) as any;

    renderBuilder();
    fireEvent.click(screen.getByRole('button', { name: /save & send to customer/i }));

    await waitFor(() => {
      expect(vi.mocked(window.fetch).mock.calls.some(([u]) => String(u).endsWith('/api/quotes/ind-1/send'))).toBe(true);
    });
    expect(invalidateQuotesMock).not.toHaveBeenCalled();

    await act(async () => {
      send1.resolve({ ok: true, json: async () => ({ emailSent: true }) });
    });
    await waitFor(() => {
      expect(vi.mocked(window.fetch).mock.calls.some(([u]) => String(u).endsWith('/api/quotes/ind-2/send'))).toBe(true);
    });
    expect(invalidateQuotesMock).not.toHaveBeenCalled();

    await act(async () => {
      send2.resolve({ ok: true, json: async () => ({ emailSent: true }) });
    });
    await waitFor(() => expect(invalidateQuotesMock).toHaveBeenCalledTimes(1));
    expect(invalidateOrdersMock).not.toHaveBeenCalled();
    expect(screen.queryByText('quotes list')).not.toBeInTheDocument();

    await act(async () => {
      invGate.resolve();
    });
    await waitFor(() => expect(screen.getByText('quotes list')).toBeInTheDocument());
  });

  it('send failure: alerts, refreshes the list, and leaves the builder so Send cannot create a second copy', async () => {
    const store = useInternalQuoteStore.getState();
    store.createQuote();
    store.addItemsToQuote([file('p1', 'a.stl', 1000)], { price: false });
    store.setItemAnalysis('p1', slice as any, pricing(100) as any);

    const alertSpy = vi.spyOn(window, 'alert').mockImplementation(() => {});
    window.fetch = vi.fn(async (url: any, init: any) => {
      const u = String(url);
      if (u.endsWith('/api/quotes/') && init?.method === 'POST') {
        return { ok: true, json: async () => ({ items: [{ id: 'q1', quoteGroupId: 'grp-fail' }] }) };
      }
      if (u.endsWith('/api/quotes/groups/grp-fail/send')) {
        return { ok: false, status: 500, json: async () => ({ detail: 'SMTP down' }) };
      }
      return { ok: true, json: async () => ({}) };
    }) as any;

    renderBuilder();
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: /save & send to customer/i }));
    });

    await waitFor(() => expect(toastMock).toHaveBeenCalledWith(expect.objectContaining({ title: 'Saved, but some parts were not sent', variant: 'destructive' })));
    const sendToast = toastMock.mock.calls.find((c) => c[0].title === 'Saved, but some parts were not sent')![0];
    expect(sendToast.description).toMatch(/failed to send/i);
    expect(sendToast.description).toMatch(/resend those from the quote list/i);
    expect(sendToast.duration).toBe(Infinity); // stays while the page moves to the quote list
    expect(alertSpy).not.toHaveBeenCalled();
    expect(invalidateQuotesMock).toHaveBeenCalledTimes(1);
    // The quote is saved: the builder is cleared and staff land on the list,
    // where they resend. Staying here with Send enabled would POST a second
    // quote group (nothing cancels the first for a quote with no order).
    await waitFor(() => expect(screen.getByText('quotes list')).toBeInTheDocument());
    expect(useInternalQuoteStore.getState().currentInternalQuote?.items ?? []).toHaveLength(0);
    alertSpy.mockRestore();
  });

  it('all-unprintable quote: does not POST empty quote and gives clear feedback', async () => {
    const store = useInternalQuoteStore.getState();
    store.createQuote();
    store.addItemsToQuote([file('p1', 'bad.stl', 1000)], { price: false });
    store.setCannotPrint('p1', true, 'Too thin');

    const alertSpy = vi.spyOn(window, 'alert').mockImplementation(() => {});
    const fetchSpy = vi.fn();
    window.fetch = fetchSpy as any;

    renderBuilder();
    const saveDraftBtn = screen.getAllByRole('button', { name: /save as draft|save draft/i })[0];
    await act(async () => {
      fireEvent.click(saveDraftBtn);
    });

    await waitFor(() => expect(toastMock).toHaveBeenCalled());
    const shown = toastMock.mock.calls[0][0];
    expect(shown).toMatchObject({ title: "Couldn't save the draft", variant: 'destructive' });
    expect(shown.description).toMatch(/at least one printable part/i);
    expect(shown.description).not.toMatch(/\.\.$/);
    expect(alertSpy).not.toHaveBeenCalled();
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(screen.queryByText('quotes list')).not.toBeInTheDocument();
    expect(saveDraftBtn).not.toBeDisabled();
    alertSpy.mockRestore();
  });
});

describe('InternalQuoteBuilder existing-customer search & selection (#627)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    searchCustomersMock.mockReset().mockResolvedValue({ customers: [], total: 0 });
  });

  it('renders customer search on offline quotes and hides it on portal-order quotes', async () => {
    const store = useInternalQuoteStore.getState();
    store.createQuote();
    const { unmount } = renderBuilder();
    expect(screen.getByPlaceholderText('Search existing customers...')).toBeInTheDocument();
    expect(screen.getByTestId('customer-assignment-mode')).toHaveTextContent('Manual entry');
    unmount();

    // Portal order quote hides selector and keeps customer fields read-only
    window.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => orderB,
    }) as any;
    renderBuilder('?orderId=order-B');
    await waitFor(() => expect(screen.getByDisplayValue('Pavan')).toBeInTheDocument());
    expect(screen.queryByPlaceholderText('Search existing customers...')).not.toBeInTheDocument();
    expect(screen.getByPlaceholderText('John Doe')).toHaveAttribute('readonly');
    expect(screen.getByPlaceholderText('Acme Corp')).toHaveAttribute('readonly');
    expect(screen.getByPlaceholderText('customer@example.com')).toHaveAttribute('readonly');
  });

  it('debounces search after >=2 chars, selects existing customer, clears existingCustomerId on edit, and clears all fields on Clear selection', async () => {
    const store = useInternalQuoteStore.getState();
    store.createQuote();
    searchCustomersMock.mockResolvedValue({
      customers: [
        { id: 'cust-99', name: 'Asha Rao', company: 'Fracktal Works', email: 'asha@fracktal.in', phone: '+91 9876543210' },
      ],
      total: 1,
    });

    renderBuilder();
    const searchInput = screen.getByPlaceholderText('Search existing customers...');

    // Single char must not trigger search
    fireEvent.change(searchInput, { target: { value: 'a' } });
    await new Promise((r) => setTimeout(r, 350));
    expect(searchCustomersMock).not.toHaveBeenCalled();

    // >= 2 chars triggers debounced search and renders results
    fireEvent.change(searchInput, { target: { value: 'as' } });
    await waitFor(() => expect(searchCustomersMock).toHaveBeenCalledWith('as', expect.objectContaining({ limit: 10 })));
    expect(await screen.findByText('Asha Rao')).toBeInTheDocument();
    expect(screen.getByText(/Fracktal Works · asha@fracktal\.in/)).toBeInTheDocument();

    // Selecting populates fields and sets existingCustomerId
    fireEvent.click(screen.getByRole('option', { name: /Asha Rao/i }));
    expect(useInternalQuoteStore.getState().currentInternalQuote?.customer).toMatchObject({
      existingCustomerId: 'cust-99',
      name: 'Asha Rao',
      company: 'Fracktal Works',
      email: 'asha@fracktal.in',
    });
    expect(screen.getByTestId('customer-assignment-mode')).toHaveTextContent('Selected existing customer');
    expect(screen.getByPlaceholderText('John Doe')).toHaveValue('Asha Rao');
    expect(screen.getByPlaceholderText('Acme Corp')).toHaveValue('Fracktal Works');
    expect(screen.getByPlaceholderText('customer@example.com')).toHaveValue('asha@fracktal.in');

    // Editing any customer field clears existingCustomerId and switches back to Manual entry
    fireEvent.change(screen.getByPlaceholderText('John Doe'), { target: { value: 'Asha Updated' } });
    expect(useInternalQuoteStore.getState().currentInternalQuote?.customer.existingCustomerId).toBeUndefined();
    expect(screen.getByTestId('customer-assignment-mode')).toHaveTextContent('Manual entry');

    // Re-select then click Clear selection restores blank manual-entry fields
    fireEvent.change(searchInput, { target: { value: 'as' } });
    await waitFor(() => expect(screen.getByRole('option', { name: /Asha Rao/i })).toBeInTheDocument());
    fireEvent.click(screen.getByRole('option', { name: /Asha Rao/i }));
    expect(useInternalQuoteStore.getState().currentInternalQuote?.customer.existingCustomerId).toBe('cust-99');

    fireEvent.click(screen.getByRole('button', { name: 'Clear selection' }));
    expect(useInternalQuoteStore.getState().currentInternalQuote?.customer).toMatchObject({
      existingCustomerId: undefined,
      name: '',
      company: '',
      email: '',
    });
    expect(screen.getByPlaceholderText('John Doe')).toHaveValue('');
    expect(screen.getByPlaceholderText('customer@example.com')).toHaveValue('');
  });

  it('shows empty state when search returns no results', async () => {
    const store = useInternalQuoteStore.getState();
    store.createQuote();
    renderBuilder();
    const searchInput = screen.getByPlaceholderText('Search existing customers...');

    searchCustomersMock.mockResolvedValueOnce({ customers: [], total: 0 });
    fireEvent.change(searchInput, { target: { value: 'zzz' } });
    expect(await screen.findByText('No customers found', {}, { timeout: 3000 })).toBeInTheDocument();
  });

  it('shows error state when search fails', async () => {
    const store = useInternalQuoteStore.getState();
    store.createQuote();
    renderBuilder();
    const searchInput = screen.getByPlaceholderText('Search existing customers...');

    searchCustomersMock.mockRejectedValueOnce(new Error('Network down'));
    fireEvent.change(searchInput, { target: { value: 'err' } });
    expect(await screen.findByRole('alert', {}, { timeout: 3000 })).toHaveTextContent(
      'Failed to search customers. Please try again.',
    );
  });

  it('ignores stale out-of-order search responses', async () => {
    const store = useInternalQuoteStore.getState();
    store.createQuote();
    renderBuilder();
    const searchInput = screen.getByPlaceholderText('Search existing customers...');

    let resolveSlow!: (v: any) => void;
    const slowPromise = new Promise((r) => { resolveSlow = r; });
    searchCustomersMock.mockReturnValueOnce(slowPromise);
    fireEvent.change(searchInput, { target: { value: 'aa' } });
    await waitFor(() => expect(searchCustomersMock).toHaveBeenCalledWith('aa', expect.any(Object)), { timeout: 3000 });

    searchCustomersMock.mockResolvedValueOnce({
      customers: [{ id: 'c-new', name: 'Newer Match', company: 'NewCo', email: 'new@co.in' }],
      total: 1,
    });
    fireEvent.change(searchInput, { target: { value: 'bb' } });
    expect(await screen.findByText('Newer Match', {}, { timeout: 3000 })).toBeInTheDocument();

    await act(async () => {
      resolveSlow({ customers: [{ id: 'c-old', name: 'Stale Match', company: 'OldCo', email: 'old@co.in' }], total: 1 });
    });
    expect(screen.getByText('Newer Match')).toBeInTheDocument();
    expect(screen.queryByText('Stale Match')).not.toBeInTheDocument();
  });

  it('sends customerId without customerContact when an existing customer is selected, and customerContact without customerId when manual', async () => {
    const store = useInternalQuoteStore.getState();
    store.createQuote();
    store.addItemsToQuote([file('p1', 'part.stl', 1000)], { price: false });
    store.overrideItemPrice('p1', 500);

    searchCustomersMock.mockResolvedValue({
      customers: [{ id: 'cust-77', name: 'Existing Cust', company: 'ExCo', email: 'ex@co.in' }],
      total: 1,
    });

    const postedBodies: any[] = [];
    window.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      const u = String(url);
      if (u.endsWith('/api/quotes/') && init?.method === 'POST') {
        postedBodies.push(JSON.parse(String(init.body)));
        return { ok: true, json: async () => ({ items: [{ id: 'ql-77', quoteGroupId: 'g-77' }] }) };
      }
      return { ok: true, json: async () => ({}) };
    }) as any;

    const { unmount } = renderBuilder();
    const searchInput = screen.getByPlaceholderText('Search existing customers...');
    fireEvent.change(searchInput, { target: { value: 'ex' } });
    fireEvent.click(await screen.findByRole('option', { name: /Existing Cust/i }, { timeout: 3000 }));

    await act(async () => {
      fireEvent.click(screen.getAllByRole('button', { name: /save as draft|save draft/i })[0]);
    });
    await waitFor(() => expect(postedBodies).toHaveLength(1));
    expect(postedBodies[0].items[0].customerId).toBe('cust-77');
    expect(postedBodies[0].items[0].customerContact).toBeUndefined();
    unmount();

    // Now manual quote sends customerContact and no customerId
    store.createQuote();
    store.addItemsToQuote([file('p2', 'part2.stl', 1000)], { price: false });
    store.overrideItemPrice('p2', 500);
    renderBuilder();
    fireEvent.change(screen.getByPlaceholderText('John Doe'), { target: { value: 'Manual Cust' } });
    fireEvent.change(screen.getByPlaceholderText('Acme Corp'), { target: { value: 'ManCo' } });
    fireEvent.change(screen.getByPlaceholderText('customer@example.com'), { target: { value: 'manual@co.in' } });

    await act(async () => {
      fireEvent.click(screen.getAllByRole('button', { name: /save as draft|save draft/i })[0]);
    });
    await waitFor(() => expect(postedBodies).toHaveLength(2));
    expect(postedBodies[1].items[0].customerId).toBeUndefined();
    expect(postedBodies[1].items[0].customerContact).toEqual({
      name: 'Manual Cust',
      email: 'manual@co.in',
      company: 'ManCo',
    });
  });
});

describe('quote builder: field labels (#629)', () => {
  it('customer fields and the Add a charge form have accessible names', () => {
    useInternalQuoteStore.getState().createQuote();
    renderBuilder();
    expect(screen.getByLabelText(/Customer Name/)).toBeInTheDocument();
    expect(screen.getByLabelText('Company')).toBeInTheDocument();
    expect(screen.getByLabelText(/Email/)).toBeInTheDocument();
    expect(screen.getByLabelText('Internal notes')).toBeInTheDocument();
    expect(screen.getByLabelText('Customer notes')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /add a charge/i }));
    expect(screen.getByLabelText('Charge description')).toBeInTheDocument();
    expect(screen.getByLabelText('Charge quantity')).toBeInTheDocument();
    expect(screen.getByLabelText('Charge unit price')).toBeInTheDocument();
    expect(screen.getByLabelText('Charge type')).toBeInTheDocument();
  });

  it("each part's Machine, Supports and notes fields have labels", () => {
    const store = useInternalQuoteStore.getState();
    store.createQuote();
    store.addItemsToQuote([file('a1', 'a.stl', 1000), file('a2', 'b.stl', 1000)], { price: false });
    renderBuilder();
    for (const btn of screen.getAllByRole('button', { name: /show details/i })) fireEvent.click(btn);
    expect(screen.getAllByLabelText('Machine')).toHaveLength(2);
    expect(screen.getAllByLabelText('Supports')).toHaveLength(2);
    expect(screen.getAllByLabelText('Internal Notes')).toHaveLength(2);
  });
});

describe('InternalQuoteBuilder: rejected files (#675)', () => {
  beforeEach(() => {
    toastMock.mockReset();
    useInternalQuoteStore.getState().createQuote();
  });

  it('names every rejected file in one toast and uploads nothing', async () => {
    const { container } = renderBuilder();
    const big = new File(['x'], 'huge.stl');
    // 31 MB: over the 30 MB limit, which the old 50 MB check let through.
    Object.defineProperty(big, 'size', { value: 31_000_000 });
    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File(['x'], 'notes.txt'), big] } });

    await waitFor(() => expect(toastMock).toHaveBeenCalledTimes(1));
    const shown = toastMock.mock.calls[0][0];
    expect(shown).toMatchObject({ title: "2 files can't be added", variant: 'destructive' });
    expect(shown.description).toContain('notes.txt: unsupported type');
    expect(shown.description).toContain('huge.stl: over the 30 MB upload limit');
  });
});
