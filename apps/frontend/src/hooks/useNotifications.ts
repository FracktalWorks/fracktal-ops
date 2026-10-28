import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiClient } from '@/lib/api';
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
  const isAuthenticated = isCustomerAuth || isStaffAuth;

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

  // 2. Notifications list query
  const notificationsQuery = useQuery<NotificationListResponse>({
    queryKey: NOTIFICATION_QUERY_KEYS.list(params),
    queryFn: async () => {
      const res = await apiClient.get('/notifications', {
        params: {
          unread_only: params?.unreadOnly,
          category: params?.category,
          limit: params?.limit || 20,
        },
      });
      return res.data;
    },
    enabled: isAuthenticated,
    staleTime: 10000,
  });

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
    notifications: notificationsQuery.data?.items || [],
    unreadCount: unreadCountQuery.data?.count || 0,
    isLoading: notificationsQuery.isLoading,
    isError: notificationsQuery.isError,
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
