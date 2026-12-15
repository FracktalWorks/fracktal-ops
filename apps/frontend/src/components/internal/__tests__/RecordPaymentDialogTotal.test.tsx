import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { RecordPaymentDialog } from '../RecordPaymentDialog';

describe('RecordPaymentDialog total hint (#605)', () => {
  it('shows the order total in rupees with paise and Indian grouping', () => {
    render(<RecordPaymentDialog open orderNumber="FW-1" total={120000} onSubmit={vi.fn()} onClose={vi.fn()} />);
    expect(screen.getByText('Must be the order total, ₹1,20,000.00.')).toBeInTheDocument();
  });
});
