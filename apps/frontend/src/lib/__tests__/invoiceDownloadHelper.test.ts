import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import axios from 'axios';
import { DEFAULT_API_TIMEOUT_MS, downloadOrderInvoice } from '../api';

vi.mock('axios', () => {
  const client = {
    get: vi.fn(),
    post: vi.fn(),
    patch: vi.fn(),
    delete: vi.fn(),
    interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } },
    defaults: { timeout: 200000 },
  };
  return {
    default: {
      ...client,
      create: vi.fn(() => client),
    },
  };
});

describe('downloadOrderInvoice helper', () => {
  let appendChildSpy: any;
  let removeChildSpy: any;
  let clickSpy: any;
  let createObjectURLSpy: any;
  let revokeObjectURLSpy: any;

  beforeEach(() => {
    vi.clearAllMocks();
    clickSpy = vi.fn();
    appendChildSpy = vi.spyOn(document.body, 'appendChild').mockImplementation((el: any) => {
      el.click = clickSpy;
      return el;
    });
    removeChildSpy = vi.spyOn(document.body, 'removeChild').mockImplementation((el: any) => el);
    createObjectURLSpy = vi.spyOn(window.URL, 'createObjectURL').mockReturnValue('blob:mock-url');
    revokeObjectURLSpy = vi.spyOn(window.URL, 'revokeObjectURL').mockImplementation(() => {});
  });

  afterEach(() => {
    appendChildSpy.mockRestore();
    removeChildSpy.mockRestore();
    createObjectURLSpy.mockRestore();
    revokeObjectURLSpy.mockRestore();
  });

  it('requests the invoice endpoint with blob responseType and auth headers', async () => {
    const fakeBlob = new Blob(['%PDF-1.4 mock content'], { type: 'application/pdf' });
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: fakeBlob,
      headers: {
        'content-disposition': 'attachment; filename="invoice-FW-1001.pdf"',
      },
    });

    await downloadOrderInvoice('order-123', 'FW-1001');

    expect(axios.get).toHaveBeenCalledWith(
      expect.stringContaining('/api/customers/orders/order-123/invoice'),
      expect.objectContaining({
        responseType: 'blob',
        headers: expect.any(Object),
        timeout: DEFAULT_API_TIMEOUT_MS,
      }),
    );
    expect(createObjectURLSpy).toHaveBeenCalledWith(expect.any(Blob));
    expect(clickSpy).toHaveBeenCalled();
    expect(revokeObjectURLSpy).toHaveBeenCalledWith('blob:mock-url');
  });

  it('uses filename from Content-Disposition header if available', async () => {
    const fakeBlob = new Blob(['%PDF-1.4 mock content'], { type: 'application/pdf' });
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: fakeBlob,
      headers: {
        'content-disposition': 'attachment; filename="custom-invoice-999.pdf"',
      },
    });

    await downloadOrderInvoice('order-123', 'FW-1001');

    expect(appendChildSpy).toHaveBeenCalled();
    const createdLink = appendChildSpy.mock.calls[0][0] as HTMLAnchorElement;
    expect(createdLink.download).toBe('custom-invoice-999.pdf');
  });

  it('falls back to order-summary-{fallbackOrderNumber}.pdf when no header is present', async () => {
    const fakeBlob = new Blob(['%PDF-1.4 mock content'], { type: 'application/pdf' });
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: fakeBlob,
      headers: {},
    });

    await downloadOrderInvoice('order-123', 'FW-2002');

    expect(appendChildSpy).toHaveBeenCalled();
    const createdLink = appendChildSpy.mock.calls[0][0] as HTMLAnchorElement;
    expect(createdLink.download).toBe('order-summary-FW-2002.pdf');
  });

  it('cleans up object URL even if DOM link trigger throws', async () => {
    const fakeBlob = new Blob(['%PDF-1.4 mock content'], { type: 'application/pdf' });
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: fakeBlob,
      headers: {},
    });
    clickSpy.mockImplementationOnce(() => {
      throw new Error('Click failed');
    });

    await expect(downloadOrderInvoice('order-123')).rejects.toThrow('Click failed');
    expect(revokeObjectURLSpy).toHaveBeenCalledWith('blob:mock-url');
  });

  it('parses JSON error response from blob when request fails', async () => {
    const errorJson = JSON.stringify({ detail: 'Order not found or permission denied' });
    const errorBlob = new Blob([errorJson], { type: 'application/json' });
    (errorBlob as any).text = async () => errorJson;

    const axiosError = {
      response: {
        status: 403,
        data: errorBlob,
      },
      message: 'Request failed with status code 403',
    };
    vi.mocked(axios.get).mockRejectedValueOnce(axiosError);

    await expect(downloadOrderInvoice('order-unauth')).rejects.toMatchObject({
      response: {
        data: {
          detail: 'Order not found or permission denied',
        },
      },
    });
  });

  it('rejects with a clear timeout message on ECONNABORTED (#625)', async () => {
    vi.mocked(axios.get).mockRejectedValueOnce({
      code: 'ECONNABORTED',
      message: 'timeout of 200000ms exceeded',
    });

    await expect(downloadOrderInvoice('order-timeout')).rejects.toThrow(
      'Order summary download timed out. Please try again.',
    );
  });
});
