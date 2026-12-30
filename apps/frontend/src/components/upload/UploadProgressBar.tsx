import { X } from 'lucide-react';
import { Progress } from '@/components/ui/progress';
import { formatMegabytes } from '@/lib/uploadLimits';

interface UploadProgressBarProps {
  /** 0-100 */
  percent: number;
  loaded?: number;
  total?: number;
  label?: string;
  onCancel?: () => void;
}

/** Upload progress with a percentage and a Cancel button (direct uploads). */
export function UploadProgressBar({ percent, loaded, total, label = 'Uploading', onCancel }: UploadProgressBarProps) {
  const pct = Math.max(0, Math.min(100, Math.round(percent)));
  return (
    <div className="rounded-md border border-border bg-card p-3 space-y-2" data-testid="upload-progress">
      <div className="flex items-center justify-between gap-3 text-xs">
        <span className="font-medium text-foreground">
          {label} <span className="font-mono">{pct}%</span>
          {total ? (
            <span className="ml-2 font-mono text-muted-foreground">
              {formatMegabytes(loaded ?? 0)} / {formatMegabytes(total)}
            </span>
          ) : null}
        </span>
        {onCancel && (
          <button
            type="button"
            onClick={onCancel}
            className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-1 text-xs text-foreground hover:bg-secondary"
          >
            <X className="h-3 w-3" /> Cancel
          </button>
        )}
      </div>
      <Progress
        value={pct}
        aria-label={`${label} ${pct}%`}
        aria-valuenow={pct}
        className="h-2 rounded-md"
      />
    </div>
  );
}
