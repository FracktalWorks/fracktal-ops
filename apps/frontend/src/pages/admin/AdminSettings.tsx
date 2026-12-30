import { Link } from 'react-router-dom';
import { Settings, Percent, Info, ArrowRight } from 'lucide-react';
import { EmailIdentitySettings } from '@/components/admin/EmailIdentitySettings';
import { GST_RATE } from '@/lib/money';
import { useUploadConfig } from '@/hooks/useUploadConfig';
import { MAX_UPLOAD_MB, formatMegabytes, maxUploadBytes, type UploadConfig } from '@/lib/uploadLimits';

/**
 * Staff Settings (#585). This page used to show editable company, tax,
 * margin, upload and quote-validity fields with a Save button, plus "Reset"
 * and "Clear Data" buttons. None of them did anything: the fields lived only
 * in this browser's local storage, nothing in the app read them, and the
 * buttons had no handler. An edit looked saved and changed no price. They are
 * gone; this page now says where each value really lives. The email identity
 * section below is real (server AppSetting) and stays editable.
 */
type SettingRow = { name: string; where: string; link?: { to: string; label: string } };

/** Upload and automatic-pricing limits, as the backend reports them now
 *  (GET /upload/config): never a number written into this page. */
function uploadLimitsRow(config: UploadConfig): SettingRow {
  const upload = config.directUploadEnabled
    ? `Maximum file size ${formatMegabytes(maxUploadBytes(config))} (direct uploads to storage are on; files up to ${MAX_UPLOAD_MB} MB go in one request).`
    : `Maximum file size ${MAX_UPLOAD_MB} MB, just under the 32 MiB request limit of the server the backend runs on.`;
  return {
    name: 'Upload limits',
    where: `${upload} Files of ${formatMegabytes(config.autoPriceMaxBytes)} and over are not sliced or checked automatically: our team prices them by hand. The file count per upload is set in code; the size limits are set on the backend server.`,
  };
}

const SETTINGS: SettingRow[] = [
  {
    name: 'Default margin',
    where: 'Set in the Pricing Engine, with per-material overrides.',
    link: { to: '/dashboard/engine', label: 'Open Pricing Engine' },
  },
  {
    name: 'GST rate',
    where: `${Math.round(GST_RATE * 100)}% on every quote and order. Set in code: a tax change needs the accountant's sign-off and changes every price at once.`,
  },
  {
    name: 'Quote validity',
    where: 'How long a quoted price holds before the customer must re-price. Set in the backend; drafts close automatically when it runs out.',
  },
  // 'Upload limits' comes from the backend: uploadLimitsRow() above.
  {
    name: 'Company name and address on invoices',
    where: 'Fixed in the invoice and email templates. The sender address for customer emails is set below.',
  },
];

export default function AdminSettings() {
  const uploadConfig = useUploadConfig();
  const settings = [...SETTINGS];
  // Where the old static row stood: after quote validity.
  settings.splice(settings.findIndex((s) => s.name === 'Quote validity') + 1, 0, uploadLimitsRow(uploadConfig));
  return (
    <div className="space-y-6 max-w-4xl">
      <div className="flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
          <Settings className="h-5 w-5 text-primary" />
        </div>
        <div>
          <h1 className="text-3xl font-bold text-foreground">Settings</h1>
          <p className="text-muted-foreground">Where each system-wide setting lives</p>
        </div>
      </div>

      <section className="card-industrial p-5 space-y-4" aria-labelledby="settings-where-heading" data-testid="settings-where">
        <h2 id="settings-where-heading" className="font-semibold text-foreground flex items-center gap-2">
          <Percent className="h-4 w-4 text-primary" />
          Pricing, limits and company details
        </h2>
        <p className="text-sm text-muted-foreground flex gap-2">
          <Info className="h-4 w-4 shrink-0 mt-0.5" aria-hidden />
          These aren't edited on this page. Each one shows where it's actually set.
        </p>
        <dl className="divide-y divide-border">
          {settings.map((s) => (
            <div key={s.name} className="py-3 grid gap-1 sm:grid-cols-[14rem_1fr] sm:gap-4">
              <dt className="text-sm font-medium text-foreground">{s.name}</dt>
              <dd className="text-sm text-muted-foreground">
                {s.where}
                {s.link && (
                  <Link to={s.link.to} className="ml-2 inline-flex items-center gap-1 text-primary hover:underline">
                    {s.link.label}
                    <ArrowRight className="h-3 w-3" aria-hidden />
                  </Link>
                )}
              </dd>
            </div>
          ))}
        </dl>
      </section>

      {/* Real setting: saved on the server (app_settings.py's AppSetting table). */}
      <EmailIdentitySettings />
    </div>
  );
}
