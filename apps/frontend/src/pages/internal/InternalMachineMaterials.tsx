import { useState } from 'react';
import { useAdminStore } from '@/store/adminStore';
import { useMachinesQuery, useMaterialsQuery, useMachineMaterialsQuery, useInvalidateReferenceData } from '@/hooks/useReferenceData';
import { Plus, Pencil, Trash2, IndianRupee } from 'lucide-react';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog';
import { PageHeader } from '@/components/shared/PageHeader';
import { DataTable, type DataTableColumn } from '@/components/shared/DataTable';
import type { MachineMaterial } from '@/types/internal';
import { extractErrorMessage } from '@/lib/api';
import { toast } from '@/hooks/use-toast';

export default function InternalMachineMaterials() {
  // Reads migrated to useReferenceData.ts's useMachineMaterialsQuery —
  // staff-only (internal+admin), matching this route's own ProtectedRoute
  // guard (fixed 2026-09-12: the query was previously admin-only, silently
  // showing internal users an empty table instead of real data — see that
  // hook's own comment for the full story). Mutations stay on
  // adminStore.ts's real network calls, followed by invalidateMachineMaterials()
  // so the table reflects the write instead of showing stale cached data.
  const { data: machines = [] } = useMachinesQuery();
  const { data: materials = [] } = useMaterialsQuery();
  const { data: machineMaterials = [] } = useMachineMaterialsQuery();
  const { invalidateMachineMaterials } = useInvalidateReferenceData();
  const { addMachineMaterial, updateMachineMaterial, deleteMachineMaterial } = useAdminStore();
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [modalMode, setModalMode] = useState<'add' | 'edit'>('add');
  const [selectedMapping, setSelectedMapping] = useState<MachineMaterial | null>(null);

  // Form state
  const [machineId, setMachineId] = useState('');
  const [materialId, setMaterialId] = useState('');
  const [costPerHourOverride, setCostPerHourOverride] = useState('');
  const [isActive, setIsActive] = useState(true);

  const openAddModal = () => {
    setMachineId(machines[0]?.id || '');
    setMaterialId(materials[0]?.id || '');
    setCostPerHourOverride('');
    setIsActive(true);
    setModalMode('add');
    setIsModalOpen(true);
  };

  const openEditModal = (mapping: MachineMaterial) => {
    setSelectedMapping(mapping);
    setMachineId(mapping.machineId);
    setMaterialId(mapping.materialId);
    setCostPerHourOverride(mapping.costPerHourOverride !== null ? mapping.costPerHourOverride.toString() : '');
    setIsActive(mapping.isActive);
    setModalMode('edit');
    setIsModalOpen(true);
  };

  const handleSave = async () => {
    // Blank means no override. Anything else must be a real, non-negative
    // rate: a negative machine cost would lower prices (#606).
    const overrideText = costPerHourOverride.trim();
    const overrideVal = overrideText ? Number(overrideText) : null;
    if (overrideVal !== null && (!Number.isFinite(overrideVal) || overrideVal < 0)) {
      toast({
        title: 'Check the cost per hour',
        description: 'Enter a cost of ₹0 or more, or leave it blank for no override.',
        variant: 'destructive',
      });
      return;
    }
    try {
      if (modalMode === 'add') {
        await addMachineMaterial({
          machineId,
          materialId,
          costPerHourOverride: overrideVal,
          isActive,
        });
      } else if (selectedMapping) {
        await updateMachineMaterial(selectedMapping.id, {
          costPerHourOverride: overrideVal,
          isActive,
        });
      }
      invalidateMachineMaterials();
      setIsModalOpen(false);
    } catch (err: any) {
      toast({
        title: 'Could not save the override',
        description: extractErrorMessage(err, 'Failed to save the machine-material override.'),
        variant: 'destructive',
      });
    }
  };

  const handleDelete = async (id: string) => {
    if (confirm("Are you sure you want to delete this override?")) {
      try {
        await deleteMachineMaterial(id);
        invalidateMachineMaterials();
      } catch (err) {
        toast({
          title: 'Cannot delete override',
          description: extractErrorMessage(err, 'Failed to delete machine-material override.'),
          variant: 'destructive',
        });
      }
    }
  };

  const columns: DataTableColumn<MachineMaterial>[] = [
    {
      key: 'machine',
      header: 'Machine',
      render: (row) => row.machine?.name || machines.find(m => m.id === row.machineId)?.name || 'Unknown',
    },
    {
      key: 'material',
      header: 'Material',
      render: (row) => row.material?.name || materials.find(m => m.id === row.materialId)?.name || 'Unknown',
    },
    {
      key: 'costPerHourOverride',
      header: 'Cost Per Hour Override (₹)',
      render: (row) => row.costPerHourOverride !== null ? `₹${row.costPerHourOverride}/hr` : 'None',
    },
    {
      key: 'status',
      header: 'Status',
      render: (row) => (
        <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium ${row.isActive ? 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-400' : 'bg-destructive/10 text-destructive'}`}>
          {row.isActive ? 'Active' : 'Inactive'}
        </span>
      ),
    },
    {
      key: 'actions',
      header: 'Actions',
      render: (row) => (
        <div className="flex items-center gap-2">
          <button onClick={() => openEditModal(row)} className="p-1 text-muted-foreground hover:text-foreground transition-colors" title="Edit Override">
            <Pencil className="h-4 w-4" />
          </button>
          <button onClick={() => handleDelete(row.id)} className="p-1 text-muted-foreground hover:text-destructive transition-colors" title="Delete Override">
            <Trash2 className="h-4 w-4" />
          </button>
        </div>
      ),
    },
  ];

  return (
    <div className="space-y-6 max-w-[1200px] mx-auto animate-in">
      <PageHeader
        icon={IndianRupee}
        title="Material × machine rates"
        subtitle="Charge a different hourly rate when one material runs on one machine. It replaces both the machine's cost per hour and the material's own machine cost, for that pair only."
        actions={
          <button onClick={openAddModal} className="btn-primary">
            <Plus className="h-4 w-4" />
            Add rate
          </button>
        }
      />

      <DataTable data={machineMaterials} columns={columns} emptyMessage="No rates yet. Quotes use the material's own machine cost if it has one, otherwise the machine's cost per hour." getRowKey={(row) => row.id} />

      <Dialog open={isModalOpen} onOpenChange={setIsModalOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{modalMode === 'add' ? 'Add a material × machine rate' : 'Edit material × machine rate'}</DialogTitle>
          </DialogHeader>

          <div className="grid gap-4 py-4">
            <div className="grid gap-2">
              <label className="text-sm font-medium">Machine</label>
              <select
                value={machineId}
                onChange={(e) => setMachineId(e.target.value)}
                className="input-field bg-background"
                disabled={modalMode === 'edit'}
              >
                <option value="" disabled>Select Machine</option>
                {machines.map((m) => (
                  <option key={m.id} value={m.id}>{m.name} ({m.model})</option>
                ))}
              </select>
            </div>

            <div className="grid gap-2">
              <label className="text-sm font-medium">Material</label>
              <select
                value={materialId}
                onChange={(e) => setMaterialId(e.target.value)}
                className="input-field bg-background"
                disabled={modalMode === 'edit'}
              >
                <option value="" disabled>Select Material</option>
                {materials.map((m) => (
                  <option key={m.id} value={m.id}>{m.name}</option>
                ))}
              </select>
            </div>

            <div className="grid gap-2">
              <label className="text-sm font-medium">Cost Per Hour Override (₹)</label>
              <input
                type="number"
                step="0.01"
                min={0}
                value={costPerHourOverride}
                onChange={(e) => setCostPerHourOverride(e.target.value)}
                className="input-field"
                placeholder="Leave blank for none"
              />
              <p className="text-xs text-muted-foreground">If set, this cost/hour will override the machine's base cost when this material is used.</p>
            </div>

            <div className="flex items-center gap-2">
              <input
                type="checkbox"
                id="isActive"
                checked={isActive}
                onChange={(e) => setIsActive(e.target.checked)}
                className="rounded border-input bg-background text-primary"
              />
              <label htmlFor="isActive" className="text-sm font-medium cursor-pointer">
                Active
              </label>
            </div>
          </div>

          <DialogFooter>
            <button onClick={() => setIsModalOpen(false)} className="btn-secondary">Cancel</button>
            <button onClick={handleSave} className="btn-primary" disabled={!machineId || !materialId}>Save Override</button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
