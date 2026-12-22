import { useCallback, useMemo, useRef } from 'react';
import { useInfiniteQuery, useMutation, useQuery, useQueryClient, type InfiniteData } from '@tanstack/react-query';
import { apiClient, isStaffPath } from '@/lib/api';
import { useCustomerAuthStore, useStaffAuthStore } from '@/store/authStore';

export interface NotificationItem {
  id: string;
  eventType: string;
  category: string;
  title: string;
  body: string;
  actionUrl: string | null;
  entityType: string | null;
  entityId: string | null;
  readAt: string | null;
  createdAt: string;
  expiresAt: string | null;
}

export interface NotificationListResponse {
  items: NotificationItem[];
  nextCursor: string | null;
}

export const NOTIFICATION_QUERY_KEYS = {
  all: ['notifications'] as const,
  list: (params?: { unreadOnly?: boolean; category?: string; limit?: number }) =>
    ['notifications', 'list', params] as const,
  unreadCount: ['notifications', 'unread-count'] as const,
};

export function useNotifications(params?: { unreadOnly?: boolean; category?: string; limit?: number }) {
  const queryClient = useQueryClient();

  // Check auth from either portal
  const isCustomerAuth = useCustomerAuthStore((s) => s.isAuthenticated);
  const isStaffAuth = useStaffAuthStore((s) => s.isAuthenticated);
  // apiClient sends the session of the portal this page belongs to, so poll
  // only when that portal is signed in. Checking either portal sent a staff
  // member on a customer page unauthenticated requests: 401s every 30 s and
  // a bell that said "Failed to load notifications" (#466 review).
  const isAuthenticated = isStaffPath() ? isStaffAuth : isCustomerAuth;

  // 1. Unread count query (polls every 30 seconds)
  const unreadCountQuery = useQuery<{ count: number }>({
    queryKey: NOTIFICATION_QUERY_KEYS.unreadCount,
    queryFn: async () => {
      const res = await apiClient.get('/notifications/unread-count');
      return res.data;
    },
    enabled: isAuthenticated,
    refetchInterval: 30000,
    staleTime: 10000,
  });

  // 2. Notifications infinite list query (cursor-based pagination)
  const notificationsQuery = useInfiniteQuery<
    NotificationListResponse,
    Error,
    InfiniteData<NotificationListResponse, string | undefined>,
    ReturnType<typeof NOTIFICATION_QUERY_KEYS.list>,
    string | undefined
  >({
    queryKey: NOTIFICATION_QUERY_KEYS.list(params),
    initialPageParam: undefined,
    queryFn: async ({ pageParam }) => {
      const res = await apiClient.get('/notifications', {
        params: {
          unread_only: params?.unreadOnly,
          category: params?.category,
          limit: params?.limit || 20,
          ...(pageParam ? { cursor: pageParam } : {}),
        },
      });
      return res.data;
    },
    getNextPageParam: (lastPage) => lastPage.nextCursor ?? undefined,
    enabled: isAuthenticated,
    staleTime: 10000,
  });

  const notifications = useMemo(() => {
    const pages = notificationsQuery.data?.pages ?? [];
    const seen = new Set<string>();
    const merged: NotificationItem[] = [];
    for (const page of pages) {
      for (const item of page.items) {
        if (!seen.has(item.id)) {
          seen.add(item.id);
          merged.push(item);
        }
      }
    }
    return merged;
  }, [notificationsQuery.data]);

  const pages = notificationsQuery.data?.pages ?? [];
  const nextCursor = pages.length > 0 ? pages[pages.length - 1].nextCursor : null;
  const hasNextPage = Boolean(nextCursor);
  const isFetchingNextPage = notificationsQuery.isFetchingNextPage;
  const isFetchingNextPageRef = useRef(false);
  isFetchingNextPageRef.current = isFetchingNextPage;

  const fetchNextPage = useCallback(() => {
    if (!hasNextPage || isFetchingNextPageRef.current) {
      return;
    }
    isFetchingNextPageRef.current = true;
    void notificationsQuery.fetchNextPage().finally(() => {
      isFetchingNextPageRef.current = false;
    });
  }, [hasNextPage, notificationsQuery]);

  // 3. Mark single notification as read mutation
  const markAsReadMutation = useMutation({
    mutationFn: async (notificationId: string) => {
      const res = await apiClient.patch(`/notifications/${notificationId}/read`);
      return res.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: NOTIFICATION_QUERY_KEYS.all });
    },
  });

  // 4. Mark all as read mutation
  const markAllAsReadMutation = useMutation({
    mutationFn: async () => {
      const res = await apiClient.post('/notifications/read-all');
      return res.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: NOTIFICATION_QUERY_KEYS.all });
    },
  });

  return {
    isAuthenticated,
    notifications,
    unreadCount: unreadCountQuery.data?.count || 0,
    nextCursor,
    hasNextPage,
    fetchNextPage,
    isFetchingNextPage,
    isLoadMoreError: notificationsQuery.isFetchNextPageError,
    isLoading: notificationsQuery.isLoading,
    isError: notificationsQuery.isError && notifications.length === 0,
    error: notificationsQuery.error,
    refetch: () => {
      notificationsQuery.refetch();
      unreadCountQuery.refetch();
    },
    markAsRead: (id: string) => markAsReadMutation.mutate(id),
    markAllAsRead: () => markAllAsReadMutation.mutate(),
    isMarkingRead: markAsReadMutation.isPending,
    isMarkingAll: markAllAsReadMutation.isPending,
  };
}
