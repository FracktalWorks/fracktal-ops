import { useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { useAuthStore } from '@/store/authStore';
import { loginInternalUser } from '@/lib/api';
import { useUIStore } from '@/store/uiStore';
import { Mail, Lock, ArrowRight, Loader2, Shield, AlertCircle } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { BrandLogo } from '@/components/layout/BrandLogo';

export default function InternalLoginPage() {
  const navigate = useNavigate();
  const setCredentials = useAuthStore((state) => state.setCredentials);
  const { addNotification } = useUIStore();

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState('');

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsLoading(true);
    setError('');

    try {
      const data = await loginInternalUser({ email, password });
      setCredentials(data.access_token, data.user);
      
      addNotification({
        title: 'Login Successful',
        message: `Welcome back, ${data.user.name}!`,
        type: 'success',
      });
      
      navigate('/internal');
    } catch (err: any) {
      setError(err.response?.data?.detail || 'Invalid email or password. Please try again.');
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-background px-4"
      style={{
        backgroundImage: 'radial-gradient(ellipse 80% 50% at 50% -20%, hsl(38 92% 50% / 0.08), transparent)',
      }}
    >
      <div className="w-full max-w-md space-y-8">
        {/* Header */}
        <div className="text-center">
          <div className="flex justify-center mb-6">
            <BrandLogo />
          </div>
          <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-xl bg-primary/10">
            <Shield className="h-8 w-8 text-amber-500" />
          </div>
          <h2 className="mt-6 text-3xl font-bold tracking-tight text-foreground">
            Internal Portal
          </h2>
          <p className="mt-2 text-sm text-muted-foreground">
            Sign in with your internal account
          </p>
        </div>

        {/* Form Card */}
        <div className="rounded-2xl border border-amber-500/20 bg-background/50 backdrop-blur-xl p-8 shadow-xl shadow-amber-500/5">
          <form className="space-y-6" onSubmit={handleSubmit}>
            {error && (
              <div className="p-4 rounded-xl bg-destructive/10 border border-destructive/20 text-destructive text-sm flex items-center gap-3 animate-in fade-in slide-in-from-top-2 duration-300">
                <AlertCircle className="h-5 w-5 shrink-0" />
                <p>{error}</p>
              </div>
            )}
            <div>
              <label className="block text-sm font-medium text-foreground">Email address</label>
              <div className="mt-2 relative">
                <div className="absolute inset-y-0 left-0 flex items-center pl-3 pointer-events-none text-muted-foreground">
                  <Mail className="h-5 w-5" />
                </div>
                <input
                  id="internal-login-email"
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="block w-full rounded-xl border border-border/70 bg-background/70 pl-10 pr-4 py-3 text-sm text-foreground shadow-sm transition-all focus:border-amber-500 focus:bg-background focus:ring-1 focus:ring-amber-500 outline-none"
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
                  id="internal-login-password"
                  type="password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="block w-full rounded-xl border border-border/70 bg-background/70 pl-10 pr-4 py-3 text-sm text-foreground shadow-sm transition-all focus:border-amber-500 focus:bg-background focus:ring-1 focus:ring-amber-500 outline-none"
                  placeholder="••••••••"
                />
              </div>
            </div>

            <Button
              id="internal-login-submit"
              type="submit"
              disabled={isLoading}
              className="w-full rounded-xl bg-amber-500 hover:bg-amber-600 text-white py-6 flex items-center justify-center gap-2 transition-all shadow-lg hover:shadow-amber-500/25"
            >
              {isLoading ? <Loader2 className="w-5 h-5 animate-spin" /> : 'Sign in'}
              {!isLoading && <ArrowRight className="w-5 h-5" />}
            </Button>
          </form>

          <div className="mt-6 text-center space-y-2">
            <p className="text-sm text-muted-foreground">
              Don't have an account?{' '}
              <Link to="/internal/register" className="font-medium text-amber-500 hover:text-amber-400 transition-colors">
                Register here
              </Link>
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
