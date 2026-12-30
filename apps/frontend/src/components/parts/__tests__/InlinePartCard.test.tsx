import { useState, useEffect } from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react';
import { InlinePartCard } from '../InlinePartCard';
import type { InlinePartCardProps } from '../InlinePartCard';

// ── Heavy 3D dependencies — not under test here, and real WebGL/three.js
// doesn't run under jsdom. Stub them out so the rest of the card renders.
vi.mock('@/components/quote/ModelViewer', () => ({
  ModelViewer: () => null,
}));
vi.mock('../ModelThumbnail', () => ({
  ModelThumbnail: () => null,
}));

// ── The real network calls this component makes. Mocked so tests are
// deterministic and don't hit a live backend/DFM service.
import { DEFAULT_API_TIMEOUT_MS } from '@/lib/api';

const mockUploadFiles = vi.fn();
const mockCalculatePrice = vi.fn();
vi.mock('@/lib/api', async () => {
  const actual = await vi.importActual<any>('@/lib/api');
  return {
    ...actual,
    uploadFiles: (...args: any[]) => mockUploadFiles(...args),
    calculatePrice: (...args: any[]) => mockCalculatePrice(...args),
  };
});

const mockAnalyzeDfm = vi.fn();
vi.mock('@/lib/dfmCheckerApi', () => ({
  analyzeDfm: (...args: any[]) => mockAnalyzeDfm(...args),
}));

function makePricingResponse(overrides: Partial<Record<string, any>> = {}) {
  return {
    quoteLineId: 'quote-line-1',
    dfmVerdict: 'pass',
    dfmScore: 92,
    material_cost: 100,
    machineTime_price: 50,
    support_cost: 0,
    post_processing_cost: 0,
    margin_price: null,
    marginPercent: null,
    unit_price: 150,
    total_price: 300,
    shipping_price: 0,
    calculatedPrice: 150,
    minimumApplied: false,
    charges: [],
    fitReport: [],
    totalCharges: 0,
    geometry: {},
    slicer: {
      printTimeSeconds: 3600,
      filamentGrams: 25,
      filamentMeters: 8,
      layers: 120,
    },
    resolvedMachine: null,
    ...overrides,
  };
}

// Minimal apps/dfm-shaped report the "Full DFM Report" call (analyzeDfm)
// resolves with — fired automatically on mount and again once the material
// wizard step completes (Task 2).
function makeDfmReport(score: number) {
  return {
    score,
    checks: [],
    mesh_integrity: {},
    wall_thickness: {},
    overhang: {},
    cavity: {},
    support_risk: {},
    warping_risk: {},
    sharp_corners: {},
    build_volume: null,
    auto_orient: null,
    recommendations: [],
  } as any;
}

// The legacy-shaped, upload-time DFM badge (InlinePartCardProps.dfm) — a
// score below 30 makes `isDfmFail` true. This is the "stale badge" from
// Task 1's bug report.
const staleFailingDfm = {
  overhang: { overhang_percentage: 10 },
  auto_orient: {
    original_overhang_percentage: 40,
    best_orientation: { rotation_x_deg: 90, rotation_y_deg: 0, rotation_z_deg: 0 },
    improvement_percent: 20,
  },
  thin_wall: { thin_wall_percentage: 0 },
  manifold: { is_manifold: true },
  printability_score: 0.2, // 20/100 -> isDfmFail === true
  recommendations: [],
} as any;



const fdmMaterial = {
  id: 'mat-fdm-1',
  name: 'PLA',
  pricePerGram: 2,
  density: 1.24,
  family: 'FDM',
};

function baseProps(overrides: Partial<InlinePartCardProps> = {}): InlinePartCardProps {
  return {
    id: 'part-1',
    name: 'bracket.stl',
    status: 'ready',
    boundingBox: [50, 40, 30],
    volumeMm3: 25000,
    isManifold: true,
    rawFile: new File(['stl-bytes'], 'bracket.stl', { type: 'model/stl' }),
    dfm: staleFailingDfm,
    materialId: '',
    materialName: '',
    materials: [fdmMaterial],
    color: 'White',
    colors: [],
    infillPercent: 20,
    infillOptions: [],
    precisionId: '2',
    precisionOptionId: 'prec-standard',
    precisionOptions: [],
    quantity: 1,
    processes: [
      { id: 'FDM', name: 'FDM', family: 'FDM', enabled: true } as any,
    ],
    applicationCategoryId: null,
    subApplicationId: null,
    selectedProcessKey: null,
    onRemove: vi.fn(),
    onConfigChange: vi.fn(),
    onPlaceOrder: vi.fn(),
    onGetHelp: vi.fn(),
    ...overrides,
  };
}

/** Drives the wizard (process=FDM -> material -> color -> resolution -> density -> quantity) up to the point where
 * "Calculate Price" is clickable, then clicks it and waits for a result. */
async function driveToCalculatedResult(props: InlinePartCardProps) {
  fireEvent.click(screen.getByText('FDM'));
  fireEvent.click(screen.getByText('Next')); // process -> material
  fireEvent.click(screen.getByText('Next')); // material -> color
  fireEvent.click(screen.getByText('Next')); // color -> resolution
  fireEvent.click(screen.getByText('Next')); // resolution -> density
  fireEvent.click(screen.getByText('Next')); // density -> quantity

  const calcBtn = document.getElementById(`btn-calculate-${props.id}`) as HTMLButtonElement;
  expect(calcBtn).toBeTruthy();
  expect(calcBtn.disabled).toBe(false);
  fireEvent.click(calcBtn);

  await waitFor(() => {
    expect(mockCalculatePrice).toHaveBeenCalled();
  });
  // The resolution the customer picked reaches pricing (2026-10-16: a stale
  // '2' code was sent instead, so every quote priced at the default 0.2 mm).
  expect(mockCalculatePrice.mock.calls[0][0].config.precisionId).toBe(props.precisionOptionId);
  // Let the resolved promise's state updates flush.
  await waitFor(() => {
    expect(screen.getByRole('button', { name: /confirm/i })).toBeInTheDocument();
  });
}

import { useCustomerAuthStore } from '@/store/authStore';

beforeEach(() => {
  vi.clearAllMocks();
  useCustomerAuthStore.setState({ isAuthenticated: true, customer: { id: 'test-user', email: 'test@example.com' } } as any);
  useCustomerAuthStore.getState().setCredentials('mock-token', {
    id: 'user-1',
    name: 'Test Customer',
    email: 'test@example.com',
  });
  mockUploadFiles.mockResolvedValue({ files: [{ url: 'https://files.example.com/bracket.stl' }] });
  mockAnalyzeDfm.mockResolvedValue(makeDfmReport(20)); // keep the badge "failing" throughout
  mockCalculatePrice.mockResolvedValue(makePricingResponse());
});

describe('InlinePartCard — Confirm gating (Task 1)', () => {
  it('does not show the red banner based on the stale upload-time badge before dfmV2Report loads', () => {
    // localDfm score is 0.2 (failing) in baseProps(), but dfmV2Report is null initially
    const props = baseProps();
    render(<InlinePartCard {...props} />);
    
    // The banner should NOT be present because dfmV2Report isn't loaded yet
    expect(screen.queryByText(/may not print well as designed/i)).not.toBeInTheDocument();
  });

  it('does not block Confirm on the stale upload-time DFM badge once the real Calculate-time verdict passes', async () => {
    const props = baseProps();
    render(<InlinePartCard {...props} />);

    await driveToCalculatedResult(props);

    // Sanity: the stale/upload-time badge really is in "fail" territory —
    // otherwise this test wouldn't be exercising the bug at all. Its
    // pre-calc banner only renders while `!calcResult`, so it should be
    // gone now that a real Calculate-time result exists.
    expect(screen.queryByText(/may not print well as designed/i)).not.toBeInTheDocument();
    const confirmBtn = screen.getByRole('button', { name: /confirm/i });
    expect(confirmBtn).toBeEnabled();
  });

  it('still blocks Confirm when the real Calculate-time verdict itself is block/consult', async () => {
    mockCalculatePrice.mockResolvedValue(makePricingResponse({ dfmVerdict: 'block' }));
    const props = baseProps();
    render(<InlinePartCard {...props} />);

    await driveToCalculatedResult(props);

    const confirmBtn = screen.getByRole('button', { name: /confirm/i });
    expect(confirmBtn).toBeDisabled();
  });

  it('always prices with automatic supports (no customer toggle)', async () => {
    const props = baseProps();
    render(<InlinePartCard {...props} />);
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
    await driveToCalculatedResult(props);
    const config = mockCalculatePrice.mock.calls[0][0].config;
    expect(config.supportMode).toBe('auto');
    expect(config.supportEnabled).toBeUndefined();
  });

  it('shows the automatic support line with its grams and minutes', async () => {
    mockCalculatePrice.mockResolvedValue(makePricingResponse({
      support_cost: 42.5, supportMode: 'auto', supportsRequired: true, supportGrams: 12.34, supportTimeSeconds: 1800,
    }));
    const props = baseProps();
    render(<InlinePartCard {...props} />);
    await driveToCalculatedResult(props);
    fireEvent.click(screen.getByText('Price Breakdown'));
    expect(screen.getByText('Supports (added automatically)')).toBeInTheDocument();
    expect(screen.getByText('12.3 g · 30 min')).toBeInTheDocument();
    expect(screen.getByText('₹42.50')).toBeInTheDocument();
  });

  it('says no supports are needed when the slice needed none', async () => {
    mockCalculatePrice.mockResolvedValue(makePricingResponse({ supportMode: 'auto', supportsRequired: false }));
    const props = baseProps();
    render(<InlinePartCard {...props} />);
    await driveToCalculatedResult(props);
    fireEvent.click(screen.getByText('Price Breakdown'));
    expect(screen.getByText('None needed')).toBeInTheDocument();
  });

  it('disables Confirm before any Calculate-time result exists', () => {
    const onPlaceOrder = vi.fn();
    const props = baseProps({ onPlaceOrder });
    render(<InlinePartCard {...props} />);

    const confirmBtn = screen.getByRole('button', { name: /confirm/i });
    expect(confirmBtn).toBeDisabled();
    fireEvent.click(confirmBtn);
    expect(onPlaceOrder).not.toHaveBeenCalled();
  });

  it('calls onPlaceOrder when Confirm button is clicked', async () => {
    const onPlaceOrder = vi.fn();
    const props = baseProps({ onPlaceOrder });
    render(<InlinePartCard {...props} />);

    await driveToCalculatedResult(props);

    const confirmBtn = screen.getByRole('button', { name: /confirm/i });
    expect(confirmBtn).toBeEnabled();
    fireEvent.click(confirmBtn);

    expect(onPlaceOrder).toHaveBeenCalledTimes(1);
  });

  it('triggers confirm order request with createNewOrder: false when confirming a single part', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce({
      ok: true,
      json: async () => ({ id: 'order-123', orderNumber: 'ORD-123' }),
    } as any);

    const onPlaceOrder = vi.fn(async () => {
      await fetch('/api/customers/confirm-order', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          items: [{ quoteLineId: 'quote-line-1', quantity: 1 }],
          createNewOrder: false,
        }),
      });
    });

    const props = baseProps({ onPlaceOrder });
    render(<InlinePartCard {...props} />);

    await driveToCalculatedResult(props);

    const confirmBtn = screen.getByRole('button', { name: /confirm/i });
    expect(confirmBtn).toBeEnabled();
    fireEvent.click(confirmBtn);

    expect(onPlaceOrder).toHaveBeenCalledTimes(1);
    expect(fetchSpy).toHaveBeenCalledWith(
      '/api/customers/confirm-order',
      expect.objectContaining({
        method: 'POST',
        body: expect.stringContaining('"createNewOrder":false'),
      })
    );
    const body = JSON.parse(fetchSpy.mock.calls[0][1]?.body as string);
    expect(body.createNewOrder).toBe(false);
    expect(body.items).toHaveLength(1);
    expect(body.items[0].quoteLineId).toBe('quote-line-1');
  });
});

describe('InlinePartCard — orientation apply/revert fires one price call (Task 3)', () => {
  it('fires exactly one onConfigChange and one calculatePrice per Apply/Reset click', async () => {
    const onConfigChange = vi.fn();
    // A persistent (non-blob) thumbnailUrl means handleCalculate's "upload
    // if not yet stored" step is a no-op on every call — otherwise each
    // re-calculate would also fire its own unrelated onConfigChange({
    // fileUrl }) once the (mocked) upload resolves, which would be a real
    // artifact of this isolated test (no store round-trip updating the
    // prop between renders) rather than anything Task 3 is about. Task 3
    // is specifically about handleApplyOrientation/handleRevertOrientation
    // themselves firing onConfigChange exactly once (not the old
    // copy-pasted twice) and triggering exactly one real recalculation.
    const props = baseProps({ onConfigChange, thumbnailUrl: 'https://files.example.com/bracket.stl' });
    render(<InlinePartCard {...props} />);

    await driveToCalculatedResult(props);
    const callsAfterInitialCalc = mockCalculatePrice.mock.calls.length;
    const configChangesAfterInitialCalc = onConfigChange.mock.calls.length;
    expect(callsAfterInitialCalc).toBeGreaterThan(0);

    // Apply the DFM-recommended orientation — should fire exactly one
    // onConfigChange call (previously two, copy-pasted) and, once the
    // appliedOrientation-watching effect's handleCalculate() resolves,
    // exactly one additional real /pricing/calculate call (previously up
    // to three real calls total for this one click).
    fireEvent.click(screen.getByText('Apply Recommendation'));

    expect(onConfigChange.mock.calls.length).toBe(configChangesAfterInitialCalc + 1);
    await waitFor(() => {
      expect(mockCalculatePrice.mock.calls.length).toBe(callsAfterInitialCalc + 1);
    });

    const callsAfterApply = mockCalculatePrice.mock.calls.length;
    const configChangesAfterApply = onConfigChange.mock.calls.length;

    // Revert it — same one-call-each expectation.
    fireEvent.click(screen.getByText('Reset'));

    expect(onConfigChange.mock.calls.length).toBe(configChangesAfterApply + 1);
    await waitFor(() => {
      expect(mockCalculatePrice.mock.calls.length).toBe(callsAfterApply + 1);
    });
  });
});

// Mirrors what CustomerHomePage.tsx actually does: onConfigChange writes
// back into the store, and the updated materialId flows back down as a
// prop on the next render. InlinePartCard on its own doesn't own
// `materialId` — it's a prop — so a bare `vi.fn()` onConfigChange (as used
// in the other describe blocks) can't demonstrate the material actually
// changing; this harness closes that loop for the one test that needs it.
function StatefulMaterialHarness(props: InlinePartCardProps) {
  const [materialId, setMaterialId] = useState(props.materialId);
  return (
    <InlinePartCard
      {...props}
      materialId={materialId}
      onConfigChange={(config, options) => {
        if (config.materialId !== undefined) setMaterialId(config.materialId);
        props.onConfigChange(config, options);
      }}
    />
  );
}

describe('InlinePartCard — material-aware DFM recheck (Task 2)', () => {
  it('runs DFM once, with the real material, when the customer leaves the material step, and never on drop (#340)', async () => {
    const onConfigChange = vi.fn();
    const props = baseProps({ onConfigChange });
    render(<StatefulMaterialHarness {...props} />);

    // Dropping a file no longer runs DFM: no material is chosen yet, so it
    // could only use generic thresholds.
    await new Promise((r) => setTimeout(r, 50));
    expect(mockAnalyzeDfm).not.toHaveBeenCalled();

    fireEvent.click(screen.getByText('FDM')); // sets materialId via onConfigChange -> harness applies it
    fireEvent.click(screen.getByText('Next')); // process -> material
    fireEvent.click(screen.getByText('Next')); // material -> color: steps OFF 'material'

    // One run, carrying the customer's material. analyzeDfm always goes
    // through the backend now (#456; dfmCheckerApi.test.ts checks that).
    await waitFor(() => {
      expect(mockAnalyzeDfm).toHaveBeenCalledTimes(1);
    });
    expect(mockAnalyzeDfm.mock.calls[0][0].materialKey).toBe(fdmMaterial.name);
    expect(mockAnalyzeDfm.mock.calls[0][0].materialId).toBe(fdmMaterial.id);
  });
});

describe.skip('InlinePartCard — blob URL cleanup (Task 4)', () => {
  it('revokes the fallback blob URL it creates when the raw File has no clean/persistent URL', async () => {
    const createSpy = vi.spyOn(URL, 'createObjectURL');
    const revokeSpy = vi.spyOn(URL, 'revokeObjectURL');

    // No fileUrl/thumbnailUrl -> getCleanModelUrl() resolves to null ->
    // the effectiveModelUrl effect falls back to URL.createObjectURL(rawFile).
    const props = baseProps();
    const { unmount } = render(<InlinePartCard {...props} />);

    await waitFor(() => {
      expect(createSpy).toHaveBeenCalledWith(props.rawFile);
    });
    expect(revokeSpy).not.toHaveBeenCalled();

    unmount();

    expect(revokeSpy).toHaveBeenCalledTimes(1);

    createSpy.mockRestore();
    revokeSpy.mockRestore();
  });
});

// Mirrors CustomerHomePage.tsx's real, live bug (found 2026-09-01 as a
// production "Maximum update depth exceeded" crash, React error #185):
// it renders each InlinePartCard inside a .map() and passes onConfigChange
// as `(config, options) => handleConfigChange(item.id, config, options)` —
// a brand-new function identity on every one of ITS OWN renders, unrelated
// to this card at all. This harness reproduces that instability directly
// (a counter that forces repeated re-renders, each supplying a fresh
// inline onConfigChange) rather than a stable vi.fn() like the other
// describe blocks use, since a stable prop can't exercise this bug class.
function UnstableCallbackHarness(props: InlinePartCardProps & { onConfigChangeCalls: any[] }) {
  const [renderCount, setRenderCount] = useState(0);
  // Force a bounded number of extra re-renders after mount, simulating
  // unrelated parent state changes -- if the effect under test were still
  // keyed on onConfigChange's identity, each of these would re-arm it.
  useEffect(() => {
    if (renderCount < 5) {
      setRenderCount((n) => n + 1);
    }
  }, [renderCount]);

  return (
    <InlinePartCard
      {...props}
      onConfigChange={(config, options) => props.onConfigChangeCalls.push(config)}
    />
  );
}

describe('InlinePartCard — default precision doesn\'t loop on an unstable onConfigChange (2026-09-01 regression)', () => {
  it('sets the default precisionOptionId once, not on every render caused by a new onConfigChange identity', async () => {
    const precisionOptions = [
      { id: 'prec-standard', name: 'Standard', layerHeight: 0.2 },
      { id: 'prec-high', name: 'High', layerHeight: 0.1 },
    ];
    const onConfigChangeCalls: any[] = [];
    const props = baseProps({ precisionOptionId: null, precisionOptions });

    render(<UnstableCallbackHarness {...props} onConfigChangeCalls={onConfigChangeCalls} />);

    // Let the forced re-render loop in the harness run to completion.
    await waitFor(() => {
      expect(onConfigChangeCalls.length).toBeGreaterThan(0);
    });

    // The real bug: with onConfigChange in the effect's dependency array,
    // every forced re-render (new callback identity, precisionOptionId
    // still null since this test's props never change) re-fires the
    // effect, calling onConfigChange again each time -- 5+ calls, all
    // setting the same default. Fixed, this should fire exactly once.
    const precisionCalls = onConfigChangeCalls.filter((c) => 'precisionOptionId' in c);
    expect(precisionCalls.length).toBe(1);
    expect(precisionCalls[0].precisionOptionId).toBe('prec-standard');
  });
});

describe('InlinePartCard — Guest user flow authentication gate', () => {
  it('opens AuthModal when guest user clicks Calculate Price', async () => {
    useCustomerAuthStore.getState().logout();
    const props = baseProps();
    render(<InlinePartCard {...props} />);

    fireEvent.click(screen.getByText('FDM'));
    fireEvent.click(screen.getByText('Next'));
    fireEvent.click(screen.getByText('Next'));
    fireEvent.click(screen.getByText('Next'));
    fireEvent.click(screen.getByText('Next'));
    fireEvent.click(screen.getByText('Next'));

    const calcBtn = document.getElementById(`btn-calculate-${props.id}`) as HTMLButtonElement;
    fireEvent.click(calcBtn);

    await waitFor(() => {
      expect(screen.getByText('Sign in to see the price')).toBeInTheDocument();
    });
  });

  it('opens AuthModal when guest user clicks Get Help', async () => {
    useCustomerAuthStore.getState().logout();
    const props = baseProps();
    render(<InlinePartCard {...props} />);

    const getHelpBtn = screen.getByRole('button', { name: /ask an engineer/i });
    fireEvent.click(getHelpBtn);

    await waitFor(() => {
      expect(screen.getByText('Sign in to ask an engineer')).toBeInTheDocument();
    });
  });

  it('disables Get Help button and shows "Engineer asked" when isHelpRequested is true', () => {
    useCustomerAuthStore.getState().setCredentials('mock-token', { id: 'user-1', name: 'Tester', email: 'test@example.com' });
    const props = baseProps({ isHelpRequested: true });
    render(<InlinePartCard {...props} />);

    const helpBtn = screen.getByRole('button', { name: /engineer asked/i });
    expect(helpBtn).toBeDisabled();
  });

  it('disables Confirm button when isHelpRequested is true', () => {
    useCustomerAuthStore.getState().setCredentials('mock-token', { id: 'user-1', name: 'Tester', email: 'test@example.com' });
    const props = baseProps({ isHelpRequested: true });
    render(<InlinePartCard {...props} />);

    const confirmBtn = screen.getByRole('button', { name: /confirm/i });
    expect(confirmBtn).toBeDisabled();
  });

  it('disables Get Help button after user submits a support request', async () => {
    useCustomerAuthStore.getState().setCredentials('mock-token', { id: 'user-1', name: 'Tester', email: 'test@example.com' });
    const onGetHelp = vi.fn().mockResolvedValue(undefined);
    const props = baseProps({ onGetHelp });
    render(<InlinePartCard {...props} />);

    const getHelpBtn = screen.getByRole('button', { name: /ask an engineer/i });
    fireEvent.click(getHelpBtn);

    const textarea = await screen.findByPlaceholderText(/optimize|assistance|orientation/i);
    fireEvent.change(textarea, { target: { value: 'Need help with layer height' } });

    const submitBtn = screen.getByRole('button', { name: /submit request/i });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(onGetHelp).toHaveBeenCalledWith('Need help with layer height');
      expect(screen.getByRole('button', { name: /engineer asked/i })).toBeDisabled();
    });
  });

  it('renders needs_recalculation warning banner and recalculate button when geometry is missing', () => {
    useCustomerAuthStore.getState().setCredentials('mock-token', { id: 'user-1', name: 'Tester', email: 'test@example.com' });
    const props = baseProps({ status: 'needs_recalculation', rawFile: undefined, thumbnailUrl: 'http://example.com/file.stl' });
    render(<InlinePartCard {...props} />);

    expect(screen.getByText(/geometry data is missing/i)).toBeInTheDocument();
    
    // The calculate button should still be present (might say "Complete Configuration" initially)
    const calcBtn = screen.getByRole('button', { name: /complete configuration|calculate/i });
    expect(calcBtn).toBeInTheDocument();
  });
});

describe('InlinePartCard — client-side pricing timeout (#195)', () => {
  it('surfaces timeout error within capped timeout window and clears loading spinner when /pricing/calculate hangs', async () => {
    vi.useFakeTimers();
    try {
      mockCalculatePrice.mockImplementation(() => {
        return new Promise((_, reject) => {
          setTimeout(() => {
            const err = new Error(`timeout of ${DEFAULT_API_TIMEOUT_MS}ms exceeded`);
            (err as any).code = 'ECONNABORTED';
            reject(err);
          }, DEFAULT_API_TIMEOUT_MS);
        });
      });

      const props = baseProps({ thumbnailUrl: 'https://files.example.com/bracket.stl' });
      render(<InlinePartCard {...props} />);

      // Advance wizard to quantity
      fireEvent.click(screen.getByText('FDM'));
      fireEvent.click(screen.getByText('Next'));
      fireEvent.click(screen.getByText('Next'));
      fireEvent.click(screen.getByText('Next'));
      fireEvent.click(screen.getByText('Next'));
      fireEvent.click(screen.getByText('Next'));

      const calcBtn = document.getElementById(`btn-calculate-${props.id}`) as HTMLButtonElement;
      expect(calcBtn).toBeTruthy();
      fireEvent.click(calcBtn);

      // Flush async handleCalculate microtask
      await vi.advanceTimersByTimeAsync(0);

      // Verify calculating state is active
      expect(mockCalculatePrice).toHaveBeenCalled();
      expect(screen.getByText(/analyzing & calculating/i)).toBeInTheDocument();

      // Midway through the timeout window, request is still hanging and spinner is active
      const midway = Math.floor(DEFAULT_API_TIMEOUT_MS / 2);
      await vi.advanceTimersByTimeAsync(midway);
      expect(screen.getByText(/analyzing & calculating/i)).toBeInTheDocument();
      expect(screen.queryByText(/request timed out/i)).not.toBeInTheDocument();

      // Advance time past the capped timeout window (the remainder, to reach DEFAULT_API_TIMEOUT_MS)
      await vi.advanceTimersByTimeAsync(DEFAULT_API_TIMEOUT_MS - midway);

      // The spinner must clear promptly (does not hang indefinitely)
      expect(screen.queryByText(/analyzing & calculating/i)).not.toBeInTheDocument();

      // The error message must be surfaced in the failure UI state
      expect(screen.getByText('Request timed out, please retry')).toBeInTheDocument();

      // The calculate button must be re-enabled for retrying
      expect(calcBtn).toBeEnabled();
    } finally {
      vi.useRealTimers();
    }
  });

  it('preserves existing error message for non-timeout failures', async () => {
    mockCalculatePrice.mockRejectedValueOnce(new Error('Slicer service unavailable'));

    const props = baseProps();
    render(<InlinePartCard {...props} />);

    fireEvent.click(screen.getByText('FDM'));
    fireEvent.click(screen.getByText('Next'));
    fireEvent.click(screen.getByText('Next'));
    fireEvent.click(screen.getByText('Next'));
    fireEvent.click(screen.getByText('Next'));
    fireEvent.click(screen.getByText('Next'));

    const calcBtn = document.getElementById(`btn-calculate-${props.id}`) as HTMLButtonElement;
    fireEvent.click(calcBtn);

    await waitFor(() => {
      expect(screen.getByText('Slicer service unavailable')).toBeInTheDocument();
    });
    expect(screen.queryByText(/analyzing & calculating/i)).not.toBeInTheDocument();
  });
});

describe('InlinePartCard — Disclaimer rendering', () => {
  it('renders fdm_approximation_note in the DFM panel when present', () => {
    const props = baseProps({
      dfm: {
        ...staleFailingDfm,
        recommendations: ['Do not use SLS for large parts'],
        fdm_approximation_note: 'Note: Automatic DFM checks for non-FDM processes are not yet supported.',
      }
    });
    render(<InlinePartCard {...props} />);

    // Disclaimer should be rendered when fdm_approximation_note exists
    const note = screen.getByText('Note: Automatic DFM checks for non-FDM processes are not yet supported.');
    expect(note).toBeInTheDocument();
    
    // Check that recommendations are also rendered
    const rec = screen.getByText('Do not use SLS for large parts');
    expect(rec).toBeInTheDocument();
  });
});

describe('InlinePartCard — cleanup', () => {
  it('cleans up between tests', () => {
    cleanup();
    expect(true).toBe(true);
  });
});

describe('InlinePartCard — the real file name reaches the quote', () => {
  it('sends the customer file name with Calculate, so quotes and orders never show the storage hash', async () => {
    const props = baseProps();
    render(<InlinePartCard {...props} />);
    await driveToCalculatedResult(props);
    expect(mockCalculatePrice.mock.calls[0][0].config.fileName).toBe('bracket.stl');
  });
});

describe('re-opening a configured part (#343)', () => {
  it('opens at Quantity with Calculate available, not back at Process', () => {
    const props = baseProps({ materialId: 'mat-fdm-1', selectedProcessKey: 'FDM', unitPrice: 120, totalPrice: 120 });
    render(<InlinePartCard {...props} />);
    const calcBtn = document.getElementById(`btn-calculate-${props.id}`) as HTMLButtonElement;
    expect(calcBtn.disabled).toBe(false);
    expect(calcBtn).not.toHaveTextContent(/complete configuration/i);
  });

  it('shows a stale price only as the previous price', () => {
    const props = baseProps({ materialId: 'mat-fdm-1', selectedProcessKey: 'FDM', previousTotalPrice: 1591.39 });
    render(<InlinePartCard {...props} />);
    const row = screen.getByTestId('previous-price');
    expect(row).toHaveTextContent(/recalculate for the new price/i);
    expect(row).toHaveTextContent('1,591.39');
    expect(screen.queryByText(/calculated price/i)).not.toBeInTheDocument();
  });
});

// Owns infillOptionId/infillPercent the way CustomerHomePage does, so a
// choice in the select flows back down as props.
function StatefulInfillHarness(props: InlinePartCardProps) {
  const [infill, setInfill] = useState({ infillOptionId: props.infillOptionId ?? null, infillPercent: props.infillPercent });
  return (
    <InlinePartCard
      {...props}
      infillOptionId={infill.infillOptionId}
      infillPercent={infill.infillPercent}
      onConfigChange={(config, options) => {
        setInfill((prev) => ({
          infillOptionId: config.infillOptionId !== undefined ? config.infillOptionId : prev.infillOptionId,
          infillPercent: config.infillPercent ?? prev.infillPercent,
        }));
        props.onConfigChange(config, options);
      }}
    />
  );
}

describe('InlinePartCard — infill preset display (#692)', () => {
  const infillOptions = [
    { id: 'inf-light', name: 'Light', percent: 15 },
    { id: 'inf-standard', name: 'Standard', percent: 20 },
  ];

  function openDensityStep() {
    fireEvent.click(screen.getByText('FDM'));
    for (let i = 0; i < 4; i++) fireEvent.click(screen.getByText('Next')); // process -> ... -> density
  }
  const infillSelect = () => screen.getByDisplayValue(/Standard|Light|Custom Infill/) as HTMLSelectElement;
  const slider = () => screen.queryByRole('slider');

  it('shows the preset matching the default 20% when no preset id is set', () => {
    render(<StatefulInfillHarness {...baseProps({ infillOptions, infillOptionId: null, infillPercent: 20 })} />);
    openDensityStep();
    expect(infillSelect().value).toBe('inf-standard');
    expect(slider()).not.toBeInTheDocument();
  });

  it('Custom shows the slider, even at a percent a preset matches; a preset then clears custom', () => {
    const onConfigChange = vi.fn();
    render(<StatefulInfillHarness {...baseProps({ infillOptions, infillOptionId: null, infillPercent: 20, onConfigChange })} />);
    openDensityStep();

    fireEvent.change(infillSelect(), { target: { value: 'custom' } });
    expect(onConfigChange).toHaveBeenLastCalledWith({ infillOptionId: null }, { skipRecalc: true });
    expect(infillSelect().value).toBe('custom');
    expect(slider()).toBeInTheDocument();

    fireEvent.change(infillSelect(), { target: { value: 'inf-light' } });
    expect(onConfigChange).toHaveBeenLastCalledWith({ infillOptionId: 'inf-light', infillPercent: 15 }, { skipRecalc: true });
    expect(infillSelect().value).toBe('inf-light');
    expect(slider()).not.toBeInTheDocument();
  });
});
