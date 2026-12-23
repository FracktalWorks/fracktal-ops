import { useState } from 'react';
import { cn } from '@/lib/utils';
import { extractErrorMessage } from '@/lib/api';
import { SectionCard } from '@/components/internal/engine/EnginePrimitives';
import type { BacktestResult } from '@/components/internal/engine/types';

interface BacktestSectionProps {
  onRunBacktest: (orderItemId: string) => Promise<BacktestResult>;
}

export function BacktestSection({ onRunBacktest }: BacktestSectionProps) {
  const [backtestId, setBacktestId] = useState('');
  const [backtestResult, setBacktestResult] = useState<BacktestResult | null>(null);
  const [backtestLoading, setBacktestLoading] = useState(false);
  const [backtestError, setBacktestError] = useState<string | null>(null);

  const runBacktest = async () => {
    if (!backtestId.trim()) return;
    setBacktestLoading(true);
    setBacktestError(null);
    setBacktestResult(null);
    try {
      const result = await onRunBacktest(backtestId.trim());
      setBacktestResult(result);
    } catch (err: any) {
      setBacktestError(extractErrorMessage(err, 'Failed to run backtest'));
    } finally {
      setBacktestLoading(false);
    }
  };

  return (
    <div className="mt-8">
      <SectionCard
        title="Back-Test Validation"
        note="Enter an order part's id to recalculate its price using the *current live settings* shown above. Useful for tuning parameters before making them official."
      >
        <div className="p-6 space-y-4">
          <div className="flex gap-2 max-w-md">
            <input
              type="text"
              placeholder="Order part id"
              className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
              value={backtestId}
              onChange={(e) => setBacktestId(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && runBacktest()}
            />
            <button
              className="inline-flex items-center justify-center rounded-md text-sm font-medium bg-primary text-primary-foreground hover:bg-primary/90 h-10 px-4 py-2 disabled:opacity-50"
              onClick={runBacktest}
              disabled={backtestLoading || !backtestId.trim()}
            >
              {backtestLoading ? 'Running...' : 'Run Backtest'}
            </button>
          </div>

          {backtestError && (
            <div className="p-3 bg-destructive/10 text-destructive text-sm rounded-md border border-destructive/20">
              {backtestError}
            </div>
          )}

          {backtestResult && (
            <div className="p-4 bg-muted/30 rounded-md border border-border grid grid-cols-3 gap-6">
              <div>
                <h4 className="text-xs font-semibold text-muted-foreground uppercase tracking-wider mb-2">
                  Original Price
                </h4>
                <div className="text-2xl font-mono text-foreground">₹{backtestResult.oldPrice.toFixed(2)}</div>
              </div>
              <div>
                <h4 className="text-xs font-semibold text-muted-foreground uppercase tracking-wider mb-2">
                  New Calculated Price
                </h4>
                <div className="text-2xl font-mono text-primary">₹{backtestResult.newPrice.toFixed(2)}</div>
              </div>
              <div>
                <h4 className="text-xs font-semibold text-muted-foreground uppercase tracking-wider mb-2">
                  Variance
                </h4>
                <div
                  className={cn(
                    'text-2xl font-mono font-medium',
                    backtestResult.newPrice > backtestResult.oldPrice
                      ? 'text-green-500'
                      : backtestResult.newPrice < backtestResult.oldPrice
                        ? 'text-red-500'
                        : 'text-muted-foreground',
                  )}
                >
                  {backtestResult.newPrice > backtestResult.oldPrice ? '+' : ''}
                  {(((backtestResult.newPrice - backtestResult.oldPrice) / (backtestResult.oldPrice || 1)) * 100).toFixed(1)}
                  %
                  <span className="text-sm opacity-70 ml-2">
                    (₹{Math.abs(backtestResult.newPrice - backtestResult.oldPrice).toFixed(2)})
                  </span>
                </div>
              </div>
            </div>
          )}
        </div>
      </SectionCard>
    </div>
  );
}
