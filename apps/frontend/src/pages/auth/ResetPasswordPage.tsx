import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { toast } from '@/hooks/use-toast';
import { extractErrorMessage, resetPassword } from '@/lib/api';
import { signInPath } from '@/lib/signInPortal';
import { AuthCard } from './AuthCard';

const MIN_LENGTH = 8;
const LINK_BROKEN = 'This reset link is incomplete. Open the link from the email again, or ask for a new one.';

/**
 * Set a new password from an emailed link (Metorite 1557). One page for
 * customers and staff. The reset signs nobody in: the server says which
 * sign-in page to go to, and the person signs in there as usual (with their
 * authenticator code, for staff who use one).
 */
export default function ResetPasswordPage() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  // Read once, then dropped from the address bar (below), so the link's code
  // doesn't stay in the browser history or reach error reports and referrers.
  const [token] = useState(() => params.get('token') ?? '');

  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [linkError, setLinkError] = useState<string | null>(token ? null : LINK_BROKEN);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const url = new URL(window.location.href);
    if (!url.searchParams.has('token')) return;
    url.searchParams.delete('token');
    window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}${url.hash}`);
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (password.length < MIN_LENGTH) return setError(`Use at least ${MIN_LENGTH} characters for the new password.`);
    if (password !== confirm) return setError("The two passwords don't match. Type the same password in both boxes.");
    setSaving(true);
    try {
      const data = await resetPassword({ token, password });
      toast({ title: 'Password changed', description: 'Sign in with your new password.' });
      navigate(signInPath(data.signIn), { replace: true });
    } catch (err) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      const message = extractErrorMessage(err, "The password couldn't be changed. Try again in a minute.");
      // A bad or used link can't be fixed on this page; anything else can be retried.
      if (status === 400 && /link/i.test(message)) setLinkError(message);
      else setError(message);
    } finally {
      setSaving(false);
    }
  };

  if (linkError) {
    return (
      <AuthCard title="This link doesn't work">
        <p role="alert" className="text-sm text-foreground">{linkError}</p>
        <Link to="/forgot-password" className="mt-4 inline-block text-sm text-primary hover:text-primary/80">
          Send a new reset link
        </Link>
      </AuthCard>
    );
  }

  const field = (id: string, label: string, value: string, set: (v: string) => void) => (
    <div>
      <label htmlFor={id} className="block text-sm font-medium text-foreground">{label}</label>
      <input
        id={id}
        type="password"
        required
        autoComplete="new-password"
        value={value}
        onChange={(e) => { set(e.target.value); setError(null); }}
        className="mt-2 block w-full rounded-md border border-border bg-background px-3 py-2.5 text-sm text-foreground focus:border-primary focus:ring-1 focus:ring-primary outline-none"
      />
    </div>
  );

  return (
    <AuthCard title="Set a new password" subtitle="Setting it signs you out everywhere. Then sign in with the new password.">
      <form className="space-y-4" onSubmit={handleSubmit} noValidate>
        {field('reset-password', `New password (at least ${MIN_LENGTH} characters)`, password, setPassword)}
        {field('reset-confirm', 'Repeat the new password', confirm, setConfirm)}
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        <Button type="submit" disabled={saving} className="w-full rounded-md">
          {saving ? <><Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> Setting new password…</> : 'Set new password'}
        </Button>
      </form>
    </AuthCard>
  );
}
