import { useEffect, useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import QRCode from 'qrcode';
import { useStaffAuthStore } from '@/store/authStore';
import {
  loginStaffUser, extractErrorMessage, secondFactorStep, startTotpSetup, enableTotp,
} from '@/lib/api';
import type { components } from '@/types/api-schema';
import { toast } from '@/hooks/use-toast';
import { Mail, Lock, ArrowRight, Loader2, Eye, EyeOff, ShieldCheck } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { BrandLogo } from '@/components/layout/BrandLogo';

/**
 * Single staff login page — replaces the former InternalLoginPage.tsx and
 * AdminLoginPage.tsx (removed 2026-09-12). Those were two near-identical
 * pages hitting two near-identical backend endpoints; both the endpoints
 * and the "which login page do I redirect an unauthenticated visitor to"
 * logic (ProtectedRoute.tsx) had already needed a bugfix once purely
 * because there were two of them. There is nothing about being internal
 * vs. admin that changes what a login form looks like or does — the role
 * comes back from the server and decides what the account can see once
 * inside /dashboard, same as it always has.
 */
type LoginResponse = components['schemas']['LoginResponse'];
type TotpSetup = components['schemas']['TotpSetupResponse'];

/** Password, then (#527) the authenticator code, or first-time setup for an admin. */
type Step = 'password' | 'code' | 'setup';

const CODE_PATTERN = /^\d{6}$/;

/** "JBSWY3DPEHPK3PXP..." shown in groups of four, easier to type into an app. */
function groupKey(secret: string): string {
  return secret.replace(/(.{4})/g, '$1 ').trim();
}

export default function StaffLoginPage() {
  const navigate = useNavigate();
  const setCredentials = useStaffAuthStore((state) => state.setCredentials);

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [isLoading, setIsLoading] = useState(false);

  const [step, setStep] = useState<Step>('password');
  const [code, setCode] = useState('');
  const [codeError, setCodeError] = useState<string | null>(null);
  // Good only for the two setup calls; kept in memory, never stored (#527).
  const [setupToken, setSetupToken] = useState<string | null>(null);
  const [setup, setSetup] = useState<TotpSetup | null>(null);
  const [qrDataUrl, setQrDataUrl] = useState<string | null>(null);

  const backToPassword = (message?: string) => {
    setStep('password');
    setCode('');
    setCodeError(null);
    setSetupToken(null);
    setSetup(null);
    setQrDataUrl(null);
    if (message) toast({ title: 'Sign in again', description: message, variant: 'destructive' });
  };

  const finishLogin = (data: LoginResponse) => {
    // The backend's /auth/login is universal — it returns whatever role
    // the account really has, with no restriction. This is the one place
    // that decides "does this account belong on the staff portal at all."
    if (data.user.role !== 'internal' && data.user.role !== 'admin') {
      toast({
        title: 'Login Failed',
        description: 'This account does not have staff access.',
        variant: 'destructive',
      });
      return;
    }

    setCredentials(data.access_token, data.user);

    toast({
      title: 'Login Successful',
      description: `Welcome back, ${data.user.name}!`,
    });

    navigate('/dashboard');
  };

  // First-time setup: fetch a new secret with the setup token.
  useEffect(() => {
    if (step !== 'setup' || !setupToken) return;
    let cancelled = false;
    startTotpSetup(setupToken)
      .then((result) => { if (!cancelled) setSetup(result); })
      .catch((err) => {
        if (!cancelled) backToPassword(extractErrorMessage(err, 'Two-factor setup could not start.'));
      });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, setupToken]);

  // Then draw its QR code. If drawing fails, the key below still works.
  const otpauthUri = setup?.otpauthUri;
  useEffect(() => {
    if (!otpauthUri) return;
    let cancelled = false;
    QRCode.toDataURL(otpauthUri, { margin: 1, width: 200 })
      .then((url: string) => { if (!cancelled) setQrDataUrl(url); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [otpauthUri]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (step !== 'password' && !CODE_PATTERN.test(code)) {
      setCodeError('Enter the 6 digits your app shows.');
      return;
    }
    setIsLoading(true);
    setCodeError(null);

    try {
      if (step === 'setup') {
        if (!setupToken) return backToPassword();
        finishLogin(await enableTotp(setupToken, code));
        return;
      }
      finishLogin(await loginStaffUser({ email, password, totpCode: step === 'code' ? code : undefined }));
    } catch (err: any) {
      const factor = secondFactorStep(err);
      if (factor?.code === 'totp_required') {
        setStep('code');
      } else if (factor?.code === 'totp_setup_required' && factor.setupToken) {
        setSetupToken(factor.setupToken);
        setStep('setup');
      } else if (step !== 'password' && (factor?.code === 'totp_invalid' || err?.response?.status === 400)) {
        setCode('');
        setCodeError(extractErrorMessage(err, "That code didn't work."));
      } else if (step === 'setup' && err?.response?.status === 401) {
        backToPassword('Setup took too long. Sign in again to get a new QR code.');
      } else {
        toast({
          title: 'Login Failed',
          description: extractErrorMessage(err, 'Invalid email or password.'),
          variant: 'destructive',
        });
      }
    } finally {
      setIsLoading(false);
    }
  };

  const codeField = (
    <div>
      <label htmlFor="staff-login-code" className="block text-sm font-medium text-foreground">
        6-digit code
      </label>
      <input
        id="staff-login-code"
        type="text"
        inputMode="numeric"
        autoComplete="one-time-code"
        autoFocus
        required
        value={code}
        onChange={(e) => { setCode(e.target.value.replace(/\D/g, '').slice(0, 6)); setCodeError(null); }}
        aria-invalid={codeError ? true : undefined}
        aria-describedby={codeError ? 'staff-login-code-error' : undefined}
        className="mt-2 block w-full rounded-md border border-border/70 bg-background/70 px-4 py-3 text-center font-mono text-lg tracking-[0.4em] text-foreground shadow-sm focus:border-primary focus:ring-1 focus:ring-primary outline-none"
        placeholder="000000"
      />
      {codeError && (
        <p id="staff-login-code-error" role="alert" className="mt-2 text-sm text-destructive">{codeError}</p>
      )}
    </div>
  );

  return (
    <div className="flex min-h-screen items-center justify-center bg-background px-4"
      style={{
        backgroundImage: 'radial-gradient(ellipse 80% 50% at 50% -20%, hsl(var(--primary) / 0.08), transparent)',
      }}
    >
      <div className="w-full max-w-md space-y-8">
        {/* Header */}
        <div className="text-center flex flex-col items-center">
          <div className="flex justify-center mb-2">
            <BrandLogo className="scale-125" />
          </div>
          <h2 className="mt-4 text-3xl font-bold tracking-tight text-foreground">
            Staff sign-in
          </h2>
          <p className="mt-2 text-sm text-muted-foreground">
            Staff access — Sales, BD, order processing &amp; admin controls
          </p>
        </div>

        {/* Form Card */}
        <div className="rounded-2xl border border-primary/20 bg-background/50 backdrop-blur-xl p-8 shadow-xl shadow-primary/5">
          <form className="space-y-6" onSubmit={handleSubmit}>
            {step === 'code' && (
              <div className="space-y-4" data-testid="staff-login-code-step">
                <p className="flex items-start gap-2 text-sm text-muted-foreground">
                  <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-primary" aria-hidden="true" />
                  Enter the code from your authenticator app for {email}.
                </p>
                {codeField}
              </div>
            )}

            {step === 'setup' && (
              <div className="space-y-4" data-testid="staff-login-setup-step">
                <div className="space-y-1">
                  <p className="text-sm font-medium text-foreground">Set up two-factor login</p>
                  <p className="text-sm text-muted-foreground">
                    Admin accounts need a code from an authenticator app (Google Authenticator,
                    Microsoft Authenticator, 1Password) as well as the password. Scan this code
                    with the app, then enter the 6 digits it shows.
                  </p>
                </div>
                {setup ? (
                  <>
                    {qrDataUrl && (
                      <img
                        src={qrDataUrl}
                        alt="QR code for your authenticator app"
                        width={200}
                        height={200}
                        className="mx-auto rounded-md border border-border bg-white p-2"
                      />
                    )}
                    <div className="rounded-md border border-border p-3">
                      <p className="text-xs text-muted-foreground">Can't scan? Enter this key in the app:</p>
                      <p className="mt-1 break-all font-mono text-sm text-foreground" data-testid="staff-login-setup-key">
                        {groupKey(setup.secret)}
                      </p>
                    </div>
                    {codeField}
                  </>
                ) : (
                  <div role="status" className="flex items-center justify-center gap-2 py-6 text-sm text-muted-foreground">
                    <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> Preparing your QR code…
                  </div>
                )}
              </div>
            )}

            {step === 'password' && (<>
            <div>
              <label htmlFor="staff-login-email" className="block text-sm font-medium text-foreground">Email address</label>
              <div className="mt-2 relative">
                <div className="absolute inset-y-0 left-0 flex items-center pl-3 pointer-events-none text-muted-foreground">
                  <Mail className="h-5 w-5" />
                </div>
                <input
                  id="staff-login-email"
                  name="email"
                  type="email"
                  autoComplete="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="block w-full rounded-xl border border-border/70 bg-background/70 pl-10 pr-4 py-3 text-sm text-foreground shadow-sm transition-all focus:border-primary focus:bg-background focus:ring-1 focus:ring-primary outline-none"
                  placeholder="you@fracktal.in"
                />
              </div>
            </div>

            <div>
              <label htmlFor="staff-login-password" className="block text-sm font-medium text-foreground">Password</label>
              <div className="mt-2 relative">
                <div className="absolute inset-y-0 left-0 flex items-center pl-3 pointer-events-none text-muted-foreground">
                  <Lock className="h-5 w-5" />
                </div>
                <input
                  id="staff-login-password"
                  name="password"
                  type={showPassword ? 'text' : 'password'}
                  autoComplete="current-password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="block w-full rounded-xl border border-border/70 bg-background/70 pl-10 pr-10 py-3 text-sm text-foreground shadow-sm transition-all focus:border-primary focus:bg-background focus:ring-1 focus:ring-primary outline-none"
                  placeholder="••••••••"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword(!showPassword)}
                  className="absolute inset-y-0 right-0 flex items-center pr-3 text-muted-foreground hover:text-foreground transition-colors"
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                >
                  {showPassword ? <EyeOff className="h-5 w-5" /> : <Eye className="h-5 w-5" />}
                </button>
              </div>
              <div className="mt-2 text-right">
                <Link to="/forgot-password?portal=staff" className="text-sm text-primary hover:text-primary/80 transition-colors">
                  Forgot your password?
                </Link>
              </div>
            </div>
            </>)}

            <Button
              id="staff-login-submit"
              type="submit"
              disabled={isLoading || (step === 'setup' && !setup)}
              className="w-full rounded-xl bg-primary hover:bg-primary/90 text-primary-foreground py-6 flex items-center justify-center gap-2 transition-all shadow-lg hover:shadow-primary/25"
            >
              {isLoading ? <Loader2 className="w-5 h-5 animate-spin" /> : step === 'setup' ? 'Turn on and sign in' : step === 'code' ? 'Verify' : 'Sign in'}
              {!isLoading && <ArrowRight className="w-5 h-5" />}
            </Button>
          </form>

          <div className="mt-6 text-center space-y-2">
            {step !== 'password' && (
              <p className="text-sm">
                <button type="button" onClick={() => backToPassword()} className="text-muted-foreground underline-offset-4 hover:text-foreground hover:underline">
                  Use a different account
                </button>
              </p>
            )}
            <p className="text-sm text-muted-foreground">
              Don't have an account? Ask an existing admin to create one for you.
            </p>
            <p className="text-xs text-muted-foreground/60">
              <Link to="/login" className="hover:text-muted-foreground transition-colors">
                ← Back to Customer Login
              </Link>
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
