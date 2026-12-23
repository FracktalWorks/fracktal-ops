import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { RecordPaymentDialog } from '../RecordPaymentDialog';

describe('RecordPaymentDialog total hint (#605) and precision (#621)', () => {
  it('shows the order total in rupees with paise and Indian grouping', () => {
    render(<RecordPaymentDialog open orderNumber="FW-1" total={120000} onSubmit={vi.fn()} onClose={vi.fn()} />);
    expect(screen.getByText('Must be the order total, ₹1,20,000.00.')).toBeInTheDocument();
  });

  it('normalizes noisy float total to 2 decimal places, submits normalized number, and updates when reopened or total changes', async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    const { rerender } = render(
      <RecordPaymentDialog open orderNumber="FW-2" total={327.8800048828125} onSubmit={onSubmit} onClose={vi.fn()} />
    );

    const amountInput = screen.getByTestId('payment-amount') as HTMLInputElement;
    expect(amountInput.value).toBe('327.88');

    await user.type(screen.getByTestId('payment-reference'), 'UTR-12345');
    await user.click(screen.getByRole('button', { name: 'Record payment' }));
    expect(onSubmit).toHaveBeenCalledWith({
      method: 'bank_transfer',
      reference: 'UTR-12345',
      amount: 327.88,
    });

    // Closing and reopening with a different total updates the amount input
    rerender(
      <RecordPaymentDialog open={false} orderNumber="FW-2" total={327.8800048828125} onSubmit={onSubmit} onClose={vi.fn()} />
    );
    rerender(
      <RecordPaymentDialog open orderNumber="FW-2" total={450.5} onSubmit={onSubmit} onClose={vi.fn()} />
    );
    expect((screen.getByTestId('payment-amount') as HTMLInputElement).value).toBe('450.50');
  });
});
