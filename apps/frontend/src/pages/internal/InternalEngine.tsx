import { useEffect, useMemo, useState } from 'react';
import { Gauge, Layers, Check, Loader2, Plus, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useAdminStore } from '@/store/adminStore';
import { useMaterialsQuery, useProcessesQuery, useInvalidateReferenceData } from '@/hooks/useReferenceData';
import { ENGINE_API_BASE, useEngineConfig } from '@/hooks/useEngineConfig';
import { PROCESS_FAMILIES } from '@/config/processFamilies';
import type { ProcessOption } from '@/types/internal';
import { extractErrorMessage } from '@/lib/api';
import { toast } from '@/hooks/use-toast';
import { ValueCell } from '@/components/internal/engine/EnginePrimitives';
import { FDM_ONLY_SETTING_KEYS } from '@/components/internal/engine/types';
import { SettingsTable } from '@/components/internal/engine/SettingsTable';
import { ProcessIdentityCard } from '@/components/internal/engine/ProcessIdentityCard';
import { ProcessParametersSection } from '@/components/internal/engine/ProcessParametersSection';
import { DfmRulesSection } from '@/components/internal/engine/DfmRulesSection';
import { PostProcessingChargesSection } from '@/components/internal/engine/PostProcessingChargesSection';
import { BacktestSection } from '@/components/internal/engine/BacktestSection';

export { ENGINE_API_BASE, ValueCell };

type TopTab = 'global' | string; // 'global' or a real Process.id

export default function InternalEngine() {
  // materials is read-only here (DFM rule material dropdown) — pure win,
  // migrated to useReferenceData.ts. processes is both displayed AND
  // mutated (add/rename/delete/re-family) throughout this file, so its
  // migration keeps the adminStore.ts mutations (the real network calls)
  // but reads from the react-query cache and calls invalidateProcesses()
  // after every mutation below, so the tab list/identity panel reflect the
  // write instead of the two sources drifting apart.
  const { data: processes = [] } = useProcessesQuery();
  const { data: materials = [] } = useMaterialsQuery();
  const { invalidateProcesses } = useInvalidateReferenceData();
  const addProcess = useAdminStore((s) => s.addProcess);
  const updateProcess = useAdminStore((s) => s.updateProcess);
  const deleteProcess = useAdminStore((s) => s.deleteProcess);

  const {
    settings,
    parameters,
    rules,
    charges,
    loading,
    loadError,
    saveSetting,
    saveParameterValue,
    createParameter,
    saveRuleThreshold,
    patchRule,
    createRule,
    saveChargeAmount,
    patchChargeActive,
    createCharge,
    runBacktest,
  } = useEngineConfig();

  const [tab, setTab] = useState<TopTab>('global');

  // Default to the first real process once processes have loaded, instead of
  // sitting on Global Settings forever if the tab was never touched.
  useEffect(() => {
    if (tab === 'global' && processes.length > 0) setTab(processes[0].id);
  }, [processes.length]); // eslint-disable-line react-hooks/exhaustive-deps

  const activeProcess: ProcessOption | undefined = useMemo(
    () => processes.find((p) => p.id === tab),
    [processes, tab],
  );

  const globalSettings = useMemo(
    () => settings.filter((s) => !FDM_ONLY_SETTING_KEYS.has(s.key)),
    [settings],
  );
  const fdmSettings = useMemo(
    () => settings.filter((s) => FDM_ONLY_SETTING_KEYS.has(s.key)),
    [settings],
  );

  // A row is visible under a process tab if it's global (family null),
  // family-wide for this process's family, or scoped to this exact process.
  // Deliberately excludes rows scoped to a DIFFERENT process in the same
  // family — those only show under their own tab. Mirrors config.py's
  // dfm_rules_for/process_params_for precedence (see Phase B).
  const paramsFor = (proc: ProcessOption) =>
    parameters.filter((p) => p.processFamily === proc.family && (p.processId == null || p.processId === proc.id));
  const rulesFor = (proc: ProcessOption) =>
    rules.filter((r) => (r.processFamily === proc.family || r.processFamily == null) && (r.processId == null || r.processId === proc.id));
  const chargesFor = (proc: ProcessOption) =>
    charges.filter((c) => (c.processFamily === proc.family || c.processFamily == null) && (c.processId == null || c.processId === proc.id));

  // ── Add-process form ───────────────────────────────────────────────────
  const [addingProcess, setAddingProcess] = useState(false);
  const [newProcess, setNewProcess] = useState({ name: '', family: PROCESS_FAMILIES[0].value, baseMultiplier: '1.0' });
  const [addProcessError, setAddProcessError] = useState<string | null>(null);
  const [addProcessSaving, setAddProcessSaving] = useState(false);

  const submitNewProcess = async () => {
    if (!newProcess.name.trim()) {
      setAddProcessError('Process name is required.');
      return;
    }
    setAddProcessSaving(true);
    setAddProcessError(null);
    let created: ProcessOption;
    try {
      created = await addProcess({
        name: newProcess.name.trim(),
        family: newProcess.family,
        baseMultiplier: parseFloat(newProcess.baseMultiplier) || 1.0,
        isActive: true,
      });
    } catch (err) {
      setAddProcessError(extractErrorMessage(err, 'Could not create process.'));
      return;
    } finally {
      setAddProcessSaving(false);
    }
    invalidateProcesses();
    setAddingProcess(false);
    setNewProcess({ name: '', family: PROCESS_FAMILIES[0].value, baseMultiplier: '1.0' });
    setTab(created.id);
  };

  const handleDeleteProcess = async (proc: ProcessOption) => {
    if (!confirm(`Delete process "${proc.name}"? This cannot be undone.`)) return;
    try {
      await deleteProcess(proc.id);
    } catch (err: any) {
      toast({
        title: 'Failed to delete process',
        description: extractErrorMessage(err, 'Could not delete the process.'),
        variant: 'destructive',
      });
      return;
    }
    invalidateProcesses();
    if (tab === proc.id) setTab('global');
  };

  // Family select + Active checkbox: the store rejects on a failed PATCH and
  // leaves the cached process untouched, so the controlled inputs snap back
  // to the saved value; this tells staff why (#583). The name/multiplier
  // cells don't use this: TextCell/ValueCell already catch and show an error.
  const toggleProcessField = async (id: string, updates: Pick<Partial<ProcessOption>, 'family' | 'isActive'>) => {
    try {
      await updateProcess(id, updates);
      invalidateProcesses();
    } catch (err: any) {
      toast({
        title: 'Failed to update process',
        description: extractErrorMessage(err, 'Could not save the process change.'),
        variant: 'destructive',
      });
    }
  };

  const topTabs: { id: TopTab; label: string; icon: any; inactive?: boolean }[] = [
    { id: 'global', label: 'Global Settings', icon: Gauge },
    ...processes.map((p) => ({ id: p.id, label: p.name, icon: Layers, inactive: !p.isActive })),
  ];

  return (
    <div className="space-y-6 animate-fade-in">
      <div>
        <h1 className="text-2xl font-bold text-foreground">Pricing engine</h1>
        <p className="text-muted-foreground text-sm mt-1">
          Every value here feeds the live quote calculation — changes apply to the next quote, no deploy needed.
          Pick a process to see everything that affects its price in one place, including the process's own
          identity (name, family, base multiplier); business rules that apply everywhere (margin, shipping,
          precision) live under Global Settings.
        </p>
      </div>

      {/* Tabs */}
      <div className="flex items-center gap-1 border-b border-border overflow-x-auto">
        {topTabs.map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id)}
            className={cn(
              'flex items-center gap-2 px-4 py-2.5 text-sm font-medium border-b-2 -mb-px transition-colors whitespace-nowrap',
              tab === t.id
                ? 'border-primary text-primary'
                : 'border-transparent text-muted-foreground hover:text-foreground',
              t.inactive && 'opacity-50',
            )}
          >
            <t.icon className="h-4 w-4" />
            {t.label}
          </button>
        ))}
        <button
          onClick={() => setAddingProcess(true)}
          title="Add a new process"
          className="flex items-center gap-1.5 px-3 py-2.5 text-sm font-medium text-primary hover:bg-muted/30 transition-colors whitespace-nowrap"
        >
          <Plus className="h-4 w-4" />
          Add Process
        </button>
      </div>

      {addingProcess && (
        <div className="card-industrial p-4 space-y-3 bg-muted/20">
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <input
              placeholder="Process name (e.g. SLA Standard)"
              value={newProcess.name}
              onChange={(e) => setNewProcess((p) => ({ ...p, name: e.target.value }))}
              className="input-field text-sm"
            />
            <select
              value={newProcess.family}
              onChange={(e) => setNewProcess((p) => ({ ...p, family: e.target.value }))}
              className="input-field text-sm"
            >
              {PROCESS_FAMILIES.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
            </select>
            <input
              placeholder="Base multiplier"
              type="number" step="0.1"
              value={newProcess.baseMultiplier}
              onChange={(e) => setNewProcess((p) => ({ ...p, baseMultiplier: e.target.value }))}
              className="input-field text-sm"
            />
          </div>
          {addProcessError && <p className="text-xs text-destructive">{addProcessError}</p>}
          <div className="flex gap-2">
            <button onClick={submitNewProcess} disabled={addProcessSaving} className="btn-primary text-sm py-1.5 px-3">
              {addProcessSaving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />}
              Create process
            </button>
            <button
              onClick={() => { setAddingProcess(false); setAddProcessError(null); }}
              className="btn-secondary text-sm py-1.5 px-3"
            >
              <X className="h-3.5 w-3.5" />
              Cancel
            </button>
          </div>
        </div>
      )}

      {loading && (
        <div className="flex items-center gap-2 text-muted-foreground py-12 justify-center">
          <Loader2 className="h-5 w-5 animate-spin" /> Loading engine configuration…
        </div>
      )}
      {loadError && (
        <div className="rounded-lg border border-destructive/40 bg-destructive/10 px-4 py-3 text-sm text-destructive">
          {loadError}
        </div>
      )}

      {!loading && tab === 'global' && (
        <SettingsTable
          title="Global settings"
          note="Applied identically to every process — margin, shipping, minimum price, and the precision multiplier."
          keyHeader="Setting"
          settings={globalSettings}
          onSaveSetting={saveSetting}
        />
      )}

      {!loading && tab !== 'global' && activeProcess && (
        <div className="space-y-6">
          <ProcessIdentityCard
            process={activeProcess}
            onRename={async (name) => {
              await updateProcess(activeProcess.id, { name });
              invalidateProcesses();
            }}
            onChangeMultiplier={async (v) => {
              await updateProcess(activeProcess.id, { baseMultiplier: v });
              invalidateProcesses();
            }}
            onToggleField={(updates) => toggleProcessField(activeProcess.id, updates)}
            onDelete={() => handleDeleteProcess(activeProcess)}
          />

          {activeProcess.family === 'fdm' ? (
            <SettingsTable
              title="Parameters"
              note="FDM prices from a real CuraEngine slice — time and mass are measured, not estimated. These are its only fixed fallbacks (used when a machine/material record is missing a value)."
              keyHeader="Parameter"
              settings={fdmSettings}
              onSaveSetting={saveSetting}
            />
          ) : (
            <ProcessParametersSection
              // Remount per process: an open Add form belongs to the process it was opened on.
              key={`params-${activeProcess.id}`}
              process={activeProcess}
              parameters={paramsFor(activeProcess)}
              onSaveValue={saveParameterValue}
              onCreateParameter={createParameter}
            />
          )}

          <DfmRulesSection
            // Remount per process: an open Add form belongs to the process it was opened on.
            key={`rules-${activeProcess.id}`}
            process={activeProcess}
            rules={rulesFor(activeProcess)}
            materials={materials}
            onSaveThreshold={saveRuleThreshold}
            onPatchRule={patchRule}
            onCreateRule={createRule}
          />

          <PostProcessingChargesSection
            // Remount per process: an open Add form belongs to the process it was opened on.
            key={`charges-${activeProcess.id}`}
            process={activeProcess}
            charges={chargesFor(activeProcess)}
            onSaveAmount={saveChargeAmount}
            onPatchActive={patchChargeActive}
            onCreateCharge={createCharge}
          />
        </div>
      )}

      <BacktestSection onRunBacktest={runBacktest} />
    </div>
  );
}
