import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, cleanup, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import AccountPage from '../AccountPage';
import { useCustomerAuthStore } from '@/store/authStore';

// My account (2026-10-29): what checkout fills in. Details and saved
// addresses are edited here once instead of typed at every order.

const { api } = vi.hoisted(() => ({
  api: {
    getAccount: vi.fn(),
    updateProfile: vi.fn(),
    addAddress: vi.fn(),
    updateAddress: vi.fn(),
    makeDefaultAddress: vi.fn(),
    deleteAddress: vi.fn(),
    changePassword: vi.fn(),
    resendVerificationEmail: vi.fn(),
  },
}));
vi.mock('@/lib/api', async (importOriginal) => ({ ...(await importOriginal<object>()), ...api }));

const OFFICE = { id: 'a1', label: 'Office', line1: '12 MG Road', line2: null, city: 'Bengaluru', state: 'Karnataka',
                 pincode: '560001', country: 'India', isDefault: true };
const FACTORY = { id: 'a2', label: 'Factory', line1: 'Plot 7, Peenya', line2: null, city: 'Bengaluru', state: 'Karnataka',
                  pincode: '560058', country: 'India', isDefault: false };
const ACCOUNT = { id: 'u1', name: 'Jane Doe', email: 'jane@example.com', phone: '9876543210', company: null,
                  emailVerified: false, addresses: [OFFICE, FACTORY] };

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/account']}>
      <Routes>
        <Route path="/account" element={<AccountPage />} />
        <Route path="/login" element={<p>Login page</p>} />
      </Routes>
    </MemoryRouter>
  );
}

describe('AccountPage', () => {
  beforeEach(() => {
    Object.values(api).forEach((fn) => fn.mockReset());
    api.getAccount.mockResolvedValue(ACCOUNT);
    useCustomerAuthStore.setState({ token: null, isAuthenticated: true, user: { id: 'u1', name: 'Jane Doe', email: 'jane@example.com' } });
  });
  afterEach(() => {
    cleanup();
    useCustomerAuthStore.setState({ token: null, user: null, isAuthenticated: false });
  });

  it('asks a logged-out visitor to log in first', async () => {
    useCustomerAuthStore.setState({ isAuthenticated: false, user: null });
    renderPage();
    expect(await screen.findByText('Login page')).toBeInTheDocument();
  });

  it('lists the saved addresses with the default marked, and asks to confirm the email', async () => {
    renderPage();
    expect(await screen.findByText('Office')).toBeInTheDocument();
    expect(screen.getByText('Default')).toBeInTheDocument();
    expect(screen.getByText('Plot 7, Peenya, Bengaluru, Karnataka 560058')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /send the link again/i })).toBeInTheDocument();
  });

  it('makes another address the default', async () => {
    api.makeDefaultAddress.mockResolvedValue({ ...FACTORY, isDefault: true });
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /make default/i }));
    await waitFor(() => expect(api.makeDefaultAddress).toHaveBeenCalledWith('a2'));
    expect(api.getAccount).toHaveBeenCalledTimes(2); // reloaded to show the new default
  });

  it('a new address needs a 6-digit PIN before it is saved', async () => {
    api.addAddress.mockResolvedValue({ ...FACTORY, id: 'a3' });
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /add an address/i }));
    fireEvent.change(screen.getByLabelText(/street address/i), { target: { value: '5 Lab Lane' } });
    fireEvent.change(screen.getByLabelText(/^city/i), { target: { value: 'Pune' } });
    fireEvent.change(screen.getByLabelText(/^state/i), { target: { value: 'Maharashtra' } });
    fireEvent.change(screen.getByLabelText(/pin code/i), { target: { value: '4110' } });
    fireEvent.click(screen.getByRole('button', { name: /save address/i }));
    expect(await screen.findByText('Enter a 6-digit PIN code.')).toBeInTheDocument();
    expect(api.addAddress).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText(/pin code/i), { target: { value: '411001' } });
    fireEvent.click(screen.getByRole('button', { name: /save address/i }));
    await waitFor(() => expect(api.addAddress).toHaveBeenCalledWith(expect.objectContaining({
      line1: '5 Lab Lane', city: 'Pune', state: 'Maharashtra', pincode: '411001',
    })));
  });

  it('editing details keeps the session and updates the name shown everywhere', async () => {
    api.updateProfile.mockResolvedValue({ ...ACCOUNT, name: 'Jane Rao' });
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /edit details/i }));
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Jane Rao' } });
    fireEvent.click(screen.getByRole('button', { name: /save details/i }));
    await waitFor(() => expect(useCustomerAuthStore.getState().user?.name).toBe('Jane Rao'));
    expect(useCustomerAuthStore.getState().isAuthenticated).toBe(true);
  });

  it('a password change keeps the customer logged in on the new token', async () => {
    // The change ends every older session, this one too (#527); the reply
    // carries the token to carry on with.
    useCustomerAuthStore.setState({ token: 'old-token' });
    api.changePassword.mockResolvedValue({ message: 'Password changed.', access_token: 'new-token', token_type: 'bearer' });
    renderPage();
    fireEvent.change(await screen.findByLabelText('Current password'), { target: { value: 'old-password' } });
    fireEvent.change(screen.getByLabelText('New password'), { target: { value: 'a-new-password' } });
    fireEvent.click(screen.getByRole('button', { name: /change password/i }));
    await waitFor(() => expect(useCustomerAuthStore.getState().token).toBe('new-token'));
    expect(api.changePassword).toHaveBeenCalledWith('old-password', 'a-new-password');
    expect(useCustomerAuthStore.getState().isAuthenticated).toBe(true);
    expect(useCustomerAuthStore.getState().user?.id).toBe('u1');
  });
});
