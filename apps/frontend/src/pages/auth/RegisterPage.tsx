import { useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { useAuthStore } from '@/store/authStore';
import { registerUser } from '@/lib/api';
import { useUIStore } from '@/store/uiStore';
import { User, Building2, Mail, Lock, ArrowRight, Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { BrandLogo } from '@/components/layout/BrandLogo';
export default function RegisterPage() {
  const navigate = useNavigate();
  const setCredentials = useAuthStore((state) => state.setCredentials);
  const { addNotification } = useUIStore();

  const [formData, setFormData] = useState({
    name: '',
    company: '',
    email: '',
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
      const data = await registerUser(formData);
      setCredentials(data.access_token, data.user);
      
      addNotification({
        title: 'Registration Successful',
        message: `Welcome, ${data.user.name}! Your account has been created.`,
        type: 'success',
      });
      
      navigate('/');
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
    <div className="flex min-h-[calc(100vh-64px)] flex-col justify-center py-12 sm:px-6 lg:px-8">
      <div className="sm:mx-auto sm:w-full sm:max-w-md">
        <div className="flex justify-center mb-6">
          <BrandLogo />
        </div>
        <h2 className="mt-6 text-center text-3xl font-bold tracking-tight text-foreground">
          Create an account
        </h2>
        <p className="mt-2 text-center text-sm text-muted-foreground">
          Already have an account?{' '}
          <Link to="/login" className="font-medium text-primary hover:text-primary/80 transition-colors">
            Log in here
          </Link>
        </p>
      </div>

      <div className="mt-8 sm:mx-auto sm:w-full sm:max-w-md">
        <div className="bg-background/50 border border-border backdrop-blur-xl py-8 px-4 shadow sm:rounded-2xl sm:px-10">
          <form className="space-y-5" onSubmit={handleSubmit}>
            
            {/* Full Name */}
            <div>
              <label className="block text-sm font-medium text-foreground">Full Name</label>
              <div className="mt-2 relative">
                <div className="absolute inset-y-0 left-0 flex items-center pl-3 pointer-events-none text-muted-foreground">
                  <User className="h-5 w-5" />
                </div>
                <input
                  type="text"
                  name="name"
                  required
                  value={formData.name}
                  onChange={handleChange}
                  className="block w-full rounded-xl border border-border/70 bg-background/70 pl-10 pr-4 py-3 text-sm text-foreground shadow-sm transition-all focus:border-primary focus:bg-background focus:ring-1 focus:ring-primary outline-none"
                  placeholder="John Doe"
                />
              </div>
            </div>

            {/* Company */}
            <div>
              <label className="block text-sm font-medium text-foreground">Company Name <span className="text-muted-foreground font-normal">(Optional)</span></label>
              <div className="mt-2 relative">
                <div className="absolute inset-y-0 left-0 flex items-center pl-3 pointer-events-none text-muted-foreground">
                  <Building2 className="h-5 w-5" />
                </div>
                <input
                  type="text"
                  name="company"
                  value={formData.company}
                  onChange={handleChange}
                  className="block w-full rounded-xl border border-border/70 bg-background/70 pl-10 pr-4 py-3 text-sm text-foreground shadow-sm transition-all focus:border-primary focus:bg-background focus:ring-1 focus:ring-primary outline-none"
                  placeholder="Acme Corp"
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
                  type="email"
                  name="email"
                  required
                  value={formData.email}
                  onChange={handleChange}
                  className="block w-full rounded-xl border border-border/70 bg-background/70 pl-10 pr-4 py-3 text-sm text-foreground shadow-sm transition-all focus:border-primary focus:bg-background focus:ring-1 focus:ring-primary outline-none"
                  placeholder="you@example.com"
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
                  type="password"
                  name="password"
                  required
                  minLength={6}
                  value={formData.password}
                  onChange={handleChange}
                  className="block w-full rounded-xl border border-border/70 bg-background/70 pl-10 pr-4 py-3 text-sm text-foreground shadow-sm transition-all focus:border-primary focus:bg-background focus:ring-1 focus:ring-primary outline-none"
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
                  type="password"
                  name="confirm_password"
                  required
                  minLength={6}
                  value={formData.confirm_password}
                  onChange={handleChange}
                  className="block w-full rounded-xl border border-border/70 bg-background/70 pl-10 pr-4 py-3 text-sm text-foreground shadow-sm transition-all focus:border-primary focus:bg-background focus:ring-1 focus:ring-primary outline-none"
                  placeholder="••••••••"
                />
              </div>
            </div>

            <Button
              type="submit"
              disabled={isLoading}
              className="w-full rounded-xl bg-primary hover:bg-primary/90 text-primary-foreground py-6 flex items-center justify-center gap-2 transition-all mt-2 shadow-lg hover:shadow-[0_0_15px_rgba(239,68,68,0.4)] hover:-translate-y-0.5"
            >
              {isLoading ? <Loader2 className="w-5 h-5 animate-spin" /> : 'Create Account'}
              {!isLoading && <ArrowRight className="w-5 h-5" />}
            </Button>
          </form>
        </div>
      </div>
    </div>
  );
}
