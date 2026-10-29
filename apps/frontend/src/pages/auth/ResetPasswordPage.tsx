import { useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { toast } from '@/hooks/use-toast';
import { extractErrorMessage, resetPassword } from '@/lib/api';
import { useCustomerAuthStore, useStaffAuthStore } from '@/store/authStore';
import { AuthCard } from './ForgotPasswordPage';

const PASSWORD_MIN_LENGTH = 8;

export default function ResetPasswordPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const token = params.get('token') ?? '';
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [saving, setSaving] = useState(false);
  const [linkError, setLinkError] = useState<string | null>(token ? null : 'This link is incomplete. Ask for a new one.');

  const tooShort = password.length > 0 && password.length < PASSWORD_MIN_LENGTH;
  const mismatch = confirm.length > 0 && confirm !== password;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (password.length < PASSWORD_MIN_LENGTH || password !== confirm) return;
    setSaving(true);
    try {
      const data = await resetPassword(token, password);
      // The reset logs them in, into the portal their account belongs to.
      if (data.user.role === 'admin' || data.user.role === 'internal') {
        useStaffAuthStore.getState().setCredentials(data.access_token, data.user);
        navigate('/dashboard');
      } else {
        useCustomerAuthStore.getState().setCredentials(data.access_token, data.user);
        navigate('/');
      }
      toast({ title: 'Password changed', description: "You're logged in." });
    } catch (err) {
      setLinkError(extractErrorMessage(err, 'This reset link has expired or was already used. Ask for a new one.'));
    } finally {
      setSaving(false);
    }
  };

  if (linkError) {
    return (
      <AuthCard title="This link doesn't work">
        <p className="text-sm">{linkError}</p>
        <Link to="/forgot-password" className="mt-4 inline-block text-sm text-primary hover:underline">Send a new reset link</Link>
      </AuthCard>
    );
  }

  return (
    <AuthCard title="Choose a new password">
      <form onSubmit={submit} className="space-y-5">
        <div className="space-y-1.5">
          <Label htmlFor="reset-password">New password</Label>
          <Input id="reset-password" type="password" autoComplete="new-password" value={password}
                 onChange={(e) => setPassword(e.target.value)} aria-invalid={tooShort} className="rounded-md" />
          {tooShort && <p className="text-xs text-destructive">Use at least {PASSWORD_MIN_LENGTH} characters.</p>}
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="reset-confirm">Type it again</Label>
          <Input id="reset-confirm" type="password" autoComplete="new-password" value={confirm}
                 onChange={(e) => setConfirm(e.target.value)} aria-invalid={mismatch} className="rounded-md" />
          {mismatch && <p className="text-xs text-destructive">The two passwords don't match.</p>}
        </div>
        <Button type="submit" className="w-full rounded-md"
                disabled={saving || password.length < PASSWORD_MIN_LENGTH || password !== confirm}>
          {saving && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}Set password and log in
        </Button>
      </form>
    </AuthCard>
  );
}
