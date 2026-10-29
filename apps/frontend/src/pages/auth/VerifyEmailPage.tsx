import { useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { CheckCircle2, Loader2 } from 'lucide-react';
import { extractErrorMessage, verifyEmail } from '@/lib/api';
import { AuthCard } from './ForgotPasswordPage';

export default function VerifyEmailPage() {
  const [params] = useSearchParams();
  const token = params.get('token') ?? '';
  const [state, setState] = useState<{ status: 'checking' | 'done' | 'failed'; message?: string }>(
    token ? { status: 'checking' } : { status: 'failed', message: 'This link is incomplete.' }
  );
  const sent = useRef(false);

  useEffect(() => {
    // Once, even under React's double-invoked effects in development.
    if (!token || sent.current) return;
    sent.current = true;
    verifyEmail(token)
      .then(({ email }) => setState({ status: 'done', message: email }))
      .catch((err) => setState({ status: 'failed', message: extractErrorMessage(err, 'This confirmation link has expired.') }));
  }, [token]);

  if (state.status === 'checking') {
    return <AuthCard title="Confirming your email"><Loader2 className="mx-auto h-6 w-6 animate-spin text-muted-foreground" /></AuthCard>;
  }
  if (state.status === 'done') {
    return (
      <AuthCard title="Email confirmed">
        <p className="flex items-start gap-2 text-sm">
          <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-success" />
          <span><strong>{state.message}</strong> is confirmed. Quotes, order updates and invoices go there.</span>
        </p>
        <Link to="/" className="mt-4 inline-block text-sm text-primary hover:underline">Continue to your parts</Link>
      </AuthCard>
    );
  }
  return (
    <AuthCard title="This link doesn't work">
      <p className="text-sm">{state.message}</p>
      <Link to="/account" className="mt-4 inline-block text-sm text-primary hover:underline">Send a new link from your account</Link>
    </AuthCard>
  );
}
