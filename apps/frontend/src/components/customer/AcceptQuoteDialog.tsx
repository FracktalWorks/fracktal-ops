import { useEffect, useState } from 'react';
import { Loader2, Truck, Store } from 'lucide-react';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { Label } from '@/components/ui/label';
import { Input } from '@/components/ui/input';
import { formatINR, toPaise } from '@/lib/money';
import { useOnlinePayments } from '@/lib/checkoutMode';

export interface AcceptAddress {
  line1: string;
  line2?: string;
  city: string;
  state: string;
  postalCode: string;
  country: string;
}

export interface AcceptDelivery {
  method: 'pickup' | 'courier';
  address?: AcceptAddress;
  /** The shipping figure shown here; the server answers 409 if it changed. */
  expectedDeliveryCostPaise: number;
}

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Courier cost on the parts' combined weight, from the quote page. */
  shipping: number;
  pickupTotal: number;
  deliveredTotal: number;
  /** The customer's saved address, to fill the form. */
  savedAddress?: Partial<AcceptAddress>;
  submitting: boolean;
  onConfirm: (delivery: AcceptDelivery) => void;
}

// Indian PIN code: 6 digits, not starting with 0 (same rule as checkout).
const PINCODE_PATTERN = /^[1-9][0-9]{5}$/;

const EMPTY: AcceptAddress = { line1: '', line2: '', city: '', state: '', postalCode: '', country: 'India' };

/**
 * Accepting a quote that has no order yet (#566): the customer chooses
 * Courier or Pickup here, and the order charges the total shown for that
 * choice. Courier asks where to ship.
 */
export function AcceptQuoteDialog({
  open, onOpenChange, shipping, pickupTotal, deliveredTotal, savedAddress, submitting, onConfirm,
}: Props) {
  const onlinePayments = useOnlinePayments();
  const [method, setMethod] = useState<'courier' | 'pickup' | ''>('');
  const [address, setAddress] = useState<AcceptAddress>(EMPTY);
  const [touched, setTouched] = useState(false);

  // Reset each time it opens. Only on open: the page passes a new
  // savedAddress object on every render, which must not wipe what was typed.
  useEffect(() => {
    if (open) {
      setMethod('');
      setTouched(false);
      setAddress({ ...EMPTY, ...Object.fromEntries(Object.entries(savedAddress || {}).filter(([, v]) => v)) });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const set = (field: keyof AcceptAddress) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setAddress((a) => ({ ...a, [field]: e.target.value }));

  const errors: Partial<Record<keyof AcceptAddress, string>> = {};
  if (method === 'courier') {
    if (!address.line1.trim()) errors.line1 = 'Address is required';
    if (!address.city.trim()) errors.city = 'City is required';
    if (!address.state.trim()) errors.state = 'State is required';
    if (!PINCODE_PATTERN.test(address.postalCode.trim())) errors.postalCode = 'Enter a valid 6-digit PIN code';
  }
  const valid = method === 'pickup' || (method === 'courier' && Object.keys(errors).length === 0);
  const total = method === 'courier' ? deliveredTotal : method === 'pickup' ? pickupTotal : null;

  const confirm = () => {
    setTouched(true);
    if (!valid || !method) return;
    onConfirm(
      method === 'courier'
        ? {
            method,
            address: { ...address, line1: address.line1.trim(), city: address.city.trim(), state: address.state.trim(), postalCode: address.postalCode.trim(), line2: address.line2?.trim() || undefined },
            expectedDeliveryCostPaise: toPaise(shipping) ?? 0,
          }
        : { method, expectedDeliveryCostPaise: 0 },
    );
  };

  const field = (name: keyof AcceptAddress, label: string, opts: { required?: boolean; autoComplete?: string } = {}) => (
    <div className="space-y-1">
      <Label htmlFor={`accept-${name}`} className="text-xs">
        {label}
        {opts.required && <span className="text-destructive"> *</span>}
      </Label>
      <Input
        id={`accept-${name}`}
        value={address[name] || ''}
        onChange={set(name)}
        autoComplete={opts.autoComplete}
        aria-invalid={touched && !!errors[name]}
        aria-describedby={touched && errors[name] ? `accept-${name}-error` : undefined}
      />
      {touched && errors[name] && (
        <p id={`accept-${name}-error`} className="text-[11px] text-destructive">{errors[name]}</p>
      )}
    </div>
  );

  return (
    <Dialog open={open} onOpenChange={(o) => !submitting && onOpenChange(o)}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>How should we get your parts to you?</DialogTitle>
          <DialogDescription>
            {onlinePayments
              ? 'Accepting creates your order for the total below. You pay on the next step.'
              : 'Accepting creates your order for the total below. Our team will then send you payment details.'}
          </DialogDescription>
        </DialogHeader>

        <RadioGroup
          value={method}
          onValueChange={(v) => setMethod(v as 'courier' | 'pickup')}
          aria-label="Delivery"
          className="gap-2"
        >
          <Label
            htmlFor="accept-courier"
            className="flex items-center gap-3 rounded-lg border border-border p-3 cursor-pointer has-[[data-state=checked]]:border-primary has-[[data-state=checked]]:bg-primary/5"
          >
            <RadioGroupItem id="accept-courier" value="courier" />
            <Truck className="h-4 w-4 text-muted-foreground shrink-0" />
            <span className="flex-1">
              <span className="block text-sm font-medium">Courier</span>
              <span className="block text-xs text-muted-foreground">Delivery {formatINR(shipping, false)} for all parts in one box</span>
            </span>
            <span className="font-mono text-sm font-semibold">{formatINR(deliveredTotal, false)}</span>
          </Label>
          <Label
            htmlFor="accept-pickup"
            className="flex items-center gap-3 rounded-lg border border-border p-3 cursor-pointer has-[[data-state=checked]]:border-primary has-[[data-state=checked]]:bg-primary/5"
          >
            <RadioGroupItem id="accept-pickup" value="pickup" />
            <Store className="h-4 w-4 text-muted-foreground shrink-0" />
            <span className="flex-1">
              <span className="block text-sm font-medium">Pickup</span>
              <span className="block text-xs text-muted-foreground">Collect from our workshop, no shipping charge</span>
            </span>
            <span className="font-mono text-sm font-semibold">{formatINR(pickupTotal, false)}</span>
          </Label>
        </RadioGroup>

        {method === 'courier' && (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3" data-testid="accept-address">
            <div className="sm:col-span-2">{field('line1', 'Address', { required: true, autoComplete: 'address-line1' })}</div>
            <div className="sm:col-span-2">{field('line2', 'Address line 2', { autoComplete: 'address-line2' })}</div>
            {field('city', 'City', { required: true, autoComplete: 'address-level2' })}
            {field('state', 'State', { required: true, autoComplete: 'address-level1' })}
            {field('postalCode', 'PIN code', { required: true, autoComplete: 'postal-code' })}
          </div>
        )}

        {touched && !method && <p className="text-xs text-destructive">Choose Courier or Pickup.</p>}

        <DialogFooter className="items-center gap-2">
          <button type="button" className="btn-secondary px-4 py-2 text-sm" disabled={submitting} onClick={() => onOpenChange(false)}>
            Cancel
          </button>
          <button
            type="button"
            className="btn-primary px-4 py-2 text-sm inline-flex items-center gap-2"
            disabled={submitting}
            onClick={confirm}
            data-testid="accept-confirm"
          >
            {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
            {total === null ? 'Accept quote' : `Accept for ${formatINR(total, false)}`}
          </button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
