import { useState } from 'react';
import { registerStaffUser, extractErrorMessage } from '@/lib/api';
import { toast } from '@/hooks/use-toast';
import { UserPlus, Loader2, Eye, EyeOff } from 'lucide-react';

const emptyForm = {
  name: '',
  email: '',
  phone: '',
  password: '',
  confirm_password: '',
};

/**
 * Add a teammate (admin only). Lives inside the dashboard at
 * /dashboard/staff/new (#497); it used to be a standalone /staff/register page
 * that looked like a public sign-up form. POST /auth/staff/register is
 * require_role(["admin"]) and returns no login for the new account.
 *
 * The admin still sets the first password here. The invite-link flow, where the
 * teammate sets their own, comes with the internal_users split (#396).
 */
export default function AddStaffPage() {
  const [formData, setFormData] = useState(emptyForm);
  const [role, setRole] = useState<'internal' | 'admin'>('internal');
  const [showPassword, setShowPassword] = useState(false);
  const [isLoading, setIsLoading] = useState(false);

  const handleChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setFormData((prev) => ({ ...prev, [e.target.name]: e.target.value }));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();

    if (formData.password !== formData.confirm_password) {
      toast({ title: 'Passwords do not match', variant: 'destructive' });
      return;
    }

    setIsLoading(true);
    try {
      const data = await registerStaffUser({
        name: formData.name,
        email: formData.email,
        phone: formData.phone.trim() || undefined,
        password: formData.password,
        confirm_password: formData.confirm_password,
        role,
      });

      toast({
        title: `${role === 'admin' ? 'Admin' : 'Internal'} account created`,
        description: `${data.user.name} (${data.user.email}) can log in at /staff/login. Share their password with them separately.`,
      });
      setFormData(emptyForm);
      setRole('internal');
    } catch (err: unknown) {
      toast({
        title: 'Could not create the account',
        description: extractErrorMessage(err, 'An error occurred while creating the account.'),
        variant: 'destructive',
      });
    } finally {
      setIsLoading(false);
    }
  };

  const roleButton = (value: 'internal' | 'admin', label: string, hint: string) => (
    <button
      type="button"
      onClick={() => setRole(value)}
      aria-pressed={role === value}
      className={`rounded-md border px-4 py-3 text-left text-sm font-medium transition-colors ${
        role === value
          ? 'border-primary bg-primary/10 text-foreground'
          : 'border-border bg-background text-muted-foreground hover:border-primary/40'
      }`}
    >
      {label}
      <span className="block text-xs font-normal text-muted-foreground mt-0.5">{hint}</span>
    </button>
  );

  return (
    <div className="space-y-6 max-w-2xl">
      <div className="flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-md bg-primary/10">
          <UserPlus className="h-5 w-5 text-primary" />
        </div>
        <div>
          <h1 className="text-3xl font-bold text-foreground">Add staff</h1>
          <p className="text-muted-foreground">Create a login for a teammate.</p>
        </div>
      </div>

      <form className="card-industrial p-5 space-y-5" onSubmit={handleSubmit}>
        <div>
          <span className="text-sm font-medium text-foreground">Role</span>
          <div className="grid grid-cols-2 gap-2 mt-1.5">
            {roleButton('internal', 'Internal', 'Sales, BD, order processing')}
            {roleButton('admin', 'Admin', 'Everything Internal can do, plus Settings and adding staff')}
          </div>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <label className="block">
            <span className="text-sm font-medium text-foreground">Full name</span>
            <input type="text" name="name" required value={formData.name} onChange={handleChange}
              className="input-field mt-1.5" autoComplete="off" />
          </label>
          <label className="block">
            <span className="text-sm font-medium text-foreground">Email</span>
            <input type="email" name="email" required value={formData.email} onChange={handleChange}
              className="input-field mt-1.5" placeholder="teammate@fracktal.in" autoComplete="off" />
          </label>
          <label className="block sm:col-span-2">
            <span className="text-sm font-medium text-foreground">
              Phone <span className="font-normal text-muted-foreground">(optional)</span>
            </span>
            <input type="tel" name="phone" value={formData.phone} onChange={handleChange}
              className="input-field mt-1.5" autoComplete="off" />
          </label>
          <label className="block">
            <span className="text-sm font-medium text-foreground">Password</span>
            <input type={showPassword ? 'text' : 'password'} name="password" required minLength={8}
              value={formData.password} onChange={handleChange} className="input-field mt-1.5"
              autoComplete="new-password" />
          </label>
          <label className="block">
            <span className="text-sm font-medium text-foreground">Confirm password</span>
            <input type={showPassword ? 'text' : 'password'} name="confirm_password" required minLength={8}
              value={formData.confirm_password} onChange={handleChange} className="input-field mt-1.5"
              autoComplete="new-password" />
          </label>
        </div>

        <button type="button" onClick={() => setShowPassword((v) => !v)}
          className="flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground transition-colors">
          {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
          {showPassword ? 'Hide passwords' : 'Show passwords'}
        </button>

        <div className="flex justify-end">
          <button type="submit" disabled={isLoading} className="btn-primary">
            {isLoading ? <Loader2 className="h-4 w-4 animate-spin" /> : <UserPlus className="h-4 w-4" />}
            Create {role === 'admin' ? 'admin' : 'internal'} account
          </button>
        </div>
      </form>
    </div>
  );
}
