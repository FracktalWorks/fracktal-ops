import { useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { useAuthStore } from '@/store/authStore';
import { loginAdminUser } from '@/lib/api';
import { useUIStore } from '@/store/uiStore';
import { Mail, Lock, ArrowRight, Loader2, Shield } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { BrandLogo } from '@/components/layout/BrandLogo';

export default function AdminLoginPage() {
  const navigate = useNavigate();
  const setCredentials = useAuthStore((state) => state.setCredentials);
  const { addNotification } = useUIStore();

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [isLoading, setIsLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsLoading(true);

    try {
      const data = await loginAdminUser({ email, password });
      setCredentials(data.access_token, data.user);
      
      addNotification({
        title: 'Login Successful',
        message: `Welcome back, ${data.user.name}!`,
        type: 'success',
      });
      
      navigate('/dashboard');
    } catch (err: any) {
      addNotification({
        title: 'Login Failed',
        message: err.response?.data?.detail || 'Invalid email or password.',
        type: 'error',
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
        <div className="text-center">
          <div className="flex justify-center mb-6">
            <BrandLogo />
          </div>
          <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-xl bg-primary/10">
            <Shield className="h-8 w-8 text-primary" />
          </div>
          <h2 className="mt-6 text-3xl font-bold tracking-tight text-foreground">
            Team Login
          </h2>
          <p className="mt-2 text-sm text-muted-foreground">
            Admin access — full configuration &amp; pricing engine controls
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
                  id="admin-login-email"
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="block w-full rounded-xl border border-border/70 bg-background/70 pl-10 pr-4 py-3 text-sm text-foreground shadow-sm transition-all focus:border-primary focus:bg-background focus:ring-1 focus:ring-primary outline-none"
                  placeholder="admin@fracktal.in"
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
                  id="admin-login-password"
                  type="password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="block w-full rounded-xl border border-border/70 bg-background/70 pl-10 pr-4 py-3 text-sm text-foreground shadow-sm transition-all focus:border-primary focus:bg-background focus:ring-1 focus:ring-primary outline-none"
                  placeholder="••••••••"
                />
              </div>
            </div>

            <Button
              id="admin-login-submit"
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
              Need an admin account?{' '}
              <Link to="/admin/register" className="font-medium text-primary hover:text-primary/80 transition-colors">
                Register here
              </Link>
            </p>
            <p className="text-xs text-muted-foreground/60">
              <Link to="/internal/login" className="hover:text-muted-foreground transition-colors">
                ← Staff Login
              </Link>
              {' · '}
              <Link to="/login" className="hover:text-muted-foreground transition-colors">
                Customer Portal
              </Link>
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
