import React from 'react';
import { Bell } from 'lucide-react';
import { Popover, PopoverTrigger } from '@/components/ui/popover';
import { NotificationPopover } from '@/components/notifications/NotificationPopover';
import { useNotifications } from '@/hooks/useNotifications';
import { useUIStore } from '@/store/uiStore';
import { cn } from '@/lib/utils';

interface NotificationBellProps {
  className?: string;
}

export function NotificationBell({ className }: NotificationBellProps) {
  const { unreadCount, isAuthenticated } = useNotifications();
  const isOpen = useUIStore((s) => s.notificationPopoverOpen);
  const setIsOpen = useUIStore((s) => s.setNotificationPopoverOpen);

  // Nobody is signed in to this page's portal: nothing to show.
  if (!isAuthenticated) return null;

  return (
    <Popover open={isOpen} onOpenChange={setIsOpen}>
      <PopoverTrigger asChild>
        <button
          className={cn(
            'relative flex h-8 w-8 items-center justify-center rounded-lg border transition-all duration-200',
            isOpen
              ? 'border-primary/40 bg-primary/10 text-primary shadow-sm shadow-primary/20'
              : 'border-border/60 bg-secondary/50 hover:bg-secondary/80 hover:border-primary/30 text-muted-foreground hover:text-foreground',
            className
          )}
          title={unreadCount > 0 ? `${unreadCount} unread notification(s)` : 'Notifications'}
          aria-label="Open notifications"
        >
          <Bell className="h-3.5 w-3.5" />

          {/* Unread badge with micro-animation */}
          {unreadCount > 0 && (
            <span className="absolute -top-1 -right-1 flex h-4 min-w-4 px-1 items-center justify-center rounded-full bg-primary text-[9px] font-bold text-primary-foreground shadow-md ring-2 ring-background animate-in zoom-in-50 duration-200">
              {unreadCount > 9 ? '9+' : unreadCount}
            </span>
          )}
        </button>
      </PopoverTrigger>

      <NotificationPopover onClose={() => setIsOpen(false)} />
    </Popover>
  );
}
