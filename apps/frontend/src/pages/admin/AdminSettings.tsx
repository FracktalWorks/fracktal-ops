import { useAdminStore } from '@/store/adminStore';
import { Settings, Save, Building2, Mail, Percent, FileText } from 'lucide-react';
import { EmailIdentitySettings } from '@/components/admin/EmailIdentitySettings';

export default function AdminSettings() {
  const { settings, updateSettings } = useAdminStore();

  return (
    <div className="space-y-6 max-w-4xl">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
            <Settings className="h-5 w-5 text-primary" />
          </div>
          <div>
            <h1 className="text-3xl font-bold text-foreground">Settings</h1>
            <p className="text-muted-foreground">
              Configure system-wide settings
            </p>
          </div>
        </div>
        <button className="btn-primary">
          <Save className="h-4 w-4" />
          Save Changes
        </button>
      </div>

      {/* Company Settings */}
      <div className="card-industrial p-5 space-y-4">
        <h2 className="font-semibold text-foreground flex items-center gap-2">
          <Building2 className="h-4 w-4 text-primary" />
          Company Information
        </h2>
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label className="text-sm font-medium text-foreground">Company Name</label>
            <input
              type="text"
              value={settings.companyName}
              onChange={(e) => updateSettings({ companyName: e.target.value })}
              className="input-field mt-1.5"
            />
          </div>
          <div>
            <label className="text-sm font-medium text-foreground">Company Email</label>
            <input
              type="email"
              value={settings.companyEmail}
              onChange={(e) => updateSettings({ companyEmail: e.target.value })}
              className="input-field mt-1.5"
            />
          </div>
        </div>
      </div>

      {/* Pricing Defaults */}
      <div className="card-industrial p-5 space-y-4">
        <h2 className="font-semibold text-foreground flex items-center gap-2">
          <Percent className="h-4 w-4 text-primary" />
          Pricing Defaults
        </h2>
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label className="text-sm font-medium text-foreground">Default Tax Rate (%)</label>
            <input
              type="number"
              value={settings.defaultTaxRate}
              onChange={(e) =>
                updateSettings({ defaultTaxRate: parseFloat(e.target.value) || 0 })
              }
              className="input-field mt-1.5"
              min={0}
              max={100}
            />
          </div>
          <div>
            <label className="text-sm font-medium text-foreground">Default Margin (%)</label>
            <input
              type="number"
              value={settings.defaultMargin}
              onChange={(e) =>
                updateSettings({ defaultMargin: parseFloat(e.target.value) || 0 })
              }
              className="input-field mt-1.5"
              min={0}
              max={100}
            />
          </div>
        </div>
      </div>

      {/* Upload Limits */}
      <div className="card-industrial p-5 space-y-4">
        <h2 className="font-semibold text-foreground flex items-center gap-2">
          <FileText className="h-4 w-4 text-primary" />
          Upload Limits
        </h2>
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label className="text-sm font-medium text-foreground">Max File Size (MB)</label>
            <input
              type="number"
              value={settings.maxFileSize / 1024 / 1024}
              onChange={(e) =>
                updateSettings({
                  maxFileSize: (parseFloat(e.target.value) || 40) * 1024 * 1024,
                })
              }
              className="input-field mt-1.5"
              min={1}
              max={100}
            />
          </div>
          <div>
            <label className="text-sm font-medium text-foreground">Max Files Per Upload</label>
            <input
              type="number"
              value={settings.maxFilesPerUpload}
              onChange={(e) =>
                updateSettings({ maxFilesPerUpload: parseInt(e.target.value) || 50 })
              }
              className="input-field mt-1.5"
              min={1}
              max={100}
            />
          </div>
          <div>
            <label className="text-sm font-medium text-foreground">
              Quote Validity (Days)
            </label>
            <input
              type="number"
              value={settings.quoteValidityDays}
              onChange={(e) =>
                updateSettings({ quoteValidityDays: parseInt(e.target.value) || 30 })
              }
              className="input-field mt-1.5"
              min={1}
              max={90}
            />
          </div>
        </div>
      </div>

      {/* Email Identities — the only section on this page backed by a real
          API (app_settings.py's AppSetting table). Everything else here
          (Company Info, Pricing Defaults, Upload Limits, Danger Zone) is
          local Zustand state with no backend wiring at all — a pre-
          existing gap, out of scope for this change. */}
      <EmailIdentitySettings />

      {/* Danger Zone */}
      <div className="card-industrial p-5 border-destructive/50">
        <h2 className="font-semibold text-destructive mb-4">Danger Zone</h2>
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <p className="font-medium text-foreground">Reset All Settings</p>
              <p className="text-sm text-muted-foreground">
                Reset all settings to their default values
              </p>
            </div>
            <button className="btn-secondary text-destructive border-destructive/50 hover:bg-destructive/10">
              Reset
            </button>
          </div>
          <div className="flex items-center justify-between">
            <div>
              <p className="font-medium text-foreground">Clear All Data</p>
              <p className="text-sm text-muted-foreground">
                Delete all quotes, orders, and customer data
              </p>
            </div>
            <button className="btn-secondary text-destructive border-destructive/50 hover:bg-destructive/10">
              Clear Data
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
