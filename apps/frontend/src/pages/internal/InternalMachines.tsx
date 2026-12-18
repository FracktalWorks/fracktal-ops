import { useState } from 'react';
import { useAdminStore } from '@/store/adminStore';
import { useMachinesQuery, useProcessesQuery, useInvalidateReferenceData } from '@/hooks/useReferenceData';
import { Plus, Pencil, Trash2, Printer, Check, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog';
import { PageHeader } from '@/components/shared/PageHeader';
import { DataTable, type DataTableColumn } from '@/components/shared/DataTable';
import { PROCESS_FAMILIES, processFamilyLabel } from '@/config/processFamilies';
import type { MachineOption } from '@/types/internal';
import { toast } from '@/hooks/use-toast';
import { extractErrorMessage } from '@/lib/api';

// The real, vendored apps/slicer-service/resources/profiles/*/Definition/
// printer ids (confirmed against the actual files on disk, not recalled
// from a proposal doc) — a dropdown, not free text, so this can't silently
// drift out of sync with what the slicer service actually has.
const SLICER_PRINTER_IDS = [
  'julia_200', 'julia_250', 'julia_advanced', 'julia_extended',
  'julia_intermediate', 'julia_plus', 'julia_pro_dual', 'julia_pro_single',
  'dragon_400', 'dragon_500', 'dragon_700',
  'twin_dragon_300', 'twin_dragon_400', 'twin_dragon_600', 'twin_dragon_600x300',
  'volterra_300_alf', 'volterra_dual',
  'snowflake',
];

export default function InternalMachines() {
  // Reads migrated to useReferenceData.ts's react-query hooks (was
  // adminStore.ts's own independent fetch); mutations stay on adminStore.ts
  // (the real POST/PATCH/DELETE calls), followed by invalidateMachines() so
  // this query's cache picks up the change instead of going stale for 5min.
  const { data: machines = [] } = useMachinesQuery();
  const { data: processes = [] } = useProcessesQuery();
  const { invalidateMachines } = useInvalidateReferenceData();
  const { addMachine, updateMachine, deleteMachine } = useAdminStore();
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [modalMode, setModalMode] = useState<'add' | 'edit'>('add');
  const [selectedMachine, setSelectedMachine] = useState<MachineOption | null>(null);

  // Form states
  const [name, setName] = useState('');
  const [model, setModel] = useState('');
  const [buildVolumeX, setBuildVolumeX] = useState('');
  const [buildVolumeY, setBuildVolumeY] = useState('');
  const [buildVolumeZ, setBuildVolumeZ] = useState('');
  const [nozzleDiameter, setNozzleDiameter] = useState('');
  const [costPerHour, setCostPerHour] = useState('');
  const [family, setFamily] = useState(PROCESS_FAMILIES[0].value);
  const [processId, setProcessId] = useState('');
  const [isAvailable, setIsAvailable] = useState(true);
  // Links this row to a real apps/slicer-service printer definition —
  // without it, every slice for this machine silently falls back to
  // julia_250's definition regardless of which machine was actually
  // selected. A dropdown of known real ids, not free text, so this can't
  // silently drift out of sync with what the slicer service actually has.
  const [slicerPrinterId, setSlicerPrinterId] = useState('');
  const [heatedChamber, setHeatedChamber] = useState(false);
  const [maxNozzleTempC, setMaxNozzleTempC] = useState('');

  // Only processes matching the selected family are valid — mirrors the
  // backend's own 400 check (process.family must equal machine.family).
  const processesForFamily = processes.filter((p) => p.family === family);

  const openAddModal = () => {
    setName('');
    setModel('');
    setBuildVolumeX('200');
    setBuildVolumeY('200');
    setBuildVolumeZ('200');
    setNozzleDiameter('0.4');
    setCostPerHour('150');
    setFamily(PROCESS_FAMILIES[0].value);
    setProcessId(processes.find((p) => p.family === PROCESS_FAMILIES[0].value)?.id ?? '');
    setIsAvailable(true);
    setSlicerPrinterId('');
    setHeatedChamber(false);
    setMaxNozzleTempC('');
    setModalMode('add');
    setIsModalOpen(true);
  };

  const openEditModal = (machine: MachineOption) => {
    setSelectedMachine(machine);
    setName(machine.name);
    setModel(machine.model);
    setBuildVolumeX(machine.buildVolume[0].toString());
    setBuildVolumeY(machine.buildVolume[1].toString());
    setBuildVolumeZ(machine.buildVolume[2].toString());
    setNozzleDiameter(machine.nozzleDiameter.toString());
    setCostPerHour(machine.costPerHour.toString());
    setFamily(machine.family);
    setProcessId(machine.processId ?? '');
    setIsAvailable(machine.isAvailable);
    setSlicerPrinterId(machine.slicerPrinterId ?? '');
    setHeatedChamber(machine.heatedChamber ?? false);
    setMaxNozzleTempC(machine.maxNozzleTempC?.toString() ?? '');
    setModalMode('edit');
    setIsModalOpen(true);
  };

  const handleFamilyChange = (nextFamily: string) => {
    setFamily(nextFamily);
    // Reset processId if it no longer belongs to the newly selected family.
    const stillValid = processes.some((p) => p.id === processId && p.family === nextFamily);
    if (!stillValid) {
      setProcessId(processes.find((p) => p.family === nextFamily)?.id ?? '');
    }
  };

  const handleSave = async () => {
    const machineData = {
      name,
      model,
      buildVolume: [
        parseFloat(buildVolumeX) || 0,
        parseFloat(buildVolumeY) || 0,
        parseFloat(buildVolumeZ) || 0,
      ] as [number, number, number],
      nozzleDiameter: parseFloat(nozzleDiameter) || 0.4,
      costPerHour: parseFloat(costPerHour) || 0,
      family,
      processId,
      isAvailable,
      slicerPrinterId: slicerPrinterId || undefined,
      heatedChamber,
      maxNozzleTempC: maxNozzleTempC ? parseFloat(maxNozzleTempC) : undefined,
    };

    try {
      if (modalMode === 'add') {
        await addMachine({
          id: crypto.randomUUID(),
          ...machineData,
        });
      } else if (selectedMachine) {
        await updateMachine(selectedMachine.id, machineData);
      }
      invalidateMachines();
      setIsModalOpen(false);
    } catch (err) {
      toast({
        title: modalMode === 'add' ? 'Cannot add machine' : 'Cannot update machine',
        description: extractErrorMessage(err, 'Failed to save machine.'),
        variant: 'destructive',
      });
    }
  };

  const handleDelete = async (id: string) => {
    if (confirm("Are you sure you want to delete this machine?")) {
      try {
        await deleteMachine(id);
        invalidateMachines();
      } catch (err) {
        toast({
          title: 'Cannot delete machine',
          description: extractErrorMessage(err, 'An unexpected error occurred while deleting the machine.'),
          variant: 'destructive',
        });
      }
    }
  };

  const columns: DataTableColumn<MachineOption>[] = [
    {
      key: 'machine',
      header: 'Machine',
      render: (machine) => (
        <>
          <p className="font-medium text-foreground">{machine.name}</p>
          <p className="text-xs text-muted-foreground">{machine.model}</p>
        </>
      ),
    },
    {
      key: 'buildVolume',
      header: 'Build Volume',
      render: (machine) => <span className="font-mono text-sm text-foreground">{machine.buildVolume.join(' × ')} mm</span>,
    },
    {
      key: 'nozzle',
      header: 'Nozzle',
      render: (machine) => <span className="font-mono text-foreground">{machine.nozzleDiameter}mm</span>,
    },
    {
      key: 'family',
      header: 'Process',
      render: (machine) => (
        <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold uppercase tracking-wider bg-primary/10 text-primary">
          {processFamilyLabel(machine.family)}
        </span>
      ),
    },
    {
      key: 'cost',
      header: 'Cost/Hour',
      render: (machine) => <span className="font-mono text-foreground">₹{machine.costPerHour}</span>,
    },
    {
      key: 'status',
      header: 'Status',
      render: (machine) => (
        <span
          className={cn(
            'inline-flex items-center gap-1 px-2 py-1 rounded-full text-xs font-medium',
            machine.isAvailable ? 'bg-success/10 text-success' : 'bg-muted text-muted-foreground'
          )}
        >
          {machine.isAvailable ? (
            <>
              <Check className="h-3 w-3" />
              Available
            </>
          ) : (
            <>
              <X className="h-3 w-3" />
              Unavailable
            </>
          )}
        </span>
      ),
    },
    {
      key: 'actions',
      header: 'Actions',
      align: 'right',
      render: (machine) => (
        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={() => openEditModal(machine)}
            className="p-2 rounded hover:bg-muted transition-colors"
            title={`Edit ${machine.name}`}
            aria-label={`Edit ${machine.name}`}
          >
            <Pencil className="h-4 w-4 text-muted-foreground" />
          </button>
          <button
            type="button"
            onClick={() => handleDelete(machine.id)}
            className="p-2 rounded hover:bg-destructive/10 transition-colors"
            title={`Delete ${machine.name}`}
            aria-label={`Delete ${machine.name}`}
          >
            <Trash2 className="h-4 w-4 text-destructive" />
          </button>
        </div>
      ),
    },
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        icon={Printer}
        title="Machines"
        subtitle="Manage machine fleet and availability"
        actions={
          <button onClick={openAddModal} className="btn-primary">
            <Plus className="h-4 w-4" />
            Add Machine
          </button>
        }
      />

      <DataTable columns={columns} data={machines} getRowKey={(m) => m.id} emptyMessage="No machines yet." />

      <Dialog open={isModalOpen} onOpenChange={setIsModalOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>{modalMode === 'add' ? 'Add Machine' : 'Edit Machine'}</DialogTitle>
          </DialogHeader>
          <div className="space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label htmlFor="machine-name" className="text-sm font-medium text-foreground">Machine Name</label>
                  <input
                    id="machine-name"
                    name="name"
                    type="text"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    className="input-field mt-1 w-full"
                    placeholder="e.g. Julia Pro"
                  />
                </div>
                <div>
                  <label htmlFor="machine-model" className="text-sm font-medium text-foreground">Printer model</label>
                  <input
                    id="machine-model"
                    name="model"
                    type="text"
                    value={model}
                    onChange={(e) => setModel(e.target.value)}
                    className="input-field mt-1 w-full"
                    placeholder="e.g. Fracktal Julia Pro"
                  />
                </div>
              </div>
              <div>
                <label className="text-sm font-medium text-foreground">Build Volume (X × Y × Z mm)</label>
                <div className="grid grid-cols-3 gap-2 mt-1">
                  <input
                    type="number"
                    value={buildVolumeX}
                    onChange={(e) => setBuildVolumeX(e.target.value)}
                    className="input-field w-full text-center"
                    placeholder="X"
                    aria-label="Build volume X (mm)"
                    name="buildVolumeX"
                  />
                  <input
                    type="number"
                    value={buildVolumeY}
                    onChange={(e) => setBuildVolumeY(e.target.value)}
                    className="input-field w-full text-center"
                    placeholder="Y"
                    aria-label="Build volume Y (mm)"
                    name="buildVolumeY"
                  />
                  <input
                    type="number"
                    value={buildVolumeZ}
                    onChange={(e) => setBuildVolumeZ(e.target.value)}
                    className="input-field w-full text-center"
                    placeholder="Z"
                    aria-label="Build volume Z (mm)"
                    name="buildVolumeZ"
                  />
                </div>
              </div>
              <div>
                <label htmlFor="machine-family" className="text-sm font-medium text-foreground">Process Family</label>
                <select id="machine-family" name="family" value={family} onChange={(e) => handleFamilyChange(e.target.value)} className="input-field mt-1 w-full">
                  {PROCESS_FAMILIES.map((f) => (
                    <option key={f.value} value={f.value}>{f.label}</option>
                  ))}
                </select>
                <p className="text-xs text-muted-foreground mt-1">
                  A physical machine is always one process type — this determines which materials/processes it's compatible with at quote time.
                </p>
              </div>
              <div>
                <label htmlFor="machine-process" className="text-sm font-medium text-foreground">Process</label>
                <select id="machine-process" name="processId" value={processId} onChange={(e) => setProcessId(e.target.value)} className="input-field mt-1 w-full">
                  <option value="" disabled>Select a process…</option>
                  {processesForFamily.map((p) => (
                    <option key={p.id} value={p.id}>{p.name}</option>
                  ))}
                </select>
                <p className="text-xs text-muted-foreground mt-1">
                  Which Process row this machine belongs to — must match the Process Family above.
                  {processesForFamily.length === 0 && ' No processes exist yet for this family; create one under Processes first.'}
                </p>
              </div>
              <div>
                <label htmlFor="machine-slicer-profile" className="text-sm font-medium text-foreground">Slicer profile id</label>
                <select id="machine-slicer-profile" name="slicerPrinterId" value={slicerPrinterId} onChange={(e) => setSlicerPrinterId(e.target.value)} className="input-field mt-1 w-full">
                  <option value="">— Not linked (falls back to julia_250) —</option>
                  {SLICER_PRINTER_IDS.map((id) => (
                    <option key={id} value={id}>{id}</option>
                  ))}
                </select>
                <p className="text-xs text-muted-foreground mt-1">
                  Which real apps/slicer-service printer definition this machine actually slices with. Left unlinked, every quote for this machine silently uses julia_250's definition regardless of what's selected here.
                </p>
              </div>
              <div className="grid grid-cols-2 gap-3 items-end">
                <div className="flex items-center gap-2 pb-2">
                  <input
                    type="checkbox"
                    id="heatedChamber"
                    checked={heatedChamber}
                    onChange={(e) => setHeatedChamber(e.target.checked)}
                    className="rounded border-border bg-muted focus:ring-primary"
                  />
                  <label htmlFor="heatedChamber" className="text-sm font-medium text-foreground cursor-pointer">
                    Heated chamber
                  </label>
                </div>
                <div>
                  <label htmlFor="machine-max-nozzle-temp" className="text-sm font-medium text-foreground">Max Nozzle Temp (°C)</label>
                  <input
                    id="machine-max-nozzle-temp"
                    name="maxNozzleTempC"
                    type="number"
                    step="1"
                    value={maxNozzleTempC}
                    onChange={(e) => setMaxNozzleTempC(e.target.value)}
                    className="input-field mt-1 w-full"
                    placeholder="none"
                  />
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label htmlFor="machine-nozzle-diameter" className="text-sm font-medium text-foreground">Nozzle Diameter (mm)</label>
                  <input
                    id="machine-nozzle-diameter"
                    name="nozzleDiameter"
                    type="number"
                    step="0.1"
                    value={nozzleDiameter}
                    onChange={(e) => setNozzleDiameter(e.target.value)}
                    className="input-field mt-1 w-full"
                    placeholder="e.g. 0.4"
                  />
                </div>
                <div>
                  <label htmlFor="machine-cost-per-hour" className="text-sm font-medium text-foreground">Cost per Hour (₹)</label>
                  <input
                    id="machine-cost-per-hour"
                    name="costPerHour"
                    type="number"
                    step="1"
                    value={costPerHour}
                    onChange={(e) => setCostPerHour(e.target.value)}
                    className="input-field mt-1 w-full"
                    placeholder="e.g. 150"
                  />
                </div>
              </div>
              <div className="flex items-center gap-2 pt-2">
                <input
                  type="checkbox"
                  id="isAvailable"
                  checked={isAvailable}
                  onChange={(e) => setIsAvailable(e.target.checked)}
                  className="rounded border-border bg-muted focus:ring-primary"
                />
                <label htmlFor="isAvailable" className="text-sm font-medium text-foreground cursor-pointer">
                  Available for use
                </label>
              </div>
            </div>
          <DialogFooter>
            <button onClick={() => setIsModalOpen(false)} className="btn-secondary">
              Cancel
            </button>
            <button onClick={handleSave} className="btn-primary" disabled={!name || !model || !costPerHour || !processId}>
              Save
            </button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
