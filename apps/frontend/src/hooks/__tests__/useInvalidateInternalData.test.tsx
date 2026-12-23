import { describe, it, expect, vi } from 'vitest';
import { renderHook } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { INTERNAL_QUERY_KEYS, useInvalidateInternalData } from '../useInternalData';

function setup() {
  const client = new QueryClient();
  const spy = vi.spyOn(client, 'invalidateQueries').mockResolvedValue(undefined);
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  const { result } = renderHook(() => useInvalidateInternalData(), { wrapper });
  const keys = () => spy.mock.calls.map((c) => (c[0] as { queryKey: readonly unknown[] }).queryKey);
  return { result, spy, keys };
}

describe('cache refresh after staff changes (#603)', () => {
  it('a change to orders also refreshes the Waiting on customer list and needs-quote orders', async () => {
    const { result, keys } = setup();
    await result.current.invalidateOrders();
    expect(keys()).toEqual([
      INTERNAL_QUERY_KEYS.orders,
      INTERNAL_QUERY_KEYS.needsQuoteOrders,
      INTERNAL_QUERY_KEYS.followUps,
    ]);
  });

  it('a change to quotes also refreshes the Waiting on customer list and needs-quote orders', async () => {
    const { result, keys } = setup();
    await result.current.invalidateQuotes();
    expect(keys()).toEqual([
      INTERNAL_QUERY_KEYS.quotes,
      INTERNAL_QUERY_KEYS.needsQuoteOrders,
      INTERNAL_QUERY_KEYS.followUps,
    ]);
  });

  it('the follow-up list can be refreshed on its own', async () => {
    const { result, keys } = setup();
    await result.current.invalidateFollowUps();
    expect(keys()).toEqual([INTERNAL_QUERY_KEYS.followUps]);
  });

  it('a single order or quote refresh stays narrow', async () => {
    const { result, keys } = setup();
    await result.current.invalidateOrder('o1');
    await result.current.invalidateQuote('q1');
    expect(keys()).toEqual([INTERNAL_QUERY_KEYS.order('o1'), INTERNAL_QUERY_KEYS.quote('q1')]);
  });
});
