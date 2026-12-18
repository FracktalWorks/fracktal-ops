import { useEffect, useState } from 'react';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { formatCurrencyInput, formatINR } from '@/lib/money';

const METHODS = [
  { value: 'bank_transfer', label: 'Bank transfer (NEFT/RTGS/IMPS)' },
  { value: 'upi', label: 'UPI transfer to our account' },
  { value: 'cash', label: 'Cash' },
  { value: 'cheque', label: 'Cheque' },
];

/**
 * Record a payment received outside the payment gateway. Replaces picking
 * "Paid" from the status menu, which marked orders paid with no amount,
 * reference or record of who (2026-10-23). The server checks the amount is
 * the order total and records who recorded it.
 */
export function RecordPaymentDialog({
  open,
  orderNumber,
  total,
  onSubmit,
  onClose,
}: {
  open: boolean;
  orderNumber: string;
  total: number;
  onSubmit: (payment: { method: string; reference: string; amount: number }) => Promise<void>;
  onClose: () => void;
}) {
  const [method, setMethod] = useState('bank_transfer');
  const [reference, setReference] = useState('');
  const [amount, setAmount] = useState(() => formatCurrencyInput(total));
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (open) {
      setAmount(formatCurrencyInput(total));
      setError(null);
    }
  }, [open, total]);

  const submit = async () => {
    setSaving(true);
    setError(null);
    try {
      await onSubmit({ method, reference: reference.trim(), amount: parseFloat(amount) });
    } catch (e: any) {
      setError(e?.message || 'Could not record the payment.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>Record payment for {orderNumber}</DialogTitle>
          <DialogDescription>
            For money received outside the online payment. The payment is recorded on the order, which can then go to production.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-3 text-sm">
          <label className="block">
            <span className="text-xs font-medium text-foreground">How it was paid</span>
            <select value={method} onChange={(e) => setMethod(e.target.value)} className="input-field mt-1 w-full">
              {METHODS.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
            </select>
          </label>
          <label className="block">
            <span className="text-xs font-medium text-foreground">Reference (UTR, transaction id, receipt or cheque number)</span>
            <input value={reference} onChange={(e) => setReference(e.target.value)} maxLength={100}
              className="input-field mt-1 w-full font-mono" data-testid="payment-reference" />
          </label>
          <label className="block">
            <span className="text-xs font-medium text-foreground">Amount received (₹)</span>
            <input type="number" step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)}
              className="input-field mt-1 w-full font-mono" data-testid="payment-amount" />
            <span className="text-[11px] text-muted-foreground">Must be the order total, {formatINR(total, false)}.</span>
          </label>
          {error && <p className="text-xs text-destructive" role="alert">{error}</p>}
        </div>
        <DialogFooter>
          <button type="button" onClick={onClose} className="btn-secondary">Cancel</button>
          <button type="button" onClick={submit} disabled={saving || reference.trim().length < 3 || !(parseFloat(amount) > 0)}
            className="btn-primary">
            Record payment
          </button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
