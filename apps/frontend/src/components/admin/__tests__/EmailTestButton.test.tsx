import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';

const { sendTestEmailApi } = vi.hoisted(() => ({ sendTestEmailApi: vi.fn() }));
vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  fetchAppSettingsApi: vi.fn().mockResolvedValue({ settings: [] }),
  sendTestEmailApi,
}));
vi.mock('@/hooks/use-toast', () => ({ toast: vi.fn() }));

import { EmailIdentitySettings } from '../EmailIdentitySettings';

async function clickSend(to?: string) {
  render(<EmailIdentitySettings />);
  if (to) fireEvent.change(await screen.findByLabelText('Send the test email to'), { target: { value: to } });
  fireEvent.click(await screen.findByRole('button', { name: /send a test email/i }));
  return screen.findByTestId('test-email-result');
}

describe('Send a test email (#395)', () => {
  beforeEach(() => sendTestEmailApi.mockReset());

  it('sends to the admin by default and says where it went', async () => {
    sendTestEmailApi.mockResolvedValue({ configured: true, sent: true, to: 'admin@fracktal.in', fromAddress: 'support@fracktal.in', error: null });
    const result = await clickSend();
    expect(sendTestEmailApi).toHaveBeenCalledWith(undefined);
    expect(result).toHaveTextContent('Sent to admin@fracktal.in from support@fracktal.in');
  });

  it('sends to another address when one is typed', async () => {
    sendTestEmailApi.mockResolvedValue({ configured: true, sent: true, to: 'sales@fracktal.in', fromAddress: null, error: null });
    await clickSend('sales@fracktal.in');
    await waitFor(() => expect(sendTestEmailApi).toHaveBeenCalledWith('sales@fracktal.in'));
  });

  it('says email is not set up on the server', async () => {
    sendTestEmailApi.mockResolvedValue({ configured: false, sent: false, to: 'a@b.in', fromAddress: null, error: "Email isn't set up on this server yet (SMTP_HOST is not set), so nothing can be sent." });
    const result = await clickSend();
    expect(result).toHaveTextContent("Email isn't set up on this server yet");
    expect(result).toHaveTextContent('Ask whoever manages the server to add the SMTP settings.');
  });

  it('shows why sending failed', async () => {
    sendTestEmailApi.mockResolvedValue({ configured: true, sent: false, to: 'a@b.in', fromAddress: 'noreply@fracktal.in', error: 'SMTPAuthenticationError: (535, Authentication Credentials Invalid)' });
    const result = await clickSend();
    expect(result).toHaveTextContent("Couldn't send: SMTPAuthenticationError");
  });
});
