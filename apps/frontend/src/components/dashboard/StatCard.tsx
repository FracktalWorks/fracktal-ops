import { ReactNode } from 'react';
import { cn } from '@/lib/utils';
import { TrendingUp, TrendingDown } from 'lucide-react';

interface StatCardProps {
  label: string;
  value: string | number;
  icon: ReactNode;
  trend?: {
    value: number;
    isPositive: boolean;
  };
  className?: string;
  delay?: number;
}

export function StatCard({ label, value, icon, trend, className, delay = 0 }: StatCardProps) {
  return (
    <div 
      className={cn(
        'card-industrial p-5 animate-fade-in group hover:border-primary/30 hover:shadow-glow/50 transition-all duration-300',
        className
      )}
      style={{ animationDelay: `${delay}ms` }}
    >
      <div className="flex items-start justify-between">
        <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-primary/10 text-primary group-hover:bg-primary group-hover:text-primary-foreground transition-all duration-300">
          {icon}
        </div>
        {trend && (
          <div
            className={cn(
              'flex items-center gap-1 text-xs font-medium px-2 py-1 rounded-full',
              trend.isPositive 
                ? 'text-success bg-success/10' 
                : 'text-destructive bg-destructive/10'
            )}
          >
            {trend.isPositive ? (
              <TrendingUp className="h-3 w-3" />
            ) : (
              <TrendingDown className="h-3 w-3" />
            )}
            {trend.value}%
          </div>
        )}
      </div>
      <div className="mt-4">
        <p className="stat-value text-foreground group-hover:text-gradient transition-all duration-300">{value}</p>
        <p className="stat-label mt-1">{label}</p>
      </div>
    </div>
  );
}
