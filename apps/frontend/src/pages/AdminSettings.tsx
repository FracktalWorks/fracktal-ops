import { MainLayout } from '@/components/layout/MainLayout';
import { Save, Building2, IndianRupee, Bell, Shield, Palette } from 'lucide-react';

export default function AdminSettings() {
  return (
    <MainLayout>
      <div className="space-y-6">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-3xl font-bold text-foreground">Settings</h1>
            <p className="mt-1 text-muted-foreground">
              Configure system-wide settings and preferences
            </p>
          </div>
          <button className="btn-primary">
            <Save className="h-4 w-4" />
            Save Changes
          </button>
        </div>

        <div className="grid gap-6 lg:grid-cols-2">
          {/* Company Settings */}
          <div className="card-industrial p-6 space-y-5">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10">
                <Building2 className="h-5 w-5 text-primary" />
              </div>
              <h2 className="font-semibold text-foreground">Company Details</h2>
            </div>
            <div className="space-y-4">
              <div>
                <label className="text-sm font-medium text-foreground">Company Name</label>
                <input
                  type="text"
                  defaultValue="Fracktal Works"
                  className="input-field mt-1.5"
                />
              </div>
              <div>
                <label className="text-sm font-medium text-foreground">Address</label>
                <textarea
                  defaultValue="Bangalore, India"
                  rows={2}
                  className="input-field mt-1.5 resize-none"
                />
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label className="text-sm font-medium text-foreground">Email</label>
                  <input
                    type="email"
                    defaultValue="quotes@fracktal.in"
                    className="input-field mt-1.5"
                  />
                </div>
                <div>
                  <label className="text-sm font-medium text-foreground">Phone</label>
                  <input
                    type="tel"
                    defaultValue="+91 80 1234 5678"
                    className="input-field mt-1.5"
                  />
                </div>
              </div>
            </div>
          </div>

          {/* Pricing Defaults */}
          <div className="card-industrial p-6 space-y-5">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-success/10">
                <IndianRupee className="h-5 w-5 text-success" />
              </div>
              <h2 className="font-semibold text-foreground">Pricing Defaults</h2>
            </div>
            <div className="space-y-4">
              <div>
                <label className="text-sm font-medium text-foreground">Default Margin (%)</label>
                <input
                  type="number"
                  defaultValue="25"
                  className="input-field mt-1.5"
                />
              </div>
              <div>
                <label className="text-sm font-medium text-foreground">Startup Cost (₹)</label>
                <input
                  type="number"
                  defaultValue="500"
                  className="input-field mt-1.5"
                />
              </div>
              <div>
                <label className="text-sm font-medium text-foreground">Currency</label>
                <select className="input-field mt-1.5">
                  <option value="INR">INR (₹)</option>
                  <option value="USD">USD ($)</option>
                  <option value="EUR">EUR (€)</option>
                </select>
              </div>
            </div>
          </div>

          {/* Notifications */}
          <div className="card-industrial p-6 space-y-5">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-warning/10">
                <Bell className="h-5 w-5 text-warning" />
              </div>
              <h2 className="font-semibold text-foreground">Notifications</h2>
            </div>
            <div className="space-y-4">
              <label className="flex items-center justify-between cursor-pointer">
                <span className="text-sm text-foreground">Email on new quote</span>
                <input type="checkbox" defaultChecked className="h-4 w-4 accent-primary" />
              </label>
              <label className="flex items-center justify-between cursor-pointer">
                <span className="text-sm text-foreground">Email on quote conversion</span>
                <input type="checkbox" defaultChecked className="h-4 w-4 accent-primary" />
              </label>
              <label className="flex items-center justify-between cursor-pointer">
                <span className="text-sm text-foreground">Daily summary report</span>
                <input type="checkbox" className="h-4 w-4 accent-primary" />
              </label>
            </div>
          </div>

          {/* Security */}
          <div className="card-industrial p-6 space-y-5">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-destructive/10">
                <Shield className="h-5 w-5 text-destructive" />
              </div>
              <h2 className="font-semibold text-foreground">Security</h2>
            </div>
            <div className="space-y-4">
              <div>
                <label className="text-sm font-medium text-foreground">Session Timeout (minutes)</label>
                <input
                  type="number"
                  defaultValue="60"
                  className="input-field mt-1.5"
                />
              </div>
              <label className="flex items-center justify-between cursor-pointer">
                <span className="text-sm text-foreground">Require 2FA for admin</span>
                <input type="checkbox" className="h-4 w-4 accent-primary" />
              </label>
              <label className="flex items-center justify-between cursor-pointer">
                <span className="text-sm text-foreground">Log all quote exports</span>
                <input type="checkbox" defaultChecked className="h-4 w-4 accent-primary" />
              </label>
            </div>
          </div>
        </div>
      </div>
    </MainLayout>
  );
}
