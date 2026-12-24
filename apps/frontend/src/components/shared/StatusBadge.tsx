import { type LucideIcon, CheckCircle, Clock, CreditCard, Factory, Truck, FolderKanban, HelpCircle, Eye, FileCheck, PackageCheck, RotateCcw, XCircle } from 'lucide-react';
import { cn } from '@/lib/utils';

interface StatusEntry {
  label: string;
  color: string;
  icon: LucideIcon;
}

/**
 * One status-color registry, namespaced by domain, replacing the per-file
 * statusConfig maps duplicated across InternalOrdersList/OrderDetail/
 * ProjectsList — same exact labels/colors/icons each page already used,
 * just centralized so a status only needs to be defined once.
 */
const registries: Record<string, Record<string, StatusEntry>> = {
  order: {
    model_confirmed: { label: 'Awaiting checkout', color: 'bg-muted text-muted-foreground', icon: CheckCircle },
    pending_payment: { label: 'Awaiting payment', color: 'bg-warning/10 text-warning', icon: Clock },
    paid: { label: 'Paid', color: 'bg-success/10 text-success', icon: CreditCard },
    placed: { label: 'Placed', color: 'bg-success/10 text-success', icon: CheckCircle },
    quote_approved: { label: 'Quote accepted', color: 'bg-teal-500/10 text-teal-500', icon: CheckCircle },
    confirmed: { label: 'Confirmed', color: 'bg-blue-500/10 text-blue-500', icon: CheckCircle },
    in_production: { label: 'In production', color: 'bg-cyan-500/10 text-cyan-500', icon: Factory },
    quality_check: { label: 'Quality check', color: 'bg-purple-500/10 text-purple-500', icon: CheckCircle },
    ready: { label: 'Ready', color: 'bg-success/10 text-success', icon: FolderKanban },
    shipped: { label: 'Shipped', color: 'bg-indigo-500/10 text-indigo-500', icon: Truck },
    delivered: { label: 'Delivered', color: 'bg-success/10 text-success', icon: CheckCircle },
    cancelled: { label: 'Cancelled', color: 'bg-destructive/10 text-destructive', icon: XCircle },
    refunded: { label: 'Refunded', color: 'bg-muted text-muted-foreground', icon: RotateCcw },
  },
  project: {
    configuring: { label: 'Configuring', color: 'bg-muted text-muted-foreground', icon: FolderKanban },
    needs_help: { label: 'Waiting for an engineer', color: 'bg-warning/10 text-warning', icon: HelpCircle },
    in_review: { label: 'In review', color: 'bg-blue-500/10 text-blue-500', icon: Eye },
    quoted: { label: 'Quoted', color: 'bg-purple-500/10 text-purple-500', icon: FileCheck },
    ordered: { label: 'Ordered', color: 'bg-success/10 text-success', icon: PackageCheck },
  },
};

interface StatusBadgeProps {
  domain: keyof typeof registries;
  status: string;
  className?: string;
}

export function StatusBadge({ domain, status, className }: StatusBadgeProps) {
  const registry = registries[domain];
  // An unlisted status shows as itself. Falling back to the first entry
  // labelled every paid, cancelled and refunded order "Awaiting checkout".
  const entry = registry[status] ?? {
    label: status.replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase()),
    color: 'bg-muted text-muted-foreground',
    icon: HelpCircle,
  };
  const Icon = entry.icon;

  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 px-2 py-1 rounded-full text-xs font-medium',
        entry.color,
        className
      )}
    >
      <Icon className="h-3 w-3" />
      {entry.label}
    </span>
  );
}
