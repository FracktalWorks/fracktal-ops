import { useEffect, useState } from 'react';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';

/**
 * Mark a payment reconciliation flag resolved (#550), after the money was
 * refunded or reconciled in the payment gateway's dashboard. This moves no
 * money: the server records who, when and the note, and the order stops
 * showing the flag as needing action.
 */
export function ResolveReconciliationDialog({
  open,
  summary,
  onSubmit,
  onClose,
}: {
  open: boolean;
  /** What the flag is about, e.g. "late capture after recall (razorpay) — Captured ₹1,810". */
  summary: string;
  onSubmit: (note: string) => Promise<void>;
  onClose: () => void;
}) {
  const [note, setNote] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (open) {
      setNote('');
      setError(null);
    }
  }, [open]);

  const submit = async () => {
    setSaving(true);
    setError(null);
    try {
      await onSubmit(note.trim());
    } catch (e: any) {
      setError(e?.message || 'Could not mark it resolved.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>Mark payment issue resolved</DialogTitle>
          <DialogDescription>
            Do the refund or reconciliation in the payment gateway's dashboard first. This records what you did; it
            doesn't move any money.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-3 text-sm">
          <p className="rounded-md bg-muted px-3 py-2 text-xs text-muted-foreground">{summary}</p>
          <label className="block">
            <span className="text-xs font-medium text-foreground">What was done</span>
            <textarea
              value={note}
              onChange={(e) => setNote(e.target.value)}
              maxLength={500}
              rows={3}
              placeholder="e.g. Refunded ₹1,810 in Razorpay, refund id rfnd_…"
              className="input-field mt-1 w-full"
              data-testid="resolve-reconciliation-note"
            />
            <span className="text-[11px] text-muted-foreground">Saved on the order with your name and the time.</span>
          </label>
          {error && <p className="text-xs text-destructive" role="alert">{error}</p>}
        </div>
        <DialogFooter>
          <button type="button" onClick={onClose} className="btn-secondary">Cancel</button>
          <button
            type="button"
            onClick={submit}
            disabled={saving || note.trim().length < 3}
            className="btn-primary"
            data-testid="resolve-reconciliation-submit"
          >
            Mark resolved
          </button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
