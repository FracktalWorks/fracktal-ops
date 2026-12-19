/**
 * Where to go after logging in or signing up, from a `?next=` query value.
 * Only a path on this site: `//evil.example` or `https://…` would turn the
 * login page into a redirect to anywhere.
 */
export function safeNextPath(raw: string | null | undefined, fallback = '/'): string {
  if (!raw || !raw.startsWith('/') || raw.startsWith('//') || raw.startsWith('/\\')) return fallback;
  return raw;
}

/** The login page that comes back to `path` afterwards. */
export function loginThenReturnTo(path: string): string {
  return `/login?next=${encodeURIComponent(path)}`;
}
