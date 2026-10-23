import { useState } from 'react';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';

/** A part a quote leaves out of the customer's order, and why (#433 follow-up). */
export interface ExcludedPart {
  fileName: string;
  folderPath: string;
  reason: string;
}

const PRESETS = [
  "The mesh has gaps or errors we can't print. Please send a repaired file and we'll quote it.",
  "It's too large for our machines. Please split it or contact us.",
  "It can't be printed in the chosen material. Please contact us for alternatives.",
];

/**
 * Leaving a part out of a quote for a customer's order needs a reason: the
 * customer sees it on the quote, and accepting the quote takes the part off
 * the order so it never reaches the factory. It used to vanish silently and
 * stay on the order at Rs 0.
 */
export function LeaveOutPartDialog({
  fileName,
  onConfirm,
  onClose,
}: {
  fileName: string | null;
  onConfirm: (reason: string) => void;
  onClose: () => void;
}) {
  const [reason, setReason] = useState('');
  const close = () => {
    setReason('');
    onClose();
  };
  return (
    <Dialog open={fileName !== null} onOpenChange={(open) => !open && close()}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>Leave {fileName} out of this quote?</DialogTitle>
          <DialogDescription>
            The customer sees this reason on the quote. When they accept, the part is removed from their order.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-2">
          {PRESETS.map((p) => (
            <button key={p} type="button" onClick={() => setReason(p)}
              className="block w-full rounded-lg border border-border px-3 py-2 text-left text-xs text-muted-foreground hover:border-primary/50 hover:text-foreground">
              {p}
            </button>
          ))}
          <label className="block text-xs font-medium text-foreground">
            Reason for the customer
            <textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={3} maxLength={500}
              className="input-field mt-1 w-full text-sm" data-testid="leave-out-reason" />
          </label>
        </div>
        <DialogFooter>
          <button type="button" onClick={close} className="btn-secondary">Keep it</button>
          <button type="button" disabled={!reason.trim()} className="btn-primary"
            onClick={() => { onConfirm(reason.trim()); setReason(''); }}>
            Leave it out
          </button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
