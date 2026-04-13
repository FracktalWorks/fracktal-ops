import { Quote } from '@/types';
import { cn } from '@/lib/utils';
import { FileText, Clock, CheckCircle, AlertCircle, Loader2 } from 'lucide-react';

interface RecentQuotesTableProps {
  quotes: Quote[];
}

const statusConfig = {
  uploading: { icon: Loader2, label: 'Uploading', className: 'text-muted-foreground animate-spin' },
  slicing: { icon: Loader2, label: 'Slicing', className: 'text-warning animate-spin' },
  pricing: { icon: Clock, label: 'Pricing', className: 'text-primary' },
  ready: { icon: CheckCircle, label: 'Ready', className: 'text-success' },
  error: { icon: AlertCircle, label: 'Error', className: 'text-destructive' },
};

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return bytes + ' B';
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
  return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
}

function formatTimeAgo(dateString: string): string {
  const date = new Date(dateString);
  const now = new Date();
  const diffMs = now.getTime() - date.getTime();
  const diffMins = Math.floor(diffMs / (1000 * 60));
  
  if (diffMins < 60) return `${diffMins}m ago`;
  const diffHours = Math.floor(diffMins / 60);
  if (diffHours < 24) return `${diffHours}h ago`;
  const diffDays = Math.floor(diffHours / 24);
  return `${diffDays}d ago`;
}

export function RecentQuotesTable({ quotes }: RecentQuotesTableProps) {
  return (
    <div className="card-industrial overflow-hidden animate-fade-in">
      <div className="border-b border-border p-4">
        <h3 className="font-semibold text-foreground">Recent Quotes</h3>
      </div>
      <div className="divide-y divide-border">
        {quotes.map((quote) => {
          const status = statusConfig[quote.status];
          const StatusIcon = status.icon;
          
          return (
            <div
              key={quote.id}
              className="flex items-center gap-4 p-4 transition-colors hover:bg-muted/50"
            >
              <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-secondary">
                <FileText className="h-5 w-5 text-muted-foreground" />
              </div>
              
              <div className="flex-1 min-w-0">
                <p className="font-medium text-foreground truncate font-mono text-sm">
                  {quote.fileName}
                </p>
                <p className="text-xs text-muted-foreground">
                  {formatFileSize(quote.fileSize)} • Qty: {quote.quantity}
                </p>
              </div>
              
              <div className="text-right">
                {quote.pricing ? (
                  <p className="font-mono font-semibold text-foreground">
                    ${quote.pricing.totalPrice.toFixed(2)}
                  </p>
                ) : (
                  <p className="text-sm text-muted-foreground">—</p>
                )}
                <div className="flex items-center justify-end gap-1 mt-1">
                  <StatusIcon className={cn('h-3 w-3', status.className)} />
                  <span className="text-xs text-muted-foreground">{status.label}</span>
                </div>
              </div>
              
              <div className="text-xs text-muted-foreground w-16 text-right">
                {formatTimeAgo(quote.createdAt)}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
