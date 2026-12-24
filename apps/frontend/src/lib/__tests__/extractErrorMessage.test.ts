import { describe, it, expect } from 'vitest';
import { extractErrorMessage } from '../api';

describe('extractErrorMessage', () => {
  it('returns a plain-string detail as-is (the normal HTTPException case)', () => {
    const err = { response: { data: { detail: 'Order not found' } } };
    expect(extractErrorMessage(err)).toBe('Order not found');
  });

  it('joins a Pydantic 422 validation-error array into a readable string instead of returning the raw objects', () => {
    // The exact shape that crashed the checkout flow live (React error
    // #31: "Objects are not valid as a React child (found: object with
    // keys {type, loc, msg, input})").
    const err = {
      response: {
        data: {
          detail: [
            { type: 'missing', loc: ['body', 'cart', 0, 'quoteLineId'], msg: 'Field required', input: {} },
          ],
        },
      },
    };
    const message = extractErrorMessage(err);
    expect(typeof message).toBe('string');
    expect(message).toBe('Field required');
  });

  it('joins multiple validation errors with a separator', () => {
    const err = {
      response: {
        data: {
          detail: [
            { type: 'missing', loc: ['body', 'email'], msg: 'Field required', input: {} },
            { type: 'string_type', loc: ['body', 'quantity'], msg: 'Input should be a valid integer', input: 'x' },
          ],
        },
      },
    };
    expect(extractErrorMessage(err)).toBe('Field required; Input should be a valid integer');
  });

  it('falls back to err.message when there is no response.data.detail at all', () => {
    const err = { message: 'This order changed. Refresh the page and try again.' };
    expect(extractErrorMessage(err)).toBe('This order changed. Refresh the page and try again.');
  });

  it('turns a network failure into a step the person can take', () => {
    expect(extractErrorMessage({ message: 'Network Error' })).toBe("We couldn't reach the server. Check your connection and try again.");
    expect(extractErrorMessage({ code: 'ERR_NETWORK', message: 'x' })).toBe("We couldn't reach the server. Check your connection and try again.");
    expect(extractErrorMessage(new TypeError('Failed to fetch'))).toBe("We couldn't reach the server. Check your connection and try again.");
  });

  it('never shows raw HTTP status text or a stringified object; the fallback is shown instead', () => {
    expect(extractErrorMessage({ message: 'Request failed with status code 500', response: { status: 500, data: {} } }, 'Please try again.')).toBe('Please try again.');
    expect(extractErrorMessage(new Error('HTTP 409'), 'Please try again.')).toBe('Please try again.');
    expect(extractErrorMessage(new Error('[object Object]'), 'Please try again.')).toBe('Please try again.');
  });

  it('falls back to the provided default when nothing usable is present', () => {
    const err = {};
    expect(extractErrorMessage(err, 'Custom fallback')).toBe('Custom fallback');
  });

  it('falls back rather than returning an empty-string detail', () => {
    const err = { response: { data: { detail: '' } } };
    expect(extractErrorMessage(err, 'Custom fallback')).toBe('Custom fallback');
  });

  it('returns a clear user-facing message for ECONNABORTED timeout errors', () => {
    const err = { code: 'ECONNABORTED', message: 'timeout of 25000ms exceeded' };
    expect(extractErrorMessage(err)).toBe('Request timed out, please retry');
  });

  it('returns a clear user-facing message for ETIMEDOUT errors', () => {
    const err = { code: 'ETIMEDOUT', message: 'connect ETIMEDOUT' };
    expect(extractErrorMessage(err)).toBe('Request timed out, please retry');
  });

  it('returns a clear user-facing message when error message contains timeout', () => {
    const err = { message: 'The request timed out while contacting slicer' };
    expect(extractErrorMessage(err)).toBe('Request timed out, please retry');
  });

  it('reads a structured detail message (#355) instead of the generic status-code text', () => {
    const err = {
      message: 'Request failed with status code 422',
      response: { status: 422, data: { detail: { code: 'DFM_TRIANGLE_LIMIT', message: 'This mesh specifies 309,223 triangles.', triangleCount: 309223 } } },
    };
    expect(extractErrorMessage(err)).toBe('This mesh specifies 309,223 triangles.');
  });
});
