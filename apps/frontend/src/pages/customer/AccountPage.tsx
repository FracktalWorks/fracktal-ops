import { useEffect, useState } from 'react';
import { Link, Navigate } from 'react-router-dom';
import { CheckCircle2, Loader2, MailWarning, MapPin, Pencil, Plus, Star, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { toast } from '@/hooks/use-toast';
import { AddressForm, addressToFields, emptyAddress, formatAddress } from '@/components/account/AddressForm';
import {
  type Account,
  type SavedAddress,
  addAddress,
  changePassword,
  deleteAddress,
  extractErrorMessage,
  getAccount,
  makeDefaultAddress,
  resendVerificationEmail,
  updateAddress,
  updateProfile,
} from '@/lib/api';
import { useCustomerAuthStore } from '@/store/authStore';

const PASSWORD_MIN_LENGTH = 8;

function Section({ title, description, children }: { title: string; description?: string; children: React.ReactNode }) {
  return (
    <section className="rounded-md border border-border bg-card p-5 sm:p-6">
      <h2 className="text-base font-semibold text-foreground">{title}</h2>
      {description && <p className="mt-1 text-sm text-muted-foreground">{description}</p>}
      <div className="mt-4">{children}</div>
    </section>
  );
}

function ProfileSection({ account, onSaved }: { account: Account; onSaved: (a: Account) => void }) {
  const updateUser = useCustomerAuthStore((s) => s.updateUser);
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(account.name);
  const [phone, setPhone] = useState(account.phone ?? '');
  const [company, setCompany] = useState(account.company ?? '');
  const [saving, setSaving] = useState(false);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setSaving(true);
    try {
      const updated = await updateProfile({ name: name.trim(), phone: phone.trim(), company: company.trim() });
      onSaved(updated);
      // Keep the sidebar and checkout's copy of the user in step.
      updateUser({ name: updated.name, phone: updated.phone ?? undefined, company: updated.company ?? undefined });
      setEditing(false);
      toast({ title: 'Details saved' });
    } catch (err) {
      toast({ title: "Couldn't save your details", description: extractErrorMessage(err), variant: 'destructive' });
    } finally {
      setSaving(false);
    }
  };

  if (!editing) {
    return (
      <Section title="Your details" description="Used on your orders and invoices.">
        <dl className="grid gap-3 text-sm sm:grid-cols-2">
          <div><dt className="text-muted-foreground">Name</dt><dd className="font-medium">{account.name}</dd></div>
          <div><dt className="text-muted-foreground">Email</dt><dd className="font-medium break-all">{account.email}</dd></div>
          <div><dt className="text-muted-foreground">Mobile</dt><dd className="font-medium">{account.phone || '—'}</dd></div>
          <div><dt className="text-muted-foreground">Company</dt><dd className="font-medium">{account.company || '—'}</dd></div>
        </dl>
        <Button variant="outline" size="sm" className="mt-4 rounded-md" onClick={() => setEditing(true)}>
          <Pencil className="mr-2 h-3.5 w-3.5" /> Edit details
        </Button>
      </Section>
    );
  }

  return (
    <Section title="Your details" description="Your email is your login, so it stays as it is.">
      <form onSubmit={save} className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5"><Label htmlFor="profile-name">Name</Label>
            <Input id="profile-name" value={name} onChange={(e) => setName(e.target.value)} className="rounded-md" /></div>
          <div className="space-y-1.5"><Label htmlFor="profile-phone">Mobile</Label>
            <Input id="profile-phone" value={phone} onChange={(e) => setPhone(e.target.value)} className="rounded-md" /></div>
          <div className="space-y-1.5 sm:col-span-2"><Label htmlFor="profile-company">Company <span className="font-normal text-muted-foreground">(optional)</span></Label>
            <Input id="profile-company" value={company} onChange={(e) => setCompany(e.target.value)} className="rounded-md" /></div>
        </div>
        <div className="flex gap-2">
          <Button type="submit" disabled={saving || !name.trim()} className="rounded-md">
            {saving && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}Save details
          </Button>
          <Button type="button" variant="outline" className="rounded-md" onClick={() => setEditing(false)} disabled={saving}>Cancel</Button>
        </div>
      </form>
    </Section>
  );
}

function AddressesSection({ account, reload }: { account: Account; reload: () => Promise<void> }) {
  const [editingId, setEditingId] = useState<string | 'new' | null>(account.addresses.length ? null : 'new');
  const [busyId, setBusyId] = useState<string | null>(null);

  const run = async (id: string, action: () => Promise<unknown>, done: string) => {
    setBusyId(id);
    try {
      await action();
      await reload();
      toast({ title: done });
    } catch (err) {
      toast({ title: 'Something went wrong', description: extractErrorMessage(err), variant: 'destructive' });
    } finally {
      setBusyId(null);
    }
  };

  return (
    <Section title="Delivery addresses" description="Checkout uses your default address. Pick another or add one at checkout any time.">
      <ul className="space-y-3">
        {account.addresses.map((a) =>
          editingId === a.id ? (
            <li key={a.id} className="rounded-md border border-border p-4">
              <AddressForm
                initial={addressToFields(a)}
                submitLabel="Save address"
                hideDefaultToggle={a.isDefault}
                onCancel={() => setEditingId(null)}
                onSubmit={async (input) => {
                  try {
                    await updateAddress(a.id, input);
                    await reload();
                    setEditingId(null);
                    toast({ title: 'Address saved' });
                  } catch (err) {
                    toast({ title: "Couldn't save the address", description: extractErrorMessage(err), variant: 'destructive' });
                  }
                }}
              />
            </li>
          ) : (
            <li key={a.id} className="flex flex-col gap-3 rounded-md border border-border p-4 sm:flex-row sm:items-start sm:justify-between">
              <div className="flex gap-3">
                <MapPin className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
                <div className="text-sm">
                  <p className="font-medium text-foreground">
                    {a.label || a.line1}
                    {a.isDefault && <span className="ml-2 rounded-md bg-primary/10 px-1.5 py-0.5 text-[11px] font-semibold text-primary">Default</span>}
                  </p>
                  <p className="text-muted-foreground">{formatAddress(a)}</p>
                </div>
              </div>
              <div className="flex shrink-0 gap-1">
                {!a.isDefault && (
                  <Button variant="ghost" size="sm" className="rounded-md" disabled={busyId === a.id}
                          onClick={() => run(a.id, () => makeDefaultAddress(a.id), 'Default address changed')}>
                    <Star className="mr-1.5 h-3.5 w-3.5" /> Make default
                  </Button>
                )}
                <Button variant="ghost" size="sm" className="rounded-md" onClick={() => setEditingId(a.id)} aria-label={`Edit ${a.label || a.line1}`}>
                  <Pencil className="h-3.5 w-3.5" />
                </Button>
                <Button variant="ghost" size="sm" className="rounded-md text-destructive hover:text-destructive" disabled={busyId === a.id}
                        aria-label={`Delete ${a.label || a.line1}`}
                        onClick={() => {
                          if (window.confirm('Delete this address? Orders already placed keep their own copy.')) {
                            run(a.id, () => deleteAddress(a.id), 'Address deleted');
                          }
                        }}>
                  <Trash2 className="h-3.5 w-3.5" />
                </Button>
              </div>
            </li>
          )
        )}
      </ul>
      {editingId === 'new' ? (
        <div className={account.addresses.length ? 'mt-4 rounded-md border border-border p-4' : ''}>
          <AddressForm
            initial={emptyAddress()}
            submitLabel="Save address"
            hideDefaultToggle={account.addresses.length === 0}
            onCancel={account.addresses.length ? () => setEditingId(null) : undefined}
            onSubmit={async (input) => {
              try {
                await addAddress(input);
                await reload();
                setEditingId(null);
                toast({ title: 'Address saved' });
              } catch (err) {
                toast({ title: "Couldn't save the address", description: extractErrorMessage(err), variant: 'destructive' });
              }
            }}
          />
        </div>
      ) : (
        <Button variant="outline" size="sm" className="mt-4 rounded-md" onClick={() => setEditingId('new')}>
          <Plus className="mr-2 h-3.5 w-3.5" /> Add an address
        </Button>
      )}
    </Section>
  );
}

function EmailSection({ account }: { account: Account }) {
  const [sending, setSending] = useState(false);
  if (account.emailVerified) {
    return (
      <p className="flex items-center gap-2 text-sm text-muted-foreground">
        <CheckCircle2 className="h-4 w-4 text-success" /> {account.email} is confirmed.
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-3 rounded-md border border-border bg-muted/40 p-4 text-sm sm:flex-row sm:items-center sm:justify-between">
      <p className="flex items-start gap-2">
        <MailWarning className="mt-0.5 h-4 w-4 shrink-0 text-amber-700 dark:text-amber-400" />
        <span>Confirm <strong>{account.email}</strong> so your quotes, order updates and invoices reach you.</span>
      </p>
      <Button size="sm" variant="outline" className="shrink-0 rounded-md" disabled={sending}
              onClick={async () => {
                setSending(true);
                try {
                  const { message } = await resendVerificationEmail();
                  toast({ title: 'Email sent', description: message });
                } catch (err) {
                  toast({ title: "Couldn't send the email", description: extractErrorMessage(err), variant: 'destructive' });
                } finally {
                  setSending(false);
                }
              }}>
        {sending && <Loader2 className="mr-2 h-3.5 w-3.5 animate-spin" />}Send the link again
      </Button>
    </div>
  );
}

function PasswordSection() {
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [saving, setSaving] = useState(false);
  const setToken = useCustomerAuthStore((s) => s.setToken);
  const tooShort = next.length > 0 && next.length < PASSWORD_MIN_LENGTH;

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!current || next.length < PASSWORD_MIN_LENGTH) return;
    setSaving(true);
    try {
      // The change ends every older session, this one included: keep going
      // on the new token the backend sends back.
      const { access_token } = await changePassword(current, next);
      setToken(access_token);
      setCurrent('');
      setNext('');
      toast({ title: 'Password changed' });
    } catch (err) {
      toast({ title: "Couldn't change your password", description: extractErrorMessage(err), variant: 'destructive' });
    } finally {
      setSaving(false);
    }
  };

  return (
    <Section title="Password">
      <form onSubmit={save} className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-1.5"><Label htmlFor="pw-current">Current password</Label>
          <Input id="pw-current" type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} className="rounded-md" /></div>
        <div className="space-y-1.5"><Label htmlFor="pw-new">New password</Label>
          <Input id="pw-new" type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} className="rounded-md" aria-invalid={tooShort} />
          {tooShort && <p className="text-xs text-destructive">Use at least {PASSWORD_MIN_LENGTH} characters.</p>}</div>
        <div className="sm:col-span-2">
          <Button type="submit" disabled={saving || !current || next.length < PASSWORD_MIN_LENGTH} className="rounded-md">
            {saving && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}Change password
          </Button>
        </div>
      </form>
    </Section>
  );
}

export default function AccountPage() {
  const isAuthenticated = useCustomerAuthStore((s) => s.isAuthenticated);
  const [account, setAccount] = useState<Account | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reload = async () => {
    try {
      setAccount(await getAccount());
      setError(null);
    } catch (err) {
      setError(extractErrorMessage(err, "Couldn't load your account."));
    }
  };

  useEffect(() => {
    if (isAuthenticated) reload();
  }, [isAuthenticated]);

  if (!isAuthenticated) return <Navigate to="/login?next=/account" replace />;

  return (
    <div className="mx-auto w-full max-w-3xl space-y-5 px-4 py-8 sm:px-6">
      <header>
        <h1 className="text-2xl font-bold text-foreground">My account</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Checkout fills in these details for you. Change them here, or at checkout for one order.{' '}
          <Link to="/orders" className="text-primary hover:underline">See your orders</Link>
        </p>
      </header>
      {error && <p className="rounded-md border border-destructive/40 bg-destructive/5 p-4 text-sm text-destructive">{error}</p>}
      {!account && !error && <div className="flex justify-center py-12"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>}
      {account && (
        <>
          <EmailSection account={account} />
          <ProfileSection account={account} onSaved={setAccount} />
          <AddressesSection account={account} reload={reload} />
          <PasswordSection />
        </>
      )}
    </div>
  );
}
