import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { StatusBadge } from '../StatusBadge';

// Statuses missing from the registry used to fall back to its first entry,
// so a paid order's header read "Awaiting checkout" (2026-10-24).
describe('StatusBadge', () => {
  it.each([
    ['paid', 'Paid'],
    ['pending_payment', 'Awaiting payment'],
    ['cancelled', 'Cancelled'],
    ['refunded', 'Refunded'],
    ['model_confirmed', 'Awaiting checkout'],
  ])('labels an order in %s as "%s"', (status, label) => {
    render(<StatusBadge domain="order" status={status} />);
    expect(screen.getByText(label)).toBeInTheDocument();
  });

  it('shows an unlisted status as itself, never as another status', () => {
    render(<StatusBadge domain="order" status="on_hold" />);
    expect(screen.getByText('On hold')).toBeInTheDocument();
    expect(screen.queryByText('Awaiting checkout')).not.toBeInTheDocument();
  });
});
