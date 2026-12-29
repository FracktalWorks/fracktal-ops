import { describe, it, expect, afterEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { AcceptQuoteDialog } from '../AcceptQuoteDialog';

// useOnlinePayments is stubbed in src/test/setup.ts from globalThis.__onlinePayments.
const renderDialog = () =>
  render(
    <AcceptQuoteDialog
      open
      onOpenChange={() => {}}
      shipping={40}
      pickupTotal={1000}
      deliveredTotal={1040}
      submitting={false}
      onConfirm={() => {}}
    />,
  );

describe('AcceptQuoteDialog payment wording', () => {
  afterEach(() => {
    delete (globalThis as any).__onlinePayments;
  });

  it('promises no payment step while online payment is off', () => {
    (globalThis as any).__onlinePayments = false;
    renderDialog();
    expect(screen.queryByText(/You pay on the next step/)).not.toBeInTheDocument();
    expect(screen.getByText(/Our team will then send you payment details/)).toBeInTheDocument();
  });

  it('says payment is the next step while online payment is on', () => {
    (globalThis as any).__onlinePayments = true;
    renderDialog();
    expect(screen.getByText(/You pay on the next step/)).toBeInTheDocument();
  });
});
