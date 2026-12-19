import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Loader2, MailCheck } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { BrandLogo } from '@/components/layout/BrandLogo';
import { toast } from '@/hooks/use-toast';
import { extractErrorMessage, requestPasswordReset } from '@/lib/api';

export function AuthCard({ title, subtitle, children }: { title: string; subtitle?: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="flex min-h-[calc(100vh-64px)] flex-col justify-center px-4 py-12">
      <div className="mx-auto w-full max-w-md">
        <div className="mb-6 flex justify-center"><BrandLogo /></div>
        <h1 className="text-center text-2xl font-bold tracking-tight text-foreground">{title}</h1>
        {subtitle && <p className="mt-2 text-center text-sm text-muted-foreground">{subtitle}</p>}
        <div className="mt-8 rounded-md border border-border bg-card p-6 sm:p-8">{children}</div>
      </div>
    </div>
  );
}

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState('');
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [sending, setSending] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSending(true);
    try {
      await requestPasswordReset(email.trim());
      setSentTo(email.trim());
    } catch (err) {
      toast({ title: "Couldn't send the link", description: extractErrorMessage(err), variant: 'destructive' });
    } finally {
      setSending(false);
    }
  };

  if (sentTo) {
    return (
      <AuthCard title="Check your email">
        <div className="space-y-4 text-sm">
          <p className="flex items-start gap-2">
            <MailCheck className="mt-0.5 h-4 w-4 shrink-0 text-success" />
            <span>If <strong>{sentTo}</strong> has an account, we've sent it a link to choose a new password. The link works once, for 1 hour.</span>
          </p>
          <p className="text-muted-foreground">Nothing arrived? Check spam, or <button className="text-primary hover:underline" onClick={() => setSentTo(null)}>try again</button>.</p>
          <Link to="/login" className="block text-primary hover:underline">Back to log in</Link>
        </div>
      </AuthCard>
    );
  }

  return (
    <AuthCard title="Reset your password" subtitle="Enter your account email and we'll send you a link.">
      <form onSubmit={submit} className="space-y-5">
        <div className="space-y-1.5">
          <Label htmlFor="forgot-email">Email address</Label>
          <Input id="forgot-email" type="email" required autoComplete="email" value={email}
                 onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" className="rounded-md" />
        </div>
        <Button type="submit" disabled={sending || !email.trim()} className="w-full rounded-md">
          {sending && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}Send reset link
        </Button>
        <p className="text-center text-sm"><Link to="/login" className="text-primary hover:underline">Back to log in</Link></p>
      </form>
    </AuthCard>
  );
}
