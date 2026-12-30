import { useState } from 'react';
import { useNavigate, useSearchParams, Link } from 'react-router-dom';
import { useCustomerAuthStore, useStaffAuthStore } from '@/store/authStore';
import { loginUser, extractErrorMessage, secondFactorStep } from '@/lib/api';
import { toast } from '@/hooks/use-toast';
import { Mail, Lock, ArrowRight, Loader2, Eye, EyeOff } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { BrandLogo } from '@/components/layout/BrandLogo';
import { quoteReturnPath } from '@/lib/quoteClaim';
export default function LoginPage() {
  const navigate = useNavigate();
  const setCredentials = useCustomerAuthStore((state) => state.setCredentials);
  // Back to the quote page the person came from (its claim code is kept
  // there, never in this URL: quoteClaim.ts).
  const [params] = useSearchParams();
  const next = quoteReturnPath(params.get('next'));

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [isLoading, setIsLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsLoading(true);

    try {
      const data = await loginUser({ email, password });

      toast({
        title: 'Login Successful',
        description: `Welcome back, ${data.user.name}!`,
      });

      // /auth/login (loginUser) is role-agnostic -- it authenticates any
      // User regardless of role, so a staff member who lands on this
      // customer-facing page still logs in successfully here. Write the
      // session into the store that matches their actual role, not always
      // the customer one -- ProtectedRoute's /dashboard gate reads from
      // useStaffAuthStore, so writing a staff session to the customer
      // store left them bounced straight back out after a "successful" login.
      const role = data.user.role || 'customer';
      if (role === 'admin' || role === 'internal') {
        useStaffAuthStore.getState().setCredentials(data.access_token, data.user);
        navigate('/dashboard');
      } else {
        setCredentials(data.access_token, data.user);
        navigate(next ?? '/');
      }
    } catch (err: any) {
      // A staff account with two-factor login (#527) finishes on Team Login,
      // which has the code and setup steps this page doesn't.
      if (secondFactorStep(err)) {
        toast({ title: 'Use the staff sign-in page', description: 'Staff accounts sign in on the staff sign-in page.' });
        navigate('/staff/login');
        return;
      }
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
    <div className="flex min-h-[calc(100vh-64px)] flex-col justify-center py-12 sm:px-6 lg:px-8">
      <div className="sm:mx-auto sm:w-full sm:max-w-md">
        <div className="flex justify-center mb-6">
          <BrandLogo />
        </div>
        <h2 className="mt-6 text-center text-3xl font-bold tracking-tight text-foreground">
          Sign in to your account
        </h2>
        <p className="mt-2 text-center text-sm text-muted-foreground">
          Or{' '}
          <Link to={next ? `/register?next=${encodeURIComponent(next)}` : '/register'} className="font-medium text-primary hover:text-primary/80 transition-colors">
            create a new account
          </Link>
        </p>
      </div>

      <div className="mt-8 sm:mx-auto sm:w-full sm:max-w-md">
        <div className="bg-background/50 border border-border backdrop-blur-xl py-8 px-4 shadow sm:rounded-2xl sm:px-10">
          <form className="space-y-6" onSubmit={handleSubmit}>
            <div>
              <label htmlFor="login-email" className="block text-sm font-medium text-foreground">Email address</label>
              <div className="mt-2 relative">
                <div className="absolute inset-y-0 left-0 flex items-center pl-3 pointer-events-none text-muted-foreground">
                  <Mail className="h-5 w-5" />
                </div>
                <input
                  id="login-email"
                  name="email"
                  type="email"
                  autoComplete="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="block w-full rounded-xl border border-border/70 bg-background/70 pl-10 pr-4 py-3 text-sm text-foreground shadow-sm transition-all focus:border-primary focus:bg-background focus:ring-1 focus:ring-primary outline-none"
                  placeholder="you@example.com"
                />
              </div>
            </div>

            <div>
              <label htmlFor="login-password" className="block text-sm font-medium text-foreground">Password</label>
              <div className="mt-2 relative">
                <div className="absolute inset-y-0 left-0 flex items-center pl-3 pointer-events-none text-muted-foreground">
                  <Lock className="h-5 w-5" />
                </div>
                <input
                  id="login-password"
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
                <Link to="/forgot-password" className="text-sm text-primary hover:text-primary/80 transition-colors">
                  Forgot your password?
                </Link>
              </div>
            </div>

            <Button
              type="submit"
              disabled={isLoading}
              className="w-full rounded-xl bg-primary hover:bg-primary/90 text-primary-foreground py-6 flex items-center justify-center gap-2 transition-all shadow-lg hover:shadow-[0_0_15px_rgba(239,68,68,0.4)] hover:-translate-y-0.5"
            >
              {isLoading ? <Loader2 className="w-5 h-5 animate-spin" /> : 'Sign in'}
              {!isLoading && <ArrowRight className="w-5 h-5" />}
            </Button>
          </form>
        </div>
      </div>
    </div>
  );
}
