
import React, { useState } from 'react';
import {
  Bell,
  CheckCheck,
  RefreshCw,
  Sparkles,
  Inbox,
  AlertCircle
} from 'lucide-react';
import { PopoverContent } from '@/components/ui/popover';
import { NotificationItem } from '@/components/notifications/NotificationItem';
import { useNotifications } from '@/hooks/useNotifications';
import { cn } from '@/lib/utils';

interface NotificationPopoverProps {
  onClose?: () => void;
}

export function NotificationPopover({ onClose }: NotificationPopoverProps) {
  const [filterUnread, setFilterUnread] = useState(false);
  const {
    notifications,
    unreadCount,
    hasNextPage,
    fetchNextPage,
    isFetchingNextPage,
    isLoadMoreError,
    isLoading,
    isError,
    refetch,
    markAsRead,
    markAllAsRead,
    isMarkingAll,
  } = useNotifications({ unreadOnly: filterUnread });

  const displayedNotifications = filterUnread
    ? notifications.filter((n) => !n.readAt)
    : notifications;

  return (
    <PopoverContent
      align="end"
      sideOffset={8}
      className="w-[380px] sm:w-[420px] p-0 rounded-2xl border-border/60 bg-card/95 backdrop-blur-xl shadow-2xl overflow-hidden animate-in fade-in zoom-in-95 duration-200"
    >
      {/* Header */}
      <div className="flex items-center justify-between px-4 py-3.5 border-b border-border/50 bg-secondary/30">
        <div className="flex items-center gap-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-primary/10 text-primary border border-primary/20">
            <Bell className="h-3.5 w-3.5" />
          </div>
          <div>
            <h3 className="text-sm font-semibold text-foreground tracking-tight flex items-center gap-2">
              Notifications
              {unreadCount > 0 && (
                <span className="flex h-4 min-w-4 px-1.5 items-center justify-center rounded-full bg-primary text-[10px] font-bold text-primary-foreground shadow-sm">
                  {unreadCount}
                </span>
              )}
            </h3>
          </div>
        </div>

        {unreadCount > 0 && (
          <button
            onClick={() => markAllAsRead()}
            disabled={isMarkingAll}
            className="flex items-center gap-1.5 text-xs text-primary hover:text-primary/80 font-medium px-2 py-1 rounded-md hover:bg-primary/10 transition-colors disabled:opacity-50"
            title="Mark all as read"
          >
            <CheckCheck className="h-3.5 w-3.5" />
            <span>Mark all read</span>
          </button>
        )}
      </div>

      {/* Filter Tabs */}
      <div className="flex items-center gap-1 px-4 py-2 border-b border-border/40 bg-secondary/15">
        <button
          onClick={() => setFilterUnread(false)}
          className={cn(
            'px-3 py-1 rounded-lg text-xs font-medium transition-all duration-150',
            !filterUnread
              ? 'bg-background text-foreground shadow-sm border border-border/60'
              : 'text-muted-foreground hover:text-foreground hover:bg-secondary/50'
          )}
        >
          All
        </button>
        <button
          onClick={() => setFilterUnread(true)}
          className={cn(
            'px-3 py-1 rounded-lg text-xs font-medium transition-all duration-150 flex items-center gap-1.5',
            filterUnread
              ? 'bg-background text-foreground shadow-sm border border-border/60'
              : 'text-muted-foreground hover:text-foreground hover:bg-secondary/50'
          )}
        >
          <span>Unread</span>
          {unreadCount > 0 && (
            <span className="h-1.5 w-1.5 rounded-full bg-primary" />
          )}
        </button>
      </div>

      {/* Content Area */}
      <div className="max-h-[380px] min-h-[160px] overflow-y-auto p-2 space-y-1.5 scrollbar-thin">
        {isLoading ? (
          <div className="flex flex-col items-center justify-center py-12 gap-2 text-muted-foreground">
            <RefreshCw className="h-5 w-5 animate-spin text-primary" />
            <span className="text-xs">Loading notifications...</span>
          </div>
        ) : isError ? (
          <div className="flex flex-col items-center justify-center py-10 px-4 text-center gap-2">
            <AlertCircle className="h-6 w-6 text-destructive" />
            <p className="text-xs text-foreground font-medium">Failed to load notifications</p>
            <button
              onClick={() => refetch()}
              className="text-xs text-primary hover:underline flex items-center gap-1 font-medium mt-1"
            >
              <RefreshCw className="h-3 w-3" /> Retry
            </button>
          </div>
        ) : displayedNotifications.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-12 px-4 text-center gap-2.5">
            <div className="h-10 w-10 rounded-full bg-secondary/80 flex items-center justify-center text-muted-foreground">
              {filterUnread ? <CheckCheck className="h-5 w-5 text-primary" /> : <Inbox className="h-5 w-5" />}
            </div>
            <div>
              <p className="text-xs font-semibold text-foreground">
                {filterUnread ? 'All caught up!' : 'No notifications yet'}
              </p>
              <p className="text-[11px] text-muted-foreground mt-0.5 max-w-[220px]">
                {filterUnread
                  ? 'You have read all your notifications.'
                  : 'Important updates regarding your orders, quotes, and projects will appear here.'}
              </p>
            </div>
          </div>
        ) : (
          <>
            {displayedNotifications.map((notification) => (
              <NotificationItem
                key={notification.id}
                notification={notification}
                onMarkAsRead={markAsRead}
                onClosePopover={onClose}
              />
            ))}
            {isLoadMoreError && (
              <div className="flex items-center justify-between px-3 py-2 text-xs text-destructive bg-destructive/10 rounded-lg">
                <span>Failed to load more notifications</span>
                <button
                  type="button"
                  onClick={() => fetchNextPage()}
                  disabled={isFetchingNextPage}
                  className="inline-flex items-center gap-1 font-medium text-primary hover:underline disabled:opacity-50"
                >
                  <RefreshCw className="h-3 w-3" />
                  Retry
                </button>
              </div>
            )}
            {hasNextPage && !isLoadMoreError && (
              <div className="pt-1 pb-0.5 flex justify-center">
                <button
                  type="button"
                  onClick={() => fetchNextPage()}
                  disabled={isFetchingNextPage}
                  className="w-full py-2 px-3 rounded-lg text-xs font-medium text-primary hover:bg-primary/10 transition-colors flex items-center justify-center gap-1.5 disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  {isFetchingNextPage ? (
                    <>
                      <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                      <span>Loading more...</span>
                    </>
                  ) : (
                    <span>Load more</span>
                  )}
                </button>
              </div>
            )}
          </>
        )}
      </div>
    </PopoverContent>
  );
}
