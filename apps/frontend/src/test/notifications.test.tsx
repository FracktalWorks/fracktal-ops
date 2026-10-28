import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import React from 'react';
import { BrowserRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Popover } from '@/components/ui/popover';
import { NotificationBell } from '@/components/notifications/NotificationBell';
import { NotificationItem } from '@/components/notifications/NotificationItem';
import { NotificationPopover } from '@/components/notifications/NotificationPopover';
import * as useNotificationsHook from '@/hooks/useNotifications';
import type { NotificationItem as NotificationItemType } from '@/hooks/useNotifications';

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
    vi.clearAllMocks();
  });

  describe('NotificationBell', () => {
    it('renders with zero unread count without badge', () => {
      vi.spyOn(useNotificationsHook, 'useNotifications').mockReturnValue({
        notifications: [],
        unreadCount: 0,
        isLoading: false,
        isError: false,
        error: null,
        refetch: vi.fn(),
        markAsRead: vi.fn(),
        markAllAsRead: vi.fn(),
        isMarkingRead: false,
        isMarkingAll: false,
      });

      renderWithProviders(<NotificationBell />);
      expect(screen.getByRole('button', { name: /open notifications/i })).toBeInTheDocument();
      expect(screen.queryByText('0')).not.toBeInTheDocument();
    });

    it('renders unread badge when unreadCount > 0', () => {
      vi.spyOn(useNotificationsHook, 'useNotifications').mockReturnValue({
        notifications: [mockNotification],
        unreadCount: 3,
        isLoading: false,
        isError: false,
        error: null,
        refetch: vi.fn(),
        markAsRead: vi.fn(),
        markAllAsRead: vi.fn(),
        isMarkingRead: false,
        isMarkingAll: false,
      });

      renderWithProviders(<NotificationBell />);
      expect(screen.getByText('3')).toBeInTheDocument();
    });

    it('renders 9+ badge when unreadCount > 9', () => {
      vi.spyOn(useNotificationsHook, 'useNotifications').mockReturnValue({
        notifications: [],
        unreadCount: 15,
        isLoading: false,
        isError: false,
        error: null,
        refetch: vi.fn(),
        markAsRead: vi.fn(),
        markAllAsRead: vi.fn(),
        isMarkingRead: false,
        isMarkingAll: false,
      });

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
      vi.spyOn(useNotificationsHook, 'useNotifications').mockReturnValue({
        notifications: [mockNotification],
        unreadCount: 1,
        isLoading: false,
        isError: false,
        error: null,
        refetch: vi.fn(),
        markAsRead: vi.fn(),
        markAllAsRead,
        isMarkingRead: false,
        isMarkingAll: false,
      });

      renderWithProviders(
        <Popover open={true}>
          <NotificationPopover />
        </Popover>
      );
      expect(screen.getByText('Notifications')).toBeInTheDocument();
      expect(screen.getByText('Your order has shipped')).toBeInTheDocument();

      const markAllBtn = screen.getByText(/mark all read/i);
      fireEvent.click(markAllBtn);
      expect(markAllAsRead).toHaveBeenCalled();
    });

    it('renders empty state when there are no notifications', () => {
      vi.spyOn(useNotificationsHook, 'useNotifications').mockReturnValue({
        notifications: [],
        unreadCount: 0,
        isLoading: false,
        isError: false,
        error: null,
        refetch: vi.fn(),
        markAsRead: vi.fn(),
        markAllAsRead: vi.fn(),
        isMarkingRead: false,
        isMarkingAll: false,
      });

      renderWithProviders(
        <Popover open={true}>
          <NotificationPopover />
        </Popover>
      );
      expect(screen.getByText('No notifications yet')).toBeInTheDocument();
    });

    it('renders error state with retry button', () => {
      const refetch = vi.fn();
      vi.spyOn(useNotificationsHook, 'useNotifications').mockReturnValue({
        notifications: [],
        unreadCount: 0,
        isLoading: false,
        isError: true,
        error: new Error('Network error'),
        refetch,
        markAsRead: vi.fn(),
        markAllAsRead: vi.fn(),
        isMarkingRead: false,
        isMarkingAll: false,
      });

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
  });
});
