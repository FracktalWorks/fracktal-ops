import { useState } from 'react';
import { Link } from 'react-router-dom';
import { registerStaffUser, extractErrorMessage } from '@/lib/api';
import { toast } from '@/hooks/use-toast';
import { User, Mail, Lock, ArrowRight, Loader2, Phone, Eye, EyeOff } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { BrandLogo } from '@/components/layout/BrandLogo';

const emptyForm = {
  name: '',
  email: '',
  phone: '',
  password: '',
  confirm_password: '',
};

/**
 * Single staff-creation page — replaces the former InternalRegister.tsx
 * and AdminRegisterPage.tsx (removed 2026-09-12), which were two
 * near-identical forms whose only real difference was a role baked into
 * which page you happened to open. The role is now an explicit choice on
 * the form itself, backed by POST /auth/staff/register's `role` field —
 * this endpoint has always required an already-authenticated admin's
 * token (an admin creating an account for someone else, never
 * self-registration), so the acting admin choosing the new teammate's
 * role directly is more honest than it being an accident of URL.
 */
export default function StaffRegisterPage() {
  const [formData, setFormData] = useState(emptyForm);
  const [role, setRole] = useState<'internal' | 'admin'>('internal');
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [isLoading, setIsLoading] = useState(false);

  const handleChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setFormData((prev) => ({ ...prev, [e.target.name]: e.target.value }));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();

    if (formData.password !== formData.confirm_password) {
      toast({
        title: 'Validation Error',
        description: 'Passwords do not match.',
        variant: 'destructive',
      });
      return;
    }

    setIsLoading(true);

    try {
      // Deliberately NOT calling setCredentials with the response: it
      // returns the newly created teammate's own token, and logging the
      // acting admin into that fresh session would silently sign them out
      // of their own account after creating just one teammate.
      const data = await registerStaffUser({
        name: formData.name,
        email: formData.email,
        phone: formData.phone || undefined,
        password: formData.password,
        confirm_password: formData.confirm_password,
        role,
      });

      toast({
        title: `${role === 'admin' ? 'Admin' : 'Internal'} account created`,
        description: `${data.user.name} (${data.user.email}) can now log in at /staff/login. Share their password with them separately.`,
      });
      setFormData(emptyForm);
      setRole('internal');
    } catch (err: any) {
      toast({
        title: 'Registration Failed',
        description: extractErrorMessage(err, 'An error occurred during registration.'),
        variant: 'destructive',
      });
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="flex min-h-[calc(100vh-64px)] flex-col justify-center py-12 sm:px-6 lg:px-8">
      <div className="sm:mx-auto sm:w-full sm:max-w-md text-center flex flex-col items-center">
        <div className="flex justify-center mb-2">
          <BrandLogo className="scale-125" />
        </div>
        <h2 className="mt-4 text-center text-3xl font-bold tracking-tight text-foreground">
          Create staff account
        </h2>
        <p className="mt-2 text-center text-sm text-muted-foreground">
          Already have an account?{' '}
          <Link to="/staff/login" className="font-medium text-primary hover:text-primary/80 transition-colors">
            Log in here
          </Link>
        </p>
      </div>

      <div className="mt-8 sm:mx-auto sm:w-full sm:max-w-md">
        <div className="bg-background/50 border border-border backdrop-blur-xl py-8 px-4 shadow sm:rounded-2xl sm:px-10">
          <form className="space-y-5" onSubmit={handleSubmit}>

            {/* Account type */}
            <div>
              <label className="block text-sm font-medium text-foreground mb-2">Account type</label>
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={() => setRole('internal')}
                  className={`rounded-xl border px-4 py-3 text-sm font-medium transition-all ${
                    role === 'internal'
                      ? 'border-primary bg-primary/10 text-foreground'
                      : 'border-border/70 bg-background/70 text-muted-foreground hover:border-primary/40'
                  }`}
                >
                  Internal
                  <span className="block text-xs font-normal text-muted-foreground mt-0.5">Sales, BD, order processing</span>
                </button>
                <button
                  type="button"
                  onClick={() => setRole('admin')}
                  className={`rounded-xl border px-4 py-3 text-sm font-medium transition-all ${
                    role === 'admin'
                      ? 'border-primary bg-primary/10 text-foreground'
                      : 'border-border/70 bg-background/70 text-muted-foreground hover:border-primary/40'
                  }`}
                >
                  Admin
                  <span className="block text-xs font-normal text-muted-foreground mt-0.5">Full config &amp; pricing controls</span>
                </button>
              </div>
            </div>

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
                  placeholder="teammate@fracktal.in"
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
                  type="tel"
                  name="phone"
                  required
                  value={formData.phone}
                  onChange={handleChange}
                  className="block w-full rounded-xl border border-border/70 bg-background/70 pl-10 pr-4 py-3 text-sm text-foreground shadow-sm transition-all focus:border-primary focus:bg-background focus:ring-1 focus:ring-primary outline-none"
                  placeholder="+1 (555) 000-0000"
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
                  type={showPassword ? 'text' : 'password'}
                  name="password"
                  required
                  minLength={6}
                  value={formData.password}
                  onChange={handleChange}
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

            {/* Confirm Password */}
            <div>
              <label className="block text-sm font-medium text-foreground">Confirm Password</label>
              <div className="mt-2 relative">
                <div className="absolute inset-y-0 left-0 flex items-center pl-3 pointer-events-none text-muted-foreground">
                  <Lock className="h-5 w-5" />
                </div>
                <input
                  type={showConfirmPassword ? 'text' : 'password'}
                  name="confirm_password"
                  required
                  minLength={6}
                  value={formData.confirm_password}
                  onChange={handleChange}
                  className="block w-full rounded-xl border border-border/70 bg-background/70 pl-10 pr-10 py-3 text-sm text-foreground shadow-sm transition-all focus:border-primary focus:bg-background focus:ring-1 focus:ring-primary outline-none"
                  placeholder="••••••••"
                />
                <button
                  type="button"
                  onClick={() => setShowConfirmPassword(!showConfirmPassword)}
                  className="absolute inset-y-0 right-0 flex items-center pr-3 text-muted-foreground hover:text-foreground transition-colors"
                  aria-label={showConfirmPassword ? 'Hide password' : 'Show password'}
                >
                  {showConfirmPassword ? <EyeOff className="h-5 w-5" /> : <Eye className="h-5 w-5" />}
                </button>
              </div>
            </div>

            <Button
              type="submit"
              disabled={isLoading}
              className="w-full rounded-xl bg-primary hover:bg-primary/90 text-primary-foreground py-6 flex items-center justify-center gap-2 transition-all shadow-lg hover:shadow-primary/25 mt-2"
            >
              {isLoading ? <Loader2 className="w-5 h-5 animate-spin" /> : `Create ${role === 'admin' ? 'Admin' : 'Internal'} Account`}
              {!isLoading && <ArrowRight className="w-5 h-5" />}
            </Button>
          </form>
        </div>
      </div>
    </div>
  );
}
