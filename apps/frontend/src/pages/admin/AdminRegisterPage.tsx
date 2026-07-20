import { useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { useAuthStore } from '@/store/authStore';
import { registerAdminUser } from '@/lib/api';
import { useUIStore } from '@/store/uiStore';
import { User, Mail, Lock, ArrowRight, Loader2, Phone, Shield } from 'lucide-react';
import { Button } from '@/components/ui/button';

export default function AdminRegisterPage() {
  const navigate = useNavigate();
  const setCredentials = useAuthStore((state) => state.setCredentials);
  const { addNotification } = useUIStore();

  const [formData, setFormData] = useState({
    name: '',
    email: '',
    phone: '',
    password: '',
    confirm_password: '',
  });
  const [isLoading, setIsLoading] = useState(false);

  const handleChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setFormData((prev) => ({ ...prev, [e.target.name]: e.target.value }));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (formData.password !== formData.confirm_password) {
      addNotification({
        title: 'Validation Error',
        message: 'Passwords do not match.',
        type: 'error',
      });
      return;
    }

    setIsLoading(true);

    try {
      const data = await registerAdminUser(formData);
      setCredentials(data.access_token, data.user);
      
      addNotification({
        title: 'Registration Successful',
        message: `Welcome, ${data.user.name}! Your admin account has been created.`,
        type: 'success',
      });
      
      navigate('/admin');
    } catch (err: any) {
      addNotification({
        title: 'Registration Failed',
        message: err.response?.data?.detail || 'An error occurred during registration.',
        type: 'error',
      });
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-background px-4 py-12"
      style={{
        backgroundImage: 'radial-gradient(ellipse 80% 50% at 50% -20%, hsl(0 72% 51% / 0.06), transparent)',
      }}
    >
      <div className="w-full max-w-md space-y-8">
        {/* Header */}
        <div className="text-center">
          <div className="mx-auto flex h-16 w-16 items-center justify-center">
            <img src="/fracktal-icon.png" alt="Fracktal" className="h-full w-full object-contain block dark:hidden" />
            <img src="/fracktal-icon-dark.png" alt="Fracktal" className="h-full w-full object-contain hidden dark:block" />
          </div>
          <h2 className="mt-6 text-3xl font-bold tracking-tight text-foreground">
            Create Admin Account
          </h2>
          <p className="mt-2 text-sm text-muted-foreground">
            Already have an account?{' '}
            <Link to="/admin/login" className="font-medium text-destructive hover:text-destructive/80 transition-colors">
              Sign in here
            </Link>
          </p>
        </div>

        {/* Form Card */}
        <div className="rounded-2xl border border-destructive/20 bg-background/50 backdrop-blur-xl p-8 shadow-xl shadow-destructive/5">
          <form className="space-y-5" onSubmit={handleSubmit}>
            
            {/* Full Name */}
            <div>
              <label className="block text-sm font-medium text-foreground">Full Name</label>
              <div className="mt-2 relative">
                <div className="absolute inset-y-0 left-0 flex items-center pl-3 pointer-events-none text-muted-foreground">
                  <User className="h-5 w-5" />
                </div>
                <input
                  id="admin-register-name"
                  type="text"
                  name="name"
                  required
                  value={formData.name}
                  onChange={handleChange}
                  className="block w-full rounded-xl border border-border/70 bg-background/70 pl-10 pr-4 py-3 text-sm text-foreground shadow-sm transition-all focus:border-destructive focus:bg-background focus:ring-1 focus:ring-destructive outline-none"
                  placeholder="John Doe"
                />
              </div>
            </div>

            {/* Email */}
            <div>
              <label className="block text-sm font-medium text-foreground">Email address</label>
              <div className="mt-2 relative">
                <div className="absolute inset-y-0 left-0 flex items-center pl-3 pointer-events-none text-muted-foreground">
                  <Mail className="h-5 w-5" />
                </div>
                <input
                  id="admin-register-email"
                  type="email"
                  name="email"
                  required
                  value={formData.email}
                  onChange={handleChange}
                  className="block w-full rounded-xl border border-border/70 bg-background/70 pl-10 pr-4 py-3 text-sm text-foreground shadow-sm transition-all focus:border-destructive focus:bg-background focus:ring-1 focus:ring-destructive outline-none"
                  placeholder="admin@fracktal.in"
                />
              </div>
            </div>

            {/* Phone */}
            <div>
              <label className="block text-sm font-medium text-foreground">Phone Number</label>
              <div className="mt-2 relative">
                <div className="absolute inset-y-0 left-0 flex items-center pl-3 pointer-events-none text-muted-foreground">
                  <Phone className="h-5 w-5" />
                </div>
                <input
                  id="admin-register-phone"
                  type="tel"
                  name="phone"
                  required
                  value={formData.phone}
                  onChange={handleChange}
                  className="block w-full rounded-xl border border-border/70 bg-background/70 pl-10 pr-4 py-3 text-sm text-foreground shadow-sm transition-all focus:border-destructive focus:bg-background focus:ring-1 focus:ring-destructive outline-none"
                  placeholder="+91 98765 43210"
                />
              </div>
            </div>

            {/* Password */}
            <div>
              <label className="block text-sm font-medium text-foreground">Password</label>
              <div className="mt-2 relative">
                <div className="absolute inset-y-0 left-0 flex items-center pl-3 pointer-events-none text-muted-foreground">
                  <Lock className="h-5 w-5" />
                </div>
                <input
                  id="admin-register-password"
                  type="password"
                  name="password"
                  required
                  minLength={6}
                  value={formData.password}
                  onChange={handleChange}
                  className="block w-full rounded-xl border border-border/70 bg-background/70 pl-10 pr-4 py-3 text-sm text-foreground shadow-sm transition-all focus:border-destructive focus:bg-background focus:ring-1 focus:ring-destructive outline-none"
                  placeholder="••••••••"
                />
              </div>
            </div>

            {/* Confirm Password */}
            <div>
              <label className="block text-sm font-medium text-foreground">Confirm Password</label>
              <div className="mt-2 relative">
                <div className="absolute inset-y-0 left-0 flex items-center pl-3 pointer-events-none text-muted-foreground">
                  <Lock className="h-5 w-5" />
                </div>
                <input
                  id="admin-register-confirm-password"
                  type="password"
                  name="confirm_password"
                  required
                  minLength={6}
                  value={formData.confirm_password}
                  onChange={handleChange}
                  className="block w-full rounded-xl border border-border/70 bg-background/70 pl-10 pr-4 py-3 text-sm text-foreground shadow-sm transition-all focus:border-destructive focus:bg-background focus:ring-1 focus:ring-destructive outline-none"
                  placeholder="••••••••"
                />
              </div>
            </div>

            <Button
              id="admin-register-submit"
              type="submit"
              disabled={isLoading}
              className="w-full rounded-xl bg-destructive hover:bg-destructive/90 text-white py-6 flex items-center justify-center gap-2 transition-all shadow-lg hover:shadow-destructive/25 mt-2"
            >
              {isLoading ? <Loader2 className="w-5 h-5 animate-spin" /> : 'Create Admin Account'}
              {!isLoading && <ArrowRight className="w-5 h-5" />}
            </Button>
          </form>

          <div className="mt-6 text-center">
            <p className="text-xs text-muted-foreground/60">
              <Link to="/internal/login" className="hover:text-muted-foreground transition-colors">
                ← Internal Portal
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
