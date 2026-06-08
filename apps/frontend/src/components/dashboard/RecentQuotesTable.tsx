import { Quote } from '@/types';
import { cn } from '@/lib/utils';
import { FileText, Clock, CheckCircle, AlertCircle, Loader2, ExternalLink } from 'lucide-react';
import { Link } from 'react-router-dom';

interface RecentQuotesTableProps {
  quotes: Quote[];
}

const statusConfig = {
  uploading: { icon: Loader2, label: 'Uploading', className: 'text-muted-foreground', bgClass: 'bg-muted' },
  slicing: { icon: Loader2, label: 'Slicing', className: 'text-warning animate-spin', bgClass: 'bg-warning/10' },
  pricing: { icon: Clock, label: 'Pricing', className: 'text-primary', bgClass: 'bg-primary/10' },
  ready: { icon: CheckCircle, label: 'Ready', className: 'text-success', bgClass: 'bg-success/10' },
  error: { icon: AlertCircle, label: 'Error', className: 'text-destructive', bgClass: 'bg-destructive/10' },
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
    <div className="card-industrial overflow-hidden">
      <div className="divide-y divide-border">
        {quotes.map((quote, index) => {
          const status = statusConfig[quote.status];
          const StatusIcon = status.icon;
          
          return (
            <div
              key={quote.id}
              className="flex items-center gap-4 p-4 transition-all duration-200 hover:bg-muted/30 group animate-fade-in"
              style={{ animationDelay: `${index * 50}ms` }}
            >
              <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-secondary group-hover:bg-primary/10 transition-colors">
                <FileText className="h-5 w-5 text-muted-foreground group-hover:text-primary transition-colors" />
              </div>
              
              <div className="flex-1 min-w-0">
                <p className="font-medium text-foreground truncate font-mono text-sm">
                  {quote.fileName}
                </p>
                <p className="text-xs text-muted-foreground mt-0.5">
                  {formatFileSize(quote.fileSize)} • Qty: {quote.quantity}
                </p>
              </div>
              
              <div className="text-right">
                {quote.pricing ? (
                  <p className="font-mono font-semibold text-foreground">
                    ₹{quote.pricing.totalPrice.toLocaleString()}
                  </p>
                ) : (
                  <p className="text-sm text-muted-foreground">—</p>
                )}
                <div className={cn('inline-flex items-center gap-1.5 mt-1 px-2 py-0.5 rounded-full text-xs', status.bgClass)}>
                  <StatusIcon className={cn('h-3 w-3', status.className)} />
                  <span className={status.className.replace('animate-spin', '')}>{status.label}</span>
                </div>
              </div>
              
              <div className="text-xs text-muted-foreground w-16 text-right">
                {formatTimeAgo(quote.createdAt)}
              </div>
              
              <Link to={`/quotes/${quote.id}`} className="opacity-0 group-hover:opacity-100 transition-opacity">
                <ExternalLink className="h-4 w-4 text-muted-foreground hover:text-primary" />
              </Link>
            </div>
          );
        })}
      </div>
    </div>
  );
}
