import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const mockSendQuote = vi.fn();
const mockInvalidateQuote = vi.fn();
const mockInvalidateQuotes = vi.fn();
const mockInvalidateOrder = vi.fn();
const mockInvalidateOrders = vi.fn();
let mockQuoteData: any = null;

vi.mock('@/lib/api', () => ({
  sendQuote: (...args: any[]) => mockSendQuote(...args),
}));

vi.mock('@/hooks/useInternalData', () => ({
  useQuoteDetailQuery: () => ({ data: mockQuoteData, isLoading: false, error: null }),
  useInvalidateInternalData: () => ({
    invalidateQuote: mockInvalidateQuote,
    invalidateQuotes: mockInvalidateQuotes,
    invalidateOrder: mockInvalidateOrder,
    invalidateOrders: mockInvalidateOrders,
  }),
}));

import InternalQuoteDetail from '../InternalQuoteDetail';

const renderPage = () =>
  render(
    <MemoryRouter initialEntries={['/dashboard/quotes/q-1']}>
      <Routes>
        <Route path="/dashboard/quotes/:id" element={<InternalQuoteDetail />} />
      </Routes>
    </MemoryRouter>
  );

describe('InternalQuoteDetail Send to Customer (#539)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(window, 'alert').mockImplementation(() => {});
  });

  it('sends order-backed quote and invalidates both quote and order queries', async () => {
    mockQuoteData = {
      id: 'q-1',
      quoteGroupId: 'grp-1',
      status: 'draft',
      createdAt: '2026-12-01T00:00:00Z',
      statusUpdatedAt: null,
      calculatedPrice: 200,
      taxAmount: 36,
      shippingPrice: 40,
      quantity: 1,
      supportType: 'tree',
      customer: { name: 'Asha', email: 'asha@example.com' },
      order: { id: 'ord-1', orderNumber: 'ORD-001' },
      material: { name: 'PLA' },
      process: { name: 'FDM' },
      machine: { name: 'F1' },
    };
    mockSendQuote.mockResolvedValue({ id: 'q-1', status: 'sent', emailSent: true });

    renderPage();
    const mailLink = screen.getByRole('link', { name: 'asha@example.com' });
    expect(mailLink).toHaveAttribute('href', 'mailto:asha@example.com');
    const btn = screen.getByRole('button', { name: /send order quote to customer/i });
    expect(btn).toBeEnabled();
    fireEvent.click(btn);

    await waitFor(() => {
      expect(mockSendQuote).toHaveBeenCalledWith('q-1');
      expect(mockInvalidateQuote).toHaveBeenCalledWith('q-1');
      expect(mockInvalidateQuotes).toHaveBeenCalled();
      expect(mockInvalidateOrder).toHaveBeenCalledWith('ord-1');
      expect(mockInvalidateOrders).toHaveBeenCalled();
    });
  });

  it('keeps standalone quote button label and does not invalidate order queries', async () => {
    mockQuoteData = {
      id: 'q-2',
      quoteGroupId: null,
      status: 'draft',
      createdAt: '2026-12-01T00:00:00Z',
      statusUpdatedAt: null,
      calculatedPrice: 100,
      taxAmount: 18,
      shippingPrice: 0,
      quantity: 1,
      supportType: 'tree',
      customer: { name: 'Asha', email: 'asha@example.com' },
      order: null,
      material: { name: 'PLA' },
      process: { name: 'FDM' },
      machine: { name: 'F1' },
    };
    mockSendQuote.mockResolvedValue({ id: 'q-2', status: 'sent', emailSent: true });

    renderPage();
    const btn = screen.getByRole('button', { name: /^send to customer$/i });
    fireEvent.click(btn);

    await waitFor(() => {
      expect(mockSendQuote).toHaveBeenCalledWith('q-2');
      expect(mockInvalidateQuote).toHaveBeenCalledWith('q-2');
      expect(mockInvalidateQuotes).toHaveBeenCalled();
      expect(mockInvalidateOrder).not.toHaveBeenCalled();
      expect(mockInvalidateOrders).not.toHaveBeenCalled();
    });
  });

  it('surfaces backend error detail in alert when sendQuote fails', async () => {
    mockQuoteData = {
      id: 'q-3',
      quoteGroupId: null,
      status: 'draft',
      createdAt: '2026-12-01T00:00:00Z',
      statusUpdatedAt: null,
      calculatedPrice: 100,
      taxAmount: 18,
      shippingPrice: 0,
      quantity: 1,
      supportType: 'tree',
      customer: { name: 'Asha', email: 'asha@example.com' },
      order: { id: 'ord-2', orderNumber: 'ORD-002' },
      material: null,
      process: null,
      machine: null,
    };
    mockSendQuote.mockRejectedValue({
      response: { data: { detail: 'This quote line item belongs to a multi-part order without a quote group.' } },
      message: 'Request failed with status code 400',
    });

    renderPage();
    fireEvent.click(screen.getByRole('button', { name: /send order quote to customer/i }));

    await waitFor(() => {
      expect(window.alert).toHaveBeenCalledWith(
        'Failed to send quote: This quote line item belongs to a multi-part order without a quote group.'
      );
    });
  });

  it('renders "-" without mailto link and disables Send when customer is null', () => {
    mockQuoteData = {
      id: 'q-4',
      quoteGroupId: null,
      status: 'draft',
      createdAt: '2026-12-01T00:00:00Z',
      statusUpdatedAt: null,
      calculatedPrice: 100,
      taxAmount: 18,
      shippingPrice: 0,
      quantity: 1,
      supportType: 'tree',
      customer: null,
      order: null,
      project: null,
      material: null,
      process: null,
      machine: null,
    };

    renderPage();
    expect(screen.queryByRole('link', { name: /@/i })).not.toBeInTheDocument();
    expect(document.querySelector('a[href^="mailto:"]')).toBeNull();
    expect(within(screen.getByText('Email').closest('div')!).getByText('-')).toBeInTheDocument();
    const btn = screen.getByRole('button', { name: /^send to customer$/i });
    expect(btn).toBeDisabled();
    expect(btn).toHaveAttribute('title', 'Cannot send: this quote has no customer email');
    fireEvent.click(btn);
    expect(mockSendQuote).not.toHaveBeenCalled();
  });

  it.each([undefined, null, '   '])('renders "-" without mailto link and disables Send when customer.email is %s', (badEmail) => {
    mockQuoteData = {
      id: 'q-5',
      quoteGroupId: null,
      status: 'draft',
      createdAt: '2026-12-01T00:00:00Z',
      statusUpdatedAt: null,
      calculatedPrice: 100,
      taxAmount: 18,
      shippingPrice: 0,
      quantity: 1,
      supportType: 'tree',
      customer: { name: 'Asha', email: badEmail },
      order: null,
      project: null,
      material: null,
      process: null,
      machine: null,
    };

    renderPage();
    expect(document.querySelector('a[href^="mailto:"]')).toBeNull();
    expect(within(screen.getByText('Email').closest('div')!).getByText('-')).toBeInTheDocument();
    const btn = screen.getByRole('button', { name: /^send to customer$/i });
    expect(btn).toBeDisabled();
    fireEvent.click(btn);
    expect(mockSendQuote).not.toHaveBeenCalled();
  });

  it('displays fallback email and keeps Send enabled for linked order contactEmail, project customerEmail, or groupRecipientEmail', async () => {
    mockQuoteData = {
      id: 'q-6',
      quoteGroupId: 'grp-6',
      status: 'draft',
      createdAt: '2026-12-01T00:00:00Z',
      statusUpdatedAt: null,
      calculatedPrice: 100,
      taxAmount: 18,
      shippingPrice: 0,
      quantity: 1,
      supportType: 'tree',
      customer: null,
      order: { id: 'ord-6', orderNumber: 'ORD-006', contactEmail: 'order-contact@example.com' },
      project: null,
      material: null,
      process: null,
      machine: null,
    };
    mockSendQuote.mockResolvedValue({ id: 'q-6', status: 'sent', emailSent: true });

    const { unmount } = renderPage();
    expect(screen.getByRole('link', { name: 'order-contact@example.com' })).toHaveAttribute(
      'href',
      'mailto:order-contact@example.com',
    );
    const orderBtn = screen.getByRole('button', { name: /send order quote to customer/i });
    expect(orderBtn).toBeEnabled();
    fireEvent.click(orderBtn);
    await waitFor(() => expect(mockSendQuote).toHaveBeenCalledWith('q-6'));
    unmount();

    mockQuoteData = {
      id: 'q-7',
      quoteGroupId: null,
      status: 'draft',
      createdAt: '2026-12-01T00:00:00Z',
      statusUpdatedAt: null,
      calculatedPrice: 100,
      taxAmount: 18,
      shippingPrice: 0,
      quantity: 1,
      supportType: 'tree',
      customer: { name: 'Asha', email: '   ' },
      order: null,
      project: { id: 'proj-7', name: 'P7', customerEmail: 'project@example.com' },
      material: null,
      process: null,
      machine: null,
    };
    mockSendQuote.mockResolvedValue({ id: 'q-7', status: 'sent', emailSent: true });

    const { unmount: unmountProj } = renderPage();
    expect(screen.getByRole('link', { name: 'project@example.com' })).toHaveAttribute(
      'href',
      'mailto:project@example.com',
    );
    const projBtn = screen.getByRole('button', { name: /^send to customer$/i });
    expect(projBtn).toBeEnabled();
    fireEvent.click(projBtn);
    await waitFor(() => expect(mockSendQuote).toHaveBeenCalledWith('q-7'));
    unmountProj();

    mockQuoteData = {
      id: 'q-7b',
      quoteGroupId: 'grp-7b',
      status: 'draft',
      createdAt: '2026-12-01T00:00:00Z',
      statusUpdatedAt: null,
      calculatedPrice: 100,
      taxAmount: 18,
      shippingPrice: 0,
      quantity: 1,
      supportType: 'tree',
      customer: null,
      order: null,
      project: null,
      groupRecipientEmail: 'group@example.com',
      material: null,
      process: null,
      machine: null,
    };
    mockSendQuote.mockResolvedValue({ id: 'q-7b', status: 'sent', emailSent: true });

    renderPage();
    expect(screen.getByRole('link', { name: 'group@example.com' })).toHaveAttribute(
      'href',
      'mailto:group@example.com',
    );
    const groupBtn = screen.getByRole('button', { name: /^send to customer$/i });
    expect(groupBtn).toBeEnabled();
    fireEvent.click(groupBtn);
    await waitFor(() => expect(mockSendQuote).toHaveBeenCalledWith('q-7b'));
  });

  it('warns when API responds with emailSent: false', async () => {
    mockQuoteData = {
      id: 'q-8',
      quoteGroupId: null,
      status: 'draft',
      createdAt: '2026-12-01T00:00:00Z',
      statusUpdatedAt: null,
      calculatedPrice: 100,
      taxAmount: 18,
      shippingPrice: 0,
      quantity: 1,
      supportType: 'tree',
      customer: { name: 'Asha', email: 'asha@example.com' },
      order: null,
      material: null,
      process: null,
      machine: null,
    };
    mockSendQuote.mockResolvedValue({ id: 'q-8', status: 'sent', emailSent: false, recipientEmail: null });

    renderPage();
    fireEvent.click(screen.getByRole('button', { name: /^send to customer$/i }));

    await waitFor(() => {
      expect(window.alert).toHaveBeenCalledWith(
        'Marked sent, but this quote has no customer email on file — nothing was actually emailed. Set a customer and resend.'
      );
    });
  });
});

