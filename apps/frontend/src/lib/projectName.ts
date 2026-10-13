/**
 * The name shown for a customer project, to customers and staff alike.
 * Mirrors apps/backend/app/services/project_names.py -- keep both in step.
 *
 * - A name the customer typed is shown as-is.
 * - An auto name ("Project", "Project 7", empty) is shown from the content:
 *   "<first part> + <n> parts · <day Mon>", e.g. "Bracket + 3 parts · 13 Oct".
 *   First part = alphabetically first file name without its extension; the day
 *   is the project's creation day in India time. It never renumbers.
 */

const AUTO_NAME = /^\s*project\s*\d*\s*$/i;
const STORAGE_HASH = /^[0-9a-f]{64}$/i;

export function isAutoProjectName(name: string | null | undefined): boolean {
  return !(name || '').trim() || AUTO_NAME.test(name || '');
}

export function partLabel(fileName: string | null | undefined): string {
  const base = (fileName || '').replace(/\\/g, '/').split('/').pop()!.trim();
  const dot = base.lastIndexOf('.');
  const stem = dot > 0 ? base.slice(0, dot) : base;
  return !stem || STORAGE_HASH.test(stem) ? 'Part' : stem;
}

function day(createdAt: string | Date | null | undefined): string | null {
  if (!createdAt) return null;
  const d = new Date(createdAt);
  if (Number.isNaN(d.getTime())) return null;
  return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'Asia/Kolkata' });
}

export function projectDisplayName(
  name: string | null | undefined,
  fileNames: Array<string | null | undefined>,
  createdAt: string | Date | null | undefined,
): string {
  if (!isAutoProjectName(name)) return (name || '').trim();
  const names = fileNames.filter((n): n is string => Boolean(n));
  let label = 'Untitled project';
  if (names.length) {
    const first = names.map(partLabel).sort((a, b) => a.toLowerCase().localeCompare(b.toLowerCase()))[0];
    const others = names.length - 1;
    label = others ? `${first} + ${others} part${others === 1 ? '' : 's'}` : first;
  }
  const d = day(createdAt);
  return d ? `${label} · ${d}` : label;
}
