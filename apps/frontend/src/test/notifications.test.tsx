import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, renderHook, waitFor, act } from '@testing-library/react';
import React from 'react';
import { BrowserRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Popover } from '@/components/ui/popover';
import { NotificationBell } from '@/components/notifications/NotificationBell';
import { NotificationItem } from '@/components/notifications/NotificationItem';
import { NotificationPopover } from '@/components/notifications/NotificationPopover';
import * as useNotificationsHook from '@/hooks/useNotifications';
import type { NotificationItem as NotificationItemType } from '@/hooks/useNotifications';
import { apiClient } from '@/lib/api';
import { useCustomerAuthStore, useStaffAuthStore } from '@/store/authStore';

const mockNotification: NotificationItemType = {
  id: 'notif-1',
  eventType: 'order.shipped',
  category: 'order',
  title: 'Your order has shipped',
  body: 'Order FW-1001 is on its way.',
  actionUrl: '/order/order-123',
  entityType: 'order',
  entityId: 'order-123',
  readAt: null,
  createdAt: new Date().toISOString(),
  expiresAt: null,
};

function baseHookResult(overrides: Partial<ReturnType<typeof useNotificationsHook.useNotifications>> = {}) {
  return {
    notifications: [],
    unreadCount: 0,
    nextCursor: null,
    hasNextPage: false,
    fetchNextPage: vi.fn(),
    isFetchingNextPage: false,
    isLoadMoreError: false,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
    isAuthenticated: true,
    markAsRead: vi.fn(),
    markAllAsRead: vi.fn(),
    isMarkingRead: false,
    isMarkingAll: false,
    ...overrides,
  };
}

function renderWithProviders(ui: React.ReactElement) {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
    },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>{ui}</BrowserRouter>
    </QueryClientProvider>
  );
}

describe('Notification Components (Issue #307)', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.clearAllMocks();
  });

  describe('NotificationBell', () => {
    it('renders with zero unread count without badge', () => {
      vi.spyOn(useNotificationsHook, 'useNotifications').mockReturnValue(baseHookResult());

      renderWithProviders(<NotificationBell />);
      expect(screen.getByRole('button', { name: /open notifications/i })).toBeInTheDocument();
      expect(screen.queryByText('0')).not.toBeInTheDocument();
    });

    it('renders unread badge when unreadCount > 0', () => {
      vi.spyOn(useNotificationsHook, 'useNotifications').mockReturnValue(
        baseHookResult({ notifications: [mockNotification], unreadCount: 3 })
      );

      renderWithProviders(<NotificationBell />);
      expect(screen.getByText('3')).toBeInTheDocument();
    });

    it('renders 9+ badge when unreadCount > 9', () => {
      vi.spyOn(useNotificationsHook, 'useNotifications').mockReturnValue(
        baseHookResult({ unreadCount: 15 })
      );

      renderWithProviders(<NotificationBell />);
      expect(screen.getByText('9+')).toBeInTheDocument();
    });
  });

  describe('NotificationItem', () => {
    it('renders title, body, and triggers markAsRead on click', () => {
      const onMarkAsRead = vi.fn();
      const onClose = vi.fn();

      renderWithProviders(
        <NotificationItem
          notification={mockNotification}
          onMarkAsRead={onMarkAsRead}
          onClosePopover={onClose}
        />
      );

      expect(screen.getByText('Your order has shipped')).toBeInTheDocument();
      expect(screen.getByText('Order FW-1001 is on its way.')).toBeInTheDocument();

      fireEvent.click(screen.getByText('Your order has shipped'));
      expect(onMarkAsRead).toHaveBeenCalledWith('notif-1');
    });
  });

  describe('NotificationPopover', () => {
    it('renders notifications list and allows marking all as read', () => {
      const markAllAsRead = vi.fn();
      vi.spyOn(useNotificationsHook, 'useNotifications').mockReturnValue(
        baseHookResult({ notifications: [mockNotification], unreadCount: 1, markAllAsRead })
      );

      renderWithProviders(
        <Popover open={true}>
          <NotificationPopover />
        </Popover>
      );
      expect(screen.getByText('Notifications')).toBeInTheDocument();
      expect(screen.getByText('Your order has shipped')).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /load more/i })).not.toBeInTheDocument();

      const markAllBtn = screen.getByText(/mark all read/i);
      fireEvent.click(markAllBtn);
      expect(markAllAsRead).toHaveBeenCalled();
    });

    it('renders empty state when there are no notifications', () => {
      vi.spyOn(useNotificationsHook, 'useNotifications').mockReturnValue(baseHookResult());

      renderWithProviders(
        <Popover open={true}>
          <NotificationPopover />
        </Popover>
      );
      expect(screen.getByText('No notifications yet')).toBeInTheDocument();
    });

    it('renders error state with retry button', () => {
      const refetch = vi.fn();
      vi.spyOn(useNotificationsHook, 'useNotifications').mockReturnValue(
        baseHookResult({ isError: true, error: new Error('Network error'), refetch })
      );

      renderWithProviders(
        <Popover open={true}>
          <NotificationPopover />
        </Popover>
      );
      expect(screen.getByText('Failed to load notifications')).toBeInTheDocument();

      const retryBtn = screen.getByRole('button', { name: /retry/i });
      fireEvent.click(retryBtn);
      expect(refetch).toHaveBeenCalled();
    });

    it('shows Load more when hasNextPage is true, disables during loading, and hides after final page', () => {
      const fetchNextPage = vi.fn();
      const spy = vi.spyOn(useNotificationsHook, 'useNotifications').mockReturnValue(
        baseHookResult({
          notifications: [mockNotification],
          nextCursor: 'cursor-1',
          hasNextPage: true,
          fetchNextPage,
        })
      );

      const { rerender } = renderWithProviders(
        <Popover open={true}>
          <NotificationPopover />
        </Popover>
      );

      const loadMoreBtn = screen.getByRole('button', { name: /load more/i });
      fireEvent.click(loadMoreBtn);
      expect(fetchNextPage).toHaveBeenCalledTimes(1);

      spy.mockReturnValue(
        baseHookResult({
          notifications: [mockNotification],
          nextCursor: 'cursor-1',
          hasNextPage: true,
          isFetchingNextPage: true,
          fetchNextPage,
        })
      );
      rerender(
        <QueryClientProvider client={new QueryClient()}>
          <BrowserRouter>
            <Popover open={true}>
              <NotificationPopover />
            </Popover>
          </BrowserRouter>
        </QueryClientProvider>
      );
      const loadingBtn = screen.getByRole('button', { name: /loading more/i });
      expect(loadingBtn).toBeDisabled();

      spy.mockReturnValue(
        baseHookResult({
          notifications: [mockNotification],
          nextCursor: null,
          hasNextPage: false,
          fetchNextPage,
        })
      );
      rerender(
        <QueryClientProvider client={new QueryClient()}>
          <BrowserRouter>
            <Popover open={true}>
              <NotificationPopover />
            </Popover>
          </BrowserRouter>
        </QueryClientProvider>
      );
      expect(screen.queryByRole('button', { name: /load more/i })).not.toBeInTheDocument();
    });

    it('keeps existing notifications visible and offers Retry when loading next page fails', () => {
      const fetchNextPage = vi.fn();
      vi.spyOn(useNotificationsHook, 'useNotifications').mockReturnValue(
        baseHookResult({
          notifications: [mockNotification],
          nextCursor: 'cursor-1',
          hasNextPage: true,
          isLoadMoreError: true,
          fetchNextPage,
        })
      );

      renderWithProviders(
        <Popover open={true}>
          <NotificationPopover />
        </Popover>
      );

      expect(screen.getByText('Your order has shipped')).toBeInTheDocument();
      expect(screen.getByText('Failed to load more notifications')).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: /retry/i }));
      expect(fetchNextPage).toHaveBeenCalledTimes(1);
    });
  });

  describe('useNotifications pagination hook', () => {
    function createHookWrapper() {
      const queryClient = new QueryClient({
        defaultOptions: { queries: { retry: false } },
      });
      return ({ children }: { children: React.ReactNode }) => (
        <QueryClientProvider client={queryClient}>
          <BrowserRouter>{children}</BrowserRouter>
        </QueryClientProvider>
      );
    }

    it('requests initial page without cursor, exposes nextCursor, appends next page, and deduplicates overlapping calls', async () => {
      useCustomerAuthStore.setState({ isAuthenticated: true });
      useStaffAuthStore.setState({ isAuthenticated: false });

      const page1Item: NotificationItemType = { ...mockNotification, id: 'notif-1', title: 'First' };
      const page2Item: NotificationItemType = { ...mockNotification, id: 'notif-2', title: 'Second' };

      let resolvePage2: ((val: unknown) => void) | null = null;
      const getSpy = vi.spyOn(apiClient, 'get').mockImplementation(async (url, config) => {
        if (url === '/notifications/unread-count') {
          return { data: { count: 2 } };
        }
        if (url === '/notifications') {
          const cursor = (config?.params as { cursor?: string } | undefined)?.cursor;
          if (!cursor) {
            return { data: { items: [page1Item], nextCursor: 'notif-1' } };
          }
          return new Promise((resolve) => {
            resolvePage2 = resolve;
          });
        }
        throw new Error(`Unexpected URL: ${url}`);
      });

      const { result } = renderHook(() => useNotificationsHook.useNotifications(), {
        wrapper: createHookWrapper(),
      });

      await waitFor(() => {
        expect(result.current.notifications).toHaveLength(1);
      });

      // Initial call had no cursor
      const firstListCall = getSpy.mock.calls.find(([u]) => u === '/notifications');
      expect((firstListCall?.[1]?.params as { cursor?: string } | undefined)?.cursor).toBeUndefined();
      expect(result.current.nextCursor).toBe('notif-1');
      expect(result.current.hasNextPage).toBe(true);

      // Trigger overlapping fetchNextPage calls
      act(() => {
        result.current.fetchNextPage();
        result.current.fetchNextPage();
      });

      await waitFor(() => {
        expect(resolvePage2).not.toBeNull();
      });
      const listCalls = getSpy.mock.calls.filter(([u]) => u === '/notifications');
      expect(listCalls).toHaveLength(2);
      expect((listCalls[1]?.[1]?.params as { cursor?: string } | undefined)?.cursor).toBe('notif-1');

      await act(async () => {
        resolvePage2!({ data: { items: [page1Item, page2Item], nextCursor: null } });
      });

      await waitFor(() => {
        expect(result.current.notifications).toHaveLength(2);
      });
      expect(result.current.notifications.map((n) => n.id)).toEqual(['notif-1', 'notif-2']);
      expect(result.current.nextCursor).toBeNull();
      expect(result.current.hasNextPage).toBe(false);
    });

    it('preserves loaded notifications when next page fails and allows retrying', async () => {
      useCustomerAuthStore.setState({ isAuthenticated: true });
      useStaffAuthStore.setState({ isAuthenticated: false });

      const page1Item: NotificationItemType = { ...mockNotification, id: 'notif-1', title: 'First' };
      const page2Item: NotificationItemType = { ...mockNotification, id: 'notif-2', title: 'Second' };

      let page2Attempts = 0;
      vi.spyOn(apiClient, 'get').mockImplementation(async (url, config) => {
        if (url === '/notifications/unread-count') {
          return { data: { count: 1 } };
        }
        if (url === '/notifications') {
          if (!(config?.params as { cursor?: string } | undefined)?.cursor) {
            return { data: { items: [page1Item], nextCursor: 'notif-1' } };
          }
          page2Attempts += 1;
          if (page2Attempts === 1) {
            throw new Error('Temporary network failure');
          }
          return { data: { items: [page2Item], nextCursor: null } };
        }
        throw new Error(`Unexpected URL: ${url}`);
      });

      const { result } = renderHook(() => useNotificationsHook.useNotifications(), {
        wrapper: createHookWrapper(),
      });

      await waitFor(() => {
        expect(result.current.notifications).toHaveLength(1);
      });

      act(() => {
        result.current.fetchNextPage();
      });

      await waitFor(() => {
        expect(result.current.isLoadMoreError).toBe(true);
      });
      expect(result.current.isError).toBe(false);
      expect(result.current.notifications.map((n) => n.id)).toEqual(['notif-1']);

      // Retry next page
      act(() => {
        result.current.fetchNextPage();
      });

      await waitFor(() => {
        expect(result.current.notifications).toHaveLength(2);
      });
      expect(result.current.isLoadMoreError).toBe(false);
      expect(result.current.notifications.map((n) => n.id)).toEqual(['notif-1', 'notif-2']);
    });
  });
});
