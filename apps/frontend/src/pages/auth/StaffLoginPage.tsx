import { useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { useStaffAuthStore } from '@/store/authStore';
import { loginStaffUser, extractErrorMessage } from '@/lib/api';
import { toast } from '@/hooks/use-toast';
import { Mail, Lock, ArrowRight, Loader2, Eye, EyeOff } from 'lucide-react';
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
export default function StaffLoginPage() {
  const navigate = useNavigate();
  const setCredentials = useStaffAuthStore((state) => state.setCredentials);

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [isLoading, setIsLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsLoading(true);

    try {
      const data = await loginStaffUser({ email, password });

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
    } catch (err: any) {
      toast({
        title: 'Login Failed',
        description: extractErrorMessage(err, 'Invalid email or password.'),
        variant: 'destructive',
      });
    } finally {
      setIsLoading(false);
    }
  };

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
            Team Login
          </h2>
          <p className="mt-2 text-sm text-muted-foreground">
            Staff access — Sales, BD, order processing &amp; admin controls
          </p>
        </div>

        {/* Form Card */}
        <div className="rounded-2xl border border-primary/20 bg-background/50 backdrop-blur-xl p-8 shadow-xl shadow-primary/5">
          <form className="space-y-6" onSubmit={handleSubmit}>
            <div>
              <label className="block text-sm font-medium text-foreground">Email address</label>
              <div className="mt-2 relative">
                <div className="absolute inset-y-0 left-0 flex items-center pl-3 pointer-events-none text-muted-foreground">
                  <Mail className="h-5 w-5" />
                </div>
                <input
                  id="staff-login-email"
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="block w-full rounded-xl border border-border/70 bg-background/70 pl-10 pr-4 py-3 text-sm text-foreground shadow-sm transition-all focus:border-primary focus:bg-background focus:ring-1 focus:ring-primary outline-none"
                  placeholder="you@fracktal.in"
                />
              </div>
            </div>

            <div>
              <label className="block text-sm font-medium text-foreground">Password</label>
              <div className="mt-2 relative">
                <div className="absolute inset-y-0 left-0 flex items-center pl-3 pointer-events-none text-muted-foreground">
                  <Lock className="h-5 w-5" />
                </div>
                <input
                  id="staff-login-password"
                  type={showPassword ? 'text' : 'password'}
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
            </div>

            <Button
              id="staff-login-submit"
              type="submit"
              disabled={isLoading}
              className="w-full rounded-xl bg-primary hover:bg-primary/90 text-primary-foreground py-6 flex items-center justify-center gap-2 transition-all shadow-lg hover:shadow-primary/25"
            >
              {isLoading ? <Loader2 className="w-5 h-5 animate-spin" /> : 'Sign in'}
              {!isLoading && <ArrowRight className="w-5 h-5" />}
            </Button>
          </form>

          <div className="mt-6 text-center space-y-2">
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
