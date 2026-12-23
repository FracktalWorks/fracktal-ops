import { useEffect, useState } from 'react';
import { Mail, Save, Loader2 } from 'lucide-react';
import { fetchAppSettingsApi, updateAppSettingApi, extractErrorMessage, type AppSetting } from '@/lib/api';
import { toast } from '@/hooks/use-toast';

// Admin-editable sender identities for transactional email, added
// 2026-09-09 per Pavan: "add, modify, change mails easily without
// hardcoding those mail IDs". Backed by app_settings.py's generic
// AppSetting table (app/services/email_identity.py reads these same
// keys) — editing here takes effect on the very next email sent, no
// redeploy. "Send to Production" is deliberately NOT configurable here:
// it always sends as whichever internal staff member is actually logged
// in and clicks the button, not a fixed address.
const FIELDS: { key: string; label: string; placeholder: string; help: string }[] = [
  {
    key: 'order_alert_email',
    label: 'New-order alerts (team inbox)',
    placeholder: 'sales@fracktal.in',
    help: 'Emailed when a customer places an order, submits parts for review or accepts a quote, with their contact details and a link to the order. Several addresses: separate with commas. Blank = no alert.',
  },
  {
    key: 'production_handoff_email',
    label: 'Production handoff address',
    placeholder: 'factory@fracktal.in',
    help: 'Send to Production emails the job (specs, file links, PDF) here.',
  },
  {
    key: 'email_support_address',
    label: 'Support address (two-way)',
    placeholder: 'support@fracktal.in',
    help: 'Order-confirmation and quote-sent emails go out From this address with a matching Reply-To. Leave blank to keep using the SMTP_FROM default.',
  },
  {
    key: 'email_support_name',
    label: 'Support display name',
    placeholder: 'Fracktal Quotes Support',
    help: 'Shown as the sender name alongside the support address above.',
  },
  {
    key: 'email_no_reply_address',
    label: 'No-reply address (one-way)',
    placeholder: 'no-reply@fracktal.in',
    help: 'Reserved for system-only mail the customer should never reply to (e.g. a future account-verification email). Not wired to any sender yet.',
  },
  {
    key: 'email_no_reply_name',
    label: 'No-reply display name',
    placeholder: 'Fracktal Quotes',
    help: 'Shown as the sender name alongside the no-reply address above.',
  },
];

export function EmailIdentitySettings() {
  const [values, setValues] = useState<Record<string, string>>({});
  const [descriptions, setDescriptions] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [savingKey, setSavingKey] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    fetchAppSettingsApi()
      .then(({ settings }: { settings: AppSetting[] }) => {
        if (cancelled) return;
        const v: Record<string, string> = {};
        const d: Record<string, string> = {};
        for (const s of settings) {
          v[s.key] = s.value;
          d[s.key] = s.description || '';
        }
        setValues(v);
        setDescriptions(d);
      })
      .catch((err) => {
        if (cancelled) return;
        toast({ title: 'Failed to load email settings', description: extractErrorMessage(err), variant: 'destructive' });
      })
      .finally(() => !cancelled && setLoading(false));
    return () => { cancelled = true; };
  }, []);

  const handleSave = async (key: string) => {
    setSavingKey(key);
    try {
      const { setting } = await updateAppSettingApi(key, values[key] ?? '');
      setValues((prev) => ({ ...prev, [key]: setting.value }));
      toast({ title: 'Saved', description: `${key} updated.` });
    } catch (err: any) {
      toast({ title: 'Save failed', description: extractErrorMessage(err), variant: 'destructive' });
    } finally {
      setSavingKey(null);
    }
  };

  return (
    <div className="card-industrial p-5 space-y-4">
      <h2 className="font-semibold text-foreground flex items-center gap-2">
        <Mail className="h-4 w-4 text-primary" />
        Email Identities
      </h2>
      <p className="text-sm text-muted-foreground">
        Who transactional email is sent from. Changes apply immediately — no redeploy needed.
      </p>

      {loading ? (
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading…
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2">
          {FIELDS.map((field) => (
            <div key={field.key} className="space-y-1.5">
              <label htmlFor={`email-identity-${field.key}`} className="text-sm font-medium text-foreground">{field.label}</label>
              <div className="flex gap-2">
                <input
                  id={`email-identity-${field.key}`}
                  name={field.key}
                  type="text"
                  value={values[field.key] ?? ''}
                  placeholder={field.placeholder}
                  onChange={(e) => setValues((prev) => ({ ...prev, [field.key]: e.target.value }))}
                  className="input-field flex-1"
                />
                <button
                  type="button"
                  className="btn-secondary shrink-0"
                  disabled={savingKey === field.key}
                  onClick={() => handleSave(field.key)}
                  title={`Save ${field.label}`}
                  aria-label={`Save ${field.label}`}
                >
                  {savingKey === field.key ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
                </button>
              </div>
              <p className="text-xs text-muted-foreground">{descriptions[field.key] || field.help}</p>
            </div>
          ))}
        </div>
      )}

      <p className="text-xs text-muted-foreground border-t border-border pt-3">
        "Send to Production" emails are not configured here — they always go
        out as whichever internal staff member is logged in and clicks the
        button, so Fracktory can reply to the real person handling the order.
      </p>
    </div>
  );
}
