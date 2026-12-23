import { useState } from 'react';
import { useNavigate, Navigate } from 'react-router-dom';
import { Loader2, KeyRound } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { toast } from '@/hooks/use-toast';
import { changePassword, extractErrorMessage } from '@/lib/api';
import { useCustomerAuthStore, useStaffAuthStore } from '@/store/authStore';

const MIN_LENGTH = 8;

/**
 * Change your own password (launch, 2026-12-23). One page for both portals:
 * `/account/password` (customers) and `/dashboard/account/password` (staff).
 * The server ends every other session when the password changes and hands
 * back a fresh login, which replaces this portal's session here.
 */
export default function ChangePasswordPage({ portal }: { portal: 'customer' | 'staff' }) {
  const navigate = useNavigate();
  const customer = useCustomerAuthStore();
  const staff = useStaffAuthStore();
  const session = portal === 'staff' ? staff : customer;
  const back = portal === 'staff' ? '/dashboard' : '/';

  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [confirm, setConfirm] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  if (!session.isAuthenticated) {
    return <Navigate to={portal === 'staff' ? '/staff/login' : '/login'} replace />;
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (next.length < MIN_LENGTH) return setError(`Use at least ${MIN_LENGTH} characters for the new password.`);
    if (next !== confirm) return setError("The new passwords don't match.");
    setSaving(true);
    try {
      const data = await changePassword({ currentPassword: current, newPassword: next });
      session.setCredentials(data.access_token, data.user);
      toast({ title: 'Password changed', description: 'Other devices are signed out.' });
      navigate(back);
    } catch (err) {
      setError(extractErrorMessage(err, 'The password could not be changed.'));
    } finally {
      setSaving(false);
    }
  };

  const field = (id: string, label: string, value: string, set: (v: string) => void, autoComplete: string) => (
    <div>
      <label htmlFor={id} className="block text-sm font-medium text-foreground">{label}</label>
      <input
        id={id}
        type="password"
        required
        autoComplete={autoComplete}
        value={value}
        onChange={(e) => { set(e.target.value); setError(null); }}
        className="mt-2 block w-full rounded-md border border-border bg-background px-3 py-2.5 text-sm text-foreground focus:border-primary focus:ring-1 focus:ring-primary outline-none"
      />
    </div>
  );

  return (
    <div className="mx-auto w-full max-w-md px-4 py-10">
      <div className="rounded-md border border-border bg-card p-6 shadow-sm">
        <h1 className="flex items-center gap-2 text-xl font-semibold text-foreground">
          <KeyRound className="h-5 w-5 text-primary" aria-hidden="true" /> Change password
        </h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Signed in as {session.user?.email}. Changing it signs you out on every other device.
        </p>
        <form className="mt-6 space-y-4" onSubmit={handleSubmit} noValidate>
          {field('current-password', 'Current password', current, setCurrent, 'current-password')}
          {field('new-password', `New password (at least ${MIN_LENGTH} characters)`, next, setNext, 'new-password')}
          {field('confirm-password', 'Repeat the new password', confirm, setConfirm, 'new-password')}
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
          <div className="flex gap-2">
            <Button type="submit" disabled={saving} className="flex-1 rounded-md">
              {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Change password'}
            </Button>
            <Button type="button" variant="outline" className="rounded-md" onClick={() => navigate(back)}>
              Cancel
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}
