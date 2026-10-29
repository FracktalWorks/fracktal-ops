import { useState } from 'react';
import { Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import type { AddressInput, SavedAddress } from '@/lib/api';

const PINCODE_PATTERN = /^[1-9][0-9]{5}$/;

/** A delivery place. Who to contact comes from the account (name, phone). */
export interface AddressFields {
  label: string;
  line1: string;
  line2: string;
  city: string;
  state: string;
  pincode: string;
  isDefault: boolean;
}

export const emptyAddress = (): AddressFields => ({
  label: '', line1: '', line2: '', city: '', state: '', pincode: '', isDefault: false,
});

export const addressToFields = (a: SavedAddress): AddressFields => ({
  label: a.label ?? '', line1: a.line1, line2: a.line2 ?? '', city: a.city, state: a.state,
  pincode: a.pincode, isDefault: a.isDefault,
});

export const fieldsToInput = (f: AddressFields): AddressInput => ({
  label: f.label.trim() || null, line1: f.line1.trim(), line2: f.line2.trim() || null,
  city: f.city.trim(), state: f.state.trim(), pincode: f.pincode.trim(), isDefault: f.isDefault,
});

/** One line for a card or a summary: "12 MG Road, 2nd floor, Bengaluru, Karnataka 560001". */
export const formatAddress = (a: Pick<SavedAddress, 'line1' | 'line2' | 'city' | 'state' | 'pincode'>): string =>
  [a.line1, a.line2, `${a.city}, ${a.state} ${a.pincode}`].filter(Boolean).join(', ');

type Errors = Partial<Record<keyof AddressFields, string>>;

export function validateAddress(f: AddressFields): Errors {
  const e: Errors = {};
  if (!f.line1.trim()) e.line1 = 'Enter the street address.';
  if (!f.city.trim()) e.city = 'Enter the city.';
  if (!f.state.trim()) e.state = 'Enter the state.';
  if (!PINCODE_PATTERN.test(f.pincode.trim())) e.pincode = 'Enter a 6-digit PIN code.';
  return e;
}

interface AddressFormProps {
  initial: AddressFields;
  submitLabel: string;
  onSubmit: (input: AddressInput) => Promise<void>;
  onCancel?: () => void;
  /** Hide "Use this address by default" (e.g. it already is the default). */
  hideDefaultToggle?: boolean;
}

export function AddressForm({ initial, submitLabel, onSubmit, onCancel, hideDefaultToggle }: AddressFormProps) {
  const [fields, setFields] = useState<AddressFields>(initial);
  const [errors, setErrors] = useState<Errors>({});
  const [saving, setSaving] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const found = validateAddress(fields);
    setErrors(found);
    if (Object.keys(found).length) return;
    setSaving(true);
    try {
      await onSubmit(fieldsToInput(fields));
    } finally {
      setSaving(false);
    }
  };

  const field = (key: Exclude<keyof AddressFields, 'isDefault'>, label: string,
                 opts: { placeholder?: string; optional?: boolean; wide?: boolean; autoComplete?: string } = {}) => (
    <div className={opts.wide ? 'space-y-1.5 sm:col-span-2' : 'space-y-1.5'}>
      <Label htmlFor={`address-${key}`}>
        {label}
        {opts.optional && <span className="ml-1 font-normal text-muted-foreground">(optional)</span>}
      </Label>
      <Input
        id={`address-${key}`}
        value={fields[key]}
        onChange={(e) => setFields((prev) => ({ ...prev, [key]: e.target.value }))}
        placeholder={opts.placeholder}
        autoComplete={opts.autoComplete}
        aria-invalid={!!errors[key]}
        className="rounded-md"
      />
      {errors[key] && <p className="text-xs text-destructive">{errors[key]}</p>}
    </div>
  );

  return (
    <form onSubmit={submit} className="space-y-4" noValidate>
      <div className="grid gap-4 sm:grid-cols-2">
        {field('label', 'Name this address', { optional: true, wide: true, placeholder: 'Office, Factory…' })}
        {field('line1', 'Street address', { wide: true, placeholder: 'Building, street', autoComplete: 'address-line1' })}
        {field('line2', 'Area, landmark', { optional: true, wide: true, autoComplete: 'address-line2' })}
        {field('city', 'City', { autoComplete: 'address-level2' })}
        {field('state', 'State', { autoComplete: 'address-level1' })}
        {field('pincode', 'PIN code', { placeholder: '560001', autoComplete: 'postal-code' })}
      </div>
      {!hideDefaultToggle && (
        <label className="flex cursor-pointer items-center gap-2 text-sm">
          <Checkbox
            checked={fields.isDefault}
            onCheckedChange={(checked) => setFields((prev) => ({ ...prev, isDefault: checked === true }))}
          />
          Use this address by default
        </label>
      )}
      <div className="flex gap-2">
        <Button type="submit" disabled={saving} className="rounded-md">
          {saving && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
          {submitLabel}
        </Button>
        {onCancel && (
          <Button type="button" variant="outline" onClick={onCancel} disabled={saving} className="rounded-md">
            Cancel
          </Button>
        )}
      </div>
    </form>
  );
}
