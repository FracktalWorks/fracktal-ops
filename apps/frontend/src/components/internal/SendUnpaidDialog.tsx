import { useEffect, useState } from 'react';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';

const MIN_REASON = 10; // the server's _MIN_OVERRIDE_REASON

/**
 * Send an unpaid bank transfer / Pay Later order to production anyway (#479).
 * Owner decision 2026-12-12: these wait for a recorded payment, unless staff
 * give a reason (e.g. a trusted account on credit terms). The reason is saved
 * on the order with who sent it, and goes in the handoff email.
 */
export function SendUnpaidDialog({
  open,
  orderNumber,
  paymentMethod,
  total,
  onSubmit,
  onClose,
}: {
  open: boolean;
  orderNumber: string;
  /** May be missing on old orders; the dialog renders (closed) on every order page. */
  paymentMethod?: string | null;
  total: string;
  onSubmit: (reason: string) => Promise<void>;
  onClose: () => void;
}) {
  const [reason, setReason] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (open) {
      setReason('');
      setError(null);
    }
  }, [open]);

  const submit = async () => {
    setSaving(true);
    setError(null);
    try {
      await onSubmit(reason.trim());
    } catch (e: any) {
      setError(e?.message || 'Could not send it to production.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>Send {orderNumber} to production unpaid?</DialogTitle>
          <DialogDescription>
            No payment is recorded for this order ({total}
            {paymentMethod ? `, ${paymentMethod.replace(/_/g, ' ')}` : ''}). The factory will make
            it at our cost before the money is in. If the customer has already paid, record the payment instead.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-3 text-sm">
          <label className="block">
            <span className="text-xs font-medium text-foreground">Why it goes before payment</span>
            <textarea
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              maxLength={500}
              rows={3}
              placeholder="e.g. Acme Ltd, net-30 terms agreed by Pavan"
              className="input-field mt-1 w-full"
              data-testid="send-unpaid-reason"
            />
            <span className="text-[11px] text-muted-foreground">
              Saved on the order with your name, and included in the production email.
            </span>
          </label>
          {error && <p className="text-xs text-destructive" role="alert">{error}</p>}
        </div>
        <DialogFooter>
          <button type="button" onClick={onClose} className="btn-secondary">Cancel</button>
          <button
            type="button"
            onClick={submit}
            disabled={saving || reason.trim().length < MIN_REASON}
            className="btn-primary"
            data-testid="send-unpaid-submit"
          >
            Send unpaid
          </button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
