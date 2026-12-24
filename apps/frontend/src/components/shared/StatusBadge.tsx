import { type LucideIcon, CheckCircle, Clock, CreditCard, Factory, Truck, FolderKanban, HelpCircle, Eye, FileCheck, PackageCheck, RotateCcw, XCircle } from 'lucide-react';
import { cn } from '@/lib/utils';
import { ORDER_STATUS_LABELS, humanizeStatus } from './statusLabels';

interface StatusStyle {
  color: string;
  icon: LucideIcon;
}

interface StatusEntry extends StatusStyle {
  label: string;
}

// Order labels live in statusLabels.ts (shared with the order filters and
// the customer orders list); only the colours and icons are here.
const orderStyles: Record<string, StatusStyle> = {
  model_confirmed: { color: 'bg-muted text-muted-foreground', icon: CheckCircle },
  pending_payment: { color: 'bg-warning/10 text-warning', icon: Clock },
  paid: { color: 'bg-success/10 text-success', icon: CreditCard },
  placed: { color: 'bg-success/10 text-success', icon: CheckCircle },
  quote_approved: { color: 'bg-teal-500/10 text-teal-500', icon: CheckCircle },
  confirmed: { color: 'bg-blue-500/10 text-blue-500', icon: CheckCircle },
  in_production: { color: 'bg-cyan-500/10 text-cyan-500', icon: Factory },
  quality_check: { color: 'bg-purple-500/10 text-purple-500', icon: CheckCircle },
  ready: { color: 'bg-success/10 text-success', icon: FolderKanban },
  shipped: { color: 'bg-indigo-500/10 text-indigo-500', icon: Truck },
  delivered: { color: 'bg-success/10 text-success', icon: CheckCircle },
  cancelled: { color: 'bg-destructive/10 text-destructive', icon: XCircle },
  refunded: { color: 'bg-muted text-muted-foreground', icon: RotateCcw },
};

/**
 * One status-color registry, namespaced by domain, replacing the per-file
 * statusConfig maps duplicated across InternalOrdersList/OrderDetail/
 * ProjectsList — same exact labels/colors/icons each page already used,
 * just centralized so a status only needs to be defined once.
 */
const registries: Record<string, Record<string, StatusEntry>> = {
  order: Object.fromEntries(
    Object.entries(orderStyles).map(([status, style]) => [
      status,
      { ...style, label: ORDER_STATUS_LABELS[status] ?? humanizeStatus(status) },
    ])
  ),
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
    label: humanizeStatus(status),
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
