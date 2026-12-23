import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import InternalChangeHistory from '../InternalChangeHistory';
import { navSections } from '@/config/navigation';

const query = {
  data: undefined as unknown,
  isLoading: false,
  isError: false,
  isFetchNextPageError: false,
  refetch: vi.fn(),
  fetchNextPage: vi.fn(),
  hasNextPage: false,
  isFetchingNextPage: false,
};
const lastFilters: unknown[] = [];
let role = 'internal';

vi.mock('@/hooks/useInternalData', () => ({
  useChangeHistoryQuery: (filters: unknown, enabled: boolean) => {
    lastFilters.push({ filters, enabled });
    return query;
  },
}));
vi.mock('@/hooks/useReferenceData', () => ({
  useMachinesQuery: () => ({ data: [{ id: 'm1', name: 'Julia Pro' }] }),
  useMaterialsQuery: () => ({ data: [{ id: 'mat1', name: 'PLA' }] }),
  useProcessesQuery: () => ({ data: [{ id: '3f2a9c1e-0000-4000-8000-000000000001', name: 'FDM' }, { id: '3f2a9c1e-0000-4000-8000-000000000002', name: 'SLA' }] }),
}));
vi.mock('@/hooks/usePermissions', () => ({
  usePermissions: () => ({ isAdmin: role === 'admin', role }),
}));

const page = (audit: unknown[], nextCursor: string | null = null) => ({ pages: [{ audit, nextCursor }] });
const editor = { id: 'u1', name: 'Asha', email: 'asha@example.com', role: 'internal' };

function renderPage() {
  return render(
    <MemoryRouter>
      <InternalChangeHistory />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  role = 'internal';
  lastFilters.length = 0;
  Object.assign(query, { data: undefined, isLoading: false, isError: false, isFetchNextPageError: false, hasNextPage: false, isFetchingNextPage: false });
  query.refetch.mockReset();
  query.fetchNextPage.mockReset();
});

describe('Change history page (#611)', () => {
  it('shows who changed what, when, and the old and new values', () => {
    query.data = page([
      { id: 'a1', action: 'update', createdAt: '2026-12-16T05:12:00Z', user: editor,
        changes: [{ scope: 'Material', key: 'PLA.pricePerGram', oldValue: 5, newValue: 7 }] },
      { id: 'a2', action: 'update', createdAt: '2026-12-15T05:12:00Z', user: editor,
        changes: [{ scope: 'MachineMaterial', key: 'm1.mat1.costPerHourOverride', oldValue: 80, newValue: 95 }] },
    ]);
    renderPage();
    const rows = screen.getAllByTestId('change-row');
    expect(rows).toHaveLength(2);
    const first = within(rows[0]);
    expect(first.getByText('16 Dec 2026, 10:42')).toBeTruthy();
    expect(first.getByText('Asha')).toBeTruthy();
    expect(first.getByText('Materials')).toBeTruthy();
    expect(first.getByText('Changed')).toBeTruthy();
    expect(first.getByText('PLA')).toBeTruthy();
    expect(first.getByText('Price per gram (₹)')).toBeTruthy();
    expect(first.getByText('5')).toBeTruthy();
    expect(first.getByText('7')).toBeTruthy();
    expect(within(rows[1]).getByText('Julia Pro · PLA')).toBeTruthy();
    // No raw field names or ids on screen.
    expect(document.body.textContent).not.toMatch(/pricePerGram|costPerHourOverride|m1\.mat1/);
  });

  it('offers app settings history only to admins', () => {
    query.data = page([]);
    renderPage();
    expect(screen.queryByRole('option', { name: 'App settings' })).toBeNull();
    expect(screen.getByRole('option', { name: 'Materials' })).toBeTruthy();

    role = 'admin';
    renderPage();
    expect(screen.getByRole('option', { name: 'App settings' })).toBeTruthy();
  });

  it('filters by area and dates, and clears them', () => {
    query.data = page([]);
    renderPage();
    fireEvent.change(screen.getByLabelText('Area'), { target: { value: 'DfmRule' } });
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-12-01' } });
    expect(lastFilters.at(-1)).toEqual({ filters: { scope: 'DfmRule', fromDay: '2026-12-01' }, enabled: true });
    expect(screen.getByTestId('change-history-empty').textContent).toBe('No changes match these filters.');

    fireEvent.click(screen.getByRole('button', { name: 'Clear filters' }));
    expect(lastFilters.at(-1)).toEqual({ filters: {}, enabled: true });
  });

  it('does not query a backwards date range and says how to fix it', () => {
    query.data = page([]);
    renderPage();
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-12-10' } });
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2026-12-01' } });
    expect((lastFilters.at(-1) as { enabled: boolean }).enabled).toBe(false);
    expect(screen.getByRole('alert').textContent).toMatch(/From date is after the To date/);
  });

  it('loads older changes on demand', () => {
    query.data = page([
      { id: 'a1', action: 'create', createdAt: '2026-12-16T05:12:00Z', user: editor,
        changes: [{ scope: 'Infill', key: 'Light (10%)', oldValue: null, newValue: { percent: 10 } }] },
    ], 'cursor-1');
    query.hasNextPage = true;
    renderPage();
    expect(screen.getByText('Added')).toBeTruthy();
    expect(screen.getByText('Percent: 10')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Load more' }));
    expect(query.fetchNextPage).toHaveBeenCalledTimes(1);
  });

  it('explains an empty page that still has older changes to search', () => {
    query.data = page([], 'cursor-1');
    query.hasNextPage = true;
    renderPage();
    expect(screen.queryByTestId('change-history-empty')).toBeNull();
    expect(screen.getByText(/Load more to keep looking/)).toBeTruthy();
  });

  it("names a machine's process instead of showing its id", () => {
    const FDM = '3f2a9c1e-0000-4000-8000-000000000001';
    const SLA = '3f2a9c1e-0000-4000-8000-000000000002';
    query.data = page([
      { id: 'a1', action: 'create', createdAt: '2026-12-16T05:12:00Z', user: editor,
        changes: [{ scope: 'Machine', key: 'Julia Pro', oldValue: null, newValue: { name: 'Julia Pro', processId: FDM } }] },
      { id: 'a2', action: 'update', createdAt: '2026-12-16T05:00:00Z', user: editor,
        changes: [{ scope: 'Machine', key: 'Julia Pro.processId', oldValue: FDM, newValue: SLA }] },
    ]);
    renderPage();
    const rows = screen.getAllByTestId('change-row');
    expect(within(rows[0]).getByText('Name: Julia Pro · Process: FDM')).toBeTruthy();
    expect(within(rows[1]).getByText('Process')).toBeTruthy();
    expect(within(rows[1]).getByText('FDM')).toBeTruthy();
    expect(within(rows[1]).getByText('SLA')).toBeTruthy();
    expect(document.body.textContent).not.toContain('3f2a9c1e');
  });

  it('keeps loaded changes when older ones fail to load', () => {
    query.data = page([
      { id: 'a1', action: 'update', createdAt: '2026-12-16T05:12:00Z', user: editor,
        changes: [{ scope: 'Material', key: 'PLA.pricePerGram', oldValue: 5, newValue: 7 }] },
    ], 'cursor-1');
    Object.assign(query, { isError: true, isFetchNextPageError: true, hasNextPage: true });
    renderPage();
    expect(screen.getAllByTestId('change-row')).toHaveLength(1);
    expect(screen.queryByTestId('change-history-error')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Load more' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(query.fetchNextPage).toHaveBeenCalledTimes(1);
    expect(query.refetch).not.toHaveBeenCalled();
  });

  it('shows an error with Retry', () => {
    query.isError = true;
    renderPage();
    expect(screen.getByTestId('change-history-error')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(query.refetch).toHaveBeenCalledTimes(1);
  });

  it('is in the staff sidebar for internal and admin', () => {
    const item = navSections.flatMap((s) => s.items).find((i) => i.path === '/dashboard/change-history');
    expect(item?.label).toBe('Change history');
    expect(item?.allowedRoles).toEqual(['internal', 'admin']);
  });
});
