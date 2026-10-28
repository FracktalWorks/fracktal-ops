import React from 'react';
import { useNavigate } from 'react-router-dom';
import { 
  Package, 
  FileText, 
  CreditCard, 
  HelpCircle, 
  Factory, 
  AlertTriangle, 
  Info,
  Check
} from 'lucide-react';
import { cn } from '@/lib/utils';
import type { NotificationItem as NotificationItemType } from '@/hooks/useNotifications';

interface NotificationItemProps {
  notification: NotificationItemType;
  onMarkAsRead: (id: string) => void;
  onClosePopover?: () => void;
}

function getCategoryIcon(category: string, eventType: string) {
  switch (category) {
    case 'order':
      return <Package className="h-4 w-4 text-blue-500" />;
    case 'quote':
      return <FileText className="h-4 w-4 text-emerald-500" />;
    case 'payment':
      return <CreditCard className="h-4 w-4 text-purple-500" />;
    case 'project':
      return <HelpCircle className="h-4 w-4 text-amber-500" />;
    case 'production':
      return <Factory className="h-4 w-4 text-orange-500" />;
    case 'review':
      return <AlertTriangle className="h-4 w-4 text-rose-500" />;
    default:
      return <Info className="h-4 w-4 text-sky-500" />;
  }
}

function formatRelativeTime(dateString: string): string {
  try {
    const date = new Date(dateString);
    const now = new Date();
    const diffSeconds = Math.floor((now.getTime() - date.getTime()) / 1000);

    if (diffSeconds < 60) return 'Just now';
    if (diffSeconds < 3600) return `${Math.floor(diffSeconds / 60)}m ago`;
    if (diffSeconds < 86400) return `${Math.floor(diffSeconds / 3600)}h ago`;
    if (diffSeconds < 604800) return `${Math.floor(diffSeconds / 86400)}d ago`;

    return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
  } catch {
    return '';
  }
}

export function NotificationItem({
  notification,
  onMarkAsRead,
  onClosePopover,
}: NotificationItemProps) {
  const navigate = useNavigate();
  const isUnread = !notification.readAt;

  const handleClick = (e: React.MouseEvent) => {
    e.stopPropagation();
    if (isUnread) {
      onMarkAsRead(notification.id);
    }
    if (notification.actionUrl) {
      if (onClosePopover) onClosePopover();
      // If actionUrl starts with http, open in new tab or navigate
      if (notification.actionUrl.startsWith('http')) {
        try {
          const url = new URL(notification.actionUrl);
          navigate(url.pathname + url.search);
        } catch {
          window.location.href = notification.actionUrl;
        }
      } else {
        navigate(notification.actionUrl);
      }
    }
  };

  const handleMarkReadOnly = (e: React.MouseEvent) => {
    e.stopPropagation();
    onMarkAsRead(notification.id);
  };

  return (
    <div
      onClick={handleClick}
      className={cn(
        'group relative flex items-start gap-3 p-3.5 rounded-xl transition-all duration-200 cursor-pointer border',
        isUnread
          ? 'bg-primary/5 hover:bg-primary/10 border-primary/20 dark:bg-primary/10 dark:hover:bg-primary/15'
          : 'bg-card/50 hover:bg-secondary/60 border-transparent hover:border-border/40'
      )}
    >
      {/* Category Icon Badge */}
      <div className={cn(
        'flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border shadow-sm transition-transform duration-200 group-hover:scale-105',
        isUnread 
          ? 'bg-background border-primary/30 shadow-primary/10' 
          : 'bg-secondary/70 border-border/60'
      )}>
        {getCategoryIcon(notification.category, notification.eventType)}
      </div>

      {/* Content */}
      <div className="flex-1 min-w-0 pr-1">
        <div className="flex items-center justify-between gap-1 mb-1">
          <p className={cn(
            'text-xs tracking-tight truncate',
            isUnread ? 'font-semibold text-foreground' : 'font-medium text-foreground/80'
          )}>
            {notification.title}
          </p>
          <span className="text-[10px] text-muted-foreground whitespace-nowrap shrink-0">
            {formatRelativeTime(notification.createdAt)}
          </span>
        </div>

        <p className="text-xs text-muted-foreground/90 line-clamp-2 leading-relaxed">
          {notification.body}
        </p>
      </div>

      {/* Action / Unread Indicator */}
      <div className="flex items-center shrink-0 self-center">
        {isUnread && (
          <button
            onClick={handleMarkReadOnly}
            title="Mark as read"
            className="opacity-0 group-hover:opacity-100 p-1 hover:bg-primary/20 text-muted-foreground hover:text-foreground rounded-md transition-all duration-150 mr-1"
          >
            <Check className="h-3 w-3" />
          </button>
        )}
        {isUnread && (
          <span className="h-2 w-2 rounded-full bg-primary ring-2 ring-primary/20 animate-pulse" />
        )}
      </div>
    </div>
  );
}
