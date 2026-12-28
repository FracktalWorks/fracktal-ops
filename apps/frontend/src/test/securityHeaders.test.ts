// Guards public/_headers, the Cloudflare Pages response-headers file that
// ships at the site root (Vite copies public/ into dist/ verbatim).
//
// Cloudflare Pages applies EVERY rule whose path matches a request, and joins
// a header set by two matching rules with a comma. So each security header
// must be set exactly once, under /*, or /assets/* responses would get a
// joined (and for CSP, a different) value.
import { describe, expect, it } from 'vitest';
// Vite's ?raw import reads the file as text, with no Node types needed.
import headersText from '../../public/_headers?raw';

/** Parse the _headers format: an unindented line is a path pattern, the
 * indented `Name: value` lines under it are that rule's headers. */
function parseHeaders(text: string): Map<string, Array<[string, string]>> {
  const rules = new Map<string, Array<[string, string]>>();
  let current: Array<[string, string]> | null = null;
  for (const raw of text.split(/\r?\n/)) {
    if (!raw.trim() || raw.trim().startsWith('#')) continue;
    if (!/^\s/.test(raw)) {
      current = [];
      rules.set(raw.trim(), current);
      continue;
    }
    if (!current) throw new Error(`header line before any path: ${raw}`);
    const idx = raw.indexOf(':');
    current.push([raw.slice(0, idx).trim().toLowerCase(), raw.slice(idx + 1).trim()]);
  }
  return rules;
}

const rules = parseHeaders(headersText);
const all = rules.get('/*') ?? [];
const get = (name: string) => all.filter(([n]) => n === name.toLowerCase()).map(([, v]) => v);

function directives(policy: string): Map<string, string[]> {
  const out = new Map<string, string[]>();
  for (const part of policy.split(';')) {
    const [name, ...values] = part.trim().split(/\s+/);
    if (name) out.set(name.toLowerCase(), values);
  }
  return out;
}

describe('public/_headers', () => {
  it('keeps the existing Cache-Control rules unchanged', () => {
    expect(get('cache-control')).toEqual(['public, max-age=0, must-revalidate']);
    expect(rules.get('/assets/*')).toEqual([['cache-control', 'public, max-age=31536000, immutable']]);
  });

  it('enforces the basic security headers for every path', () => {
    expect(get('x-content-type-options')).toEqual(['nosniff']);
    expect(get('x-frame-options')).toEqual(['DENY']);
    expect(get('referrer-policy')).toEqual(['strict-origin-when-cross-origin']);
    expect(get('strict-transport-security')).toEqual(['max-age=31536000; includeSubDomains']);
  });

  it('turns off camera, microphone and geolocation, and limits payment to self and Razorpay', () => {
    const [policy] = get('permissions-policy');
    expect(policy).toBeDefined();
    expect(policy).toContain('camera=()');
    expect(policy).toContain('microphone=()');
    expect(policy).toContain('geolocation=()');
    expect(policy).toMatch(/payment=\(self "https:\/\/checkout\.razorpay\.com" "https:\/\/api\.razorpay\.com"\)/);
  });

  it("enforces a CSP made only of frame-ancestors 'none'", () => {
    expect(get('content-security-policy')).toEqual(["frame-ancestors 'none'"]);
  });

  it('ships a full Content-Security-Policy-Report-Only policy', () => {
    const values = get('content-security-policy-report-only');
    expect(values).toHaveLength(1);
    const csp = directives(values[0]);
    expect(csp.get('default-src')).toEqual(["'self'"]);
    expect(csp.get('frame-ancestors')).toEqual(["'none'"]);
    expect(csp.get('object-src')).toEqual(["'none'"]);
    expect(csp.get('base-uri')).toEqual(["'self'"]);
    expect(csp.get('script-src')).toContain('https://checkout.razorpay.com');
    expect(csp.get('script-src')).not.toContain("'unsafe-inline'");
    expect(csp.get('script-src')).not.toContain("'unsafe-eval'");
    expect(csp.get('connect-src')).toContain('https://backend-317797157742.asia-south1.run.app');
    expect(csp.get('connect-src')).toContain('blob:');
    // drei's <Environment preset="city"> HDR: raw.githack.com 301-redirects to
    // raw.githubusercontent.com, and CSP checks every hop, so both must be
    // allowed or the viewer's lighting breaks once this policy is enforced.
    expect(csp.get('connect-src')).toContain('https://raw.githack.com');
    expect(csp.get('connect-src')).toContain('https://raw.githubusercontent.com');
    expect(csp.get('font-src')).toContain('https://fonts.gstatic.com');
    expect(csp.get('style-src')).toContain('https://fonts.googleapis.com');
  });

  it('sets each security header in one rule only, so Pages never joins two values', () => {
    for (const [path, headers] of rules) {
      if (path === '/*') continue;
      expect(headers.map(([n]) => n)).toEqual(['cache-control']);
    }
    const names = all.map(([n]) => n);
    expect(new Set(names).size).toBe(names.length);
  });

  it('keeps every line under the 2,000-character Pages limit', () => {
    for (const line of headersText.split(/\r?\n/)) {
      expect(line.length).toBeLessThan(2000);
    }
  });
});
