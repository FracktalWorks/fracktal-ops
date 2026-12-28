import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Loader2, MailCheck } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { extractErrorMessage, requestPasswordReset } from '@/lib/api';
import { signInPath, type SignInPortal } from '@/lib/signInPortal';
import { AuthCard } from './AuthCard';

/**
 * Ask for a password-reset link (Metorite 1557). One page for customers and
 * staff; `?portal=staff` (from the staff sign-in page) only changes where
 * "Back to sign in" goes. The server answers the same whether or not the
 * account exists, and so does this page.
 */
export default function ForgotPasswordPage() {
  const [params] = useSearchParams();
  const portal: SignInPortal = params.get('portal') === 'staff' ? 'staff' : 'customer';

  const [email, setEmail] = useState('');
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const address = email.trim();
    if (!address) return setError('Enter the email you sign in with.');
    setError(null);
    setSending(true);
    try {
      await requestPasswordReset({ email: address });
      setSentTo(address);
    } catch (err) {
      setError(extractErrorMessage(err, "The link couldn't be sent. Try again in a minute."));
    } finally {
      setSending(false);
    }
  };

  const backLink = (
    <Link to={signInPath(portal)} className="text-sm text-primary hover:text-primary/80">
      Back to sign in
    </Link>
  );

  if (sentTo) {
    return (
      <AuthCard title="Check your email">
        <div className="space-y-4 text-sm text-foreground">
          <p className="flex items-start gap-2" role="status">
            <MailCheck className="mt-0.5 h-4 w-4 shrink-0 text-primary" aria-hidden="true" />
            <span>
              If <strong>{sentTo}</strong> has an account, we've sent it a link to set a new password.
              The link works once, for 15 minutes.
            </span>
          </p>
          <p className="text-muted-foreground">
            Nothing arrived after a few minutes? Check your spam folder, or{' '}
            <button type="button" className="text-primary hover:underline" onClick={() => setSentTo(null)}>
              send it again
            </button>
            .
          </p>
          <p>{backLink}</p>
        </div>
      </AuthCard>
    );
  }

  return (
    <AuthCard title="Reset your password" subtitle="Enter the email you sign in with. We'll send you a link to set a new password.">
      <form className="space-y-5" onSubmit={handleSubmit} noValidate>
        <div>
          <label htmlFor="forgot-email" className="block text-sm font-medium text-foreground">Email address</label>
          <input
            id="forgot-email"
            type="email"
            required
            autoComplete="email"
            value={email}
            onChange={(e) => { setEmail(e.target.value); setError(null); }}
            placeholder="you@example.com"
            className="mt-2 block w-full rounded-md border border-border bg-background px-3 py-2.5 text-sm text-foreground focus:border-primary focus:ring-1 focus:ring-primary outline-none"
          />
        </div>
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        <Button type="submit" disabled={sending} className="w-full rounded-md">
          {sending ? <><Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> Sending reset link…</> : 'Send reset link'}
        </Button>
        {portal === 'staff' && (
          <p className="text-sm text-muted-foreground">
            Staff without two-factor login: ask an admin to help you sign in.
          </p>
        )}
        <p className="text-center">{backLink}</p>
      </form>
    </AuthCard>
  );
}
