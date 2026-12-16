import { useMemo, useState } from 'react';
import { History, Loader2, ArrowRight } from 'lucide-react';
import { PageHeader } from '@/components/shared/PageHeader';
import { useChangeHistoryQuery } from '@/hooks/useInternalData';
import { useMachinesQuery, useMaterialsQuery, useProcessesQuery } from '@/hooks/useReferenceData';
import { usePermissions } from '@/hooks/usePermissions';
import {
  AREAS,
  actionLabel,
  areaLabel,
  describeChange,
  formatValue,
  formatWhen,
  type AuditChange,
  type AuditEntry,
  type ChangeHistoryFilters,
} from '@/lib/changeHistory';

interface Row {
  key: string;
  entry: AuditEntry;
  change: AuditChange;
}

const ACTION_STYLES: Record<string, string> = {
  create: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300',
  update: 'bg-muted text-foreground',
  delete: 'bg-red-50 text-red-700 dark:bg-red-950 dark:text-red-300',
};

/**
 * Change history (#611): read-only list of every staff change to pricing,
 * machine and DFM settings, newest first. Internal staff and admins both
 * see it; app settings history is admin-only (the backend enforces that).
 */
export default function InternalChangeHistory() {
  const { isAdmin } = usePermissions();
  const [filters, setFilters] = useState<ChangeHistoryFilters>({});
  const badRange = Boolean(filters.fromDay && filters.toDay && filters.fromDay > filters.toDay);
  const { data, isLoading, isError, isFetchNextPageError, refetch, fetchNextPage, hasNextPage, isFetchingNextPage } =
    useChangeHistoryQuery(filters, !badRange);
  const { data: machines = [] } = useMachinesQuery();
  const { data: materials = [] } = useMaterialsQuery();
  const { data: processes = [] } = useProcessesQuery();

  // Machine rates (and a machine's process) are recorded by id.
  const names = useMemo(() => {
    const out: Record<string, string> = {};
    for (const list of [machines, materials, processes] as { id: string; name: string }[][]) {
      for (const r of list) out[r.id] = r.name;
    }
    return out;
  }, [machines, materials, processes]);

  const rows: Row[] = useMemo(
    () =>
      (data?.pages ?? []).flatMap((page) =>
        page.audit.flatMap((entry) =>
          entry.changes.map((change, i) => ({ key: `${entry.id}-${i}`, entry, change })),
        ),
      ),
    [data],
  );

  const areas = AREAS.filter((a) => isAdmin || !a.adminOnly);
  const filtered = Boolean(filters.scope || filters.fromDay || filters.toDay);

  const set = (patch: Partial<ChangeHistoryFilters>) =>
    setFilters((f) => {
      const next = { ...f, ...patch };
      (Object.keys(next) as (keyof ChangeHistoryFilters)[]).forEach((k) => {
        if (!next[k]) delete next[k];
      });
      return next;
    });

  return (
    <div className="space-y-6">
      <PageHeader
        icon={History}
        title="Change history"
        subtitle="Every change to pricing, machine and DFM settings: who made it, when, and what it was before."
      />

      <div className="card-industrial p-4 flex flex-wrap items-end gap-4" data-testid="change-history-filters">
        <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
          Area
          <select
            className="input-field text-sm min-w-[12rem]"
            value={filters.scope ?? ''}
            onChange={(e) => set({ scope: e.target.value })}
          >
            <option value="">All areas</option>
            {areas.map((a) => (
              <option key={a.scope} value={a.scope}>{a.label}</option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
          From
          <input
            type="date"
            className="input-field text-sm"
            value={filters.fromDay ?? ''}
            onChange={(e) => set({ fromDay: e.target.value })}
          />
        </label>
        <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
          To
          <input
            type="date"
            className="input-field text-sm"
            value={filters.toDay ?? ''}
            onChange={(e) => set({ toDay: e.target.value })}
          />
        </label>
        {filtered && (
          <button type="button" className="btn-secondary px-3 py-2 text-sm" onClick={() => setFilters({})}>
            Clear filters
          </button>
        )}
        <p className="text-xs text-muted-foreground ml-auto">Times are India time (IST).</p>
      </div>

      {badRange ? (
        <p className="card-industrial p-4 text-sm text-foreground" role="alert">
          The From date is after the To date. Pick a From date on or before the To date.
        </p>
      ) : isError && !isFetchNextPageError ? (
        <div className="card-industrial p-4 flex items-center justify-between gap-4" role="alert" data-testid="change-history-error">
          <p className="text-sm text-foreground">Couldn't load the change history.</p>
          <button type="button" className="btn-secondary px-3 py-1.5 text-sm" onClick={() => refetch()}>
            Retry
          </button>
        </div>
      ) : (
        <section className="card-industrial overflow-hidden" aria-label="Changes">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-muted/50 text-left text-xs uppercase tracking-wide text-muted-foreground">
                <tr>
                  <th scope="col" className="px-4 py-3 font-medium">When</th>
                  <th scope="col" className="px-4 py-3 font-medium">Who</th>
                  <th scope="col" className="px-4 py-3 font-medium">Area</th>
                  <th scope="col" className="px-4 py-3 font-medium">What changed</th>
                  <th scope="col" className="px-4 py-3 font-medium">Before → After</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {rows.map(({ key, entry, change }) => {
                  const { item, field, rawField } = describeChange(change, entry.action, names);
                  return (
                    <tr key={key} data-testid="change-row" className="align-top">
                      <td className="px-4 py-3 whitespace-nowrap tabular-nums text-muted-foreground">
                        {formatWhen(entry.createdAt)}
                      </td>
                      <td className="px-4 py-3">
                        <div className="text-foreground">{entry.user?.name || 'Unknown'}</div>
                        {entry.user?.email && <div className="text-xs text-muted-foreground">{entry.user.email}</div>}
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap">{areaLabel(change.scope)}</td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap items-center gap-2">
                          <span
                            className={`inline-block rounded-md px-1.5 py-0.5 text-xs font-medium ${ACTION_STYLES[entry.action] ?? ACTION_STYLES.update}`}
                          >
                            {actionLabel(entry.action)}
                          </span>
                          <span className="font-medium text-foreground">{item}</span>
                        </div>
                        {field && <div className="text-xs text-muted-foreground mt-0.5">{field}</div>}
                      </td>
                      <td className="px-4 py-3 font-mono text-xs">
                        <span className="text-muted-foreground">{formatValue(change.oldValue, names, rawField)}</span>
                        <ArrowRight className="inline h-3 w-3 mx-1.5 text-muted-foreground" aria-label="changed to" />
                        <span className="text-foreground">{formatValue(change.newValue, names, rawField)}</span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {isLoading && (
            <p className="p-6 text-center text-sm text-muted-foreground flex items-center justify-center gap-2">
              <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> Loading change history…
            </p>
          )}
          {!isLoading && rows.length === 0 && !hasNextPage && (
            <p className="p-6 text-center text-sm text-muted-foreground" data-testid="change-history-empty">
              {filtered ? 'No changes match these filters.' : 'No changes have been recorded yet.'}
            </p>
          )}
          {!isLoading && rows.length === 0 && hasNextPage && (
            <p className="p-4 text-center text-sm text-muted-foreground">
              No matches among the most recent changes searched. Load more to keep looking.
            </p>
          )}
          {isFetchNextPageError && (
            <div className="p-3 border-t border-border flex items-center justify-center gap-3" role="alert" data-testid="change-history-more-error">
              <p className="text-sm text-foreground">Couldn't load older changes.</p>
              <button type="button" className="btn-secondary px-3 py-1.5 text-sm" onClick={() => fetchNextPage()}>
                Try again
              </button>
            </div>
          )}
          {hasNextPage && !isFetchNextPageError && (
            <div className="p-3 border-t border-border flex justify-center">
              <button
                type="button"
                className="btn-secondary px-4 py-2 text-sm inline-flex items-center gap-2"
                onClick={() => fetchNextPage()}
                disabled={isFetchingNextPage}
              >
                {isFetchingNextPage && <Loader2 className="h-4 w-4 animate-spin" aria-hidden />}
                {isFetchingNextPage ? 'Loading…' : 'Load more'}
              </button>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
