import { useState } from 'react';
import { useAdminStore } from '@/store/adminStore';
import { Plus, Pencil, Trash2, Layers } from 'lucide-react';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog';
import { PageHeader } from '@/components/shared/PageHeader';
import { PROCESS_FAMILIES, processFamilyLabel } from '@/config/processFamilies';
import type { ProcessOption } from '@/types/internal';

export default function AdminProcesses() {
  const { processes, addProcess, updateProcess, deleteProcess } = useAdminStore();
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [modalMode, setModalMode] = useState<'add' | 'edit'>('add');
  const [selectedProcess, setSelectedProcess] = useState<ProcessOption | null>(null);

  // Form states
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [family, setFamily] = useState(PROCESS_FAMILIES[0].value);
  const [baseMultiplier, setBaseMultiplier] = useState('');

  const openAddModal = () => {
    setName('');
    setDescription('');
    setFamily(PROCESS_FAMILIES[0].value);
    setBaseMultiplier('1.0');
    setModalMode('add');
    setIsModalOpen(true);
  };

  const openEditModal = (process: ProcessOption) => {
    setSelectedProcess(process);
    setName(process.name);
    setDescription(process.description || '');
    setFamily(process.family);
    setBaseMultiplier(process.baseMultiplier.toString());
    setModalMode('edit');
    setIsModalOpen(true);
  };

  const handleSave = () => {
    const processData = {
      name,
      description,
      family,
      baseMultiplier: parseFloat(baseMultiplier) || 1.0,
    };

    if (modalMode === 'add') {
      addProcess({
        id: crypto.randomUUID(),
        ...processData,
      });
    } else if (selectedProcess) {
      updateProcess(selectedProcess.id, processData);
    }
    setIsModalOpen(false);
  };

  const handleDelete = (id: string) => {
    if (confirm('Are you sure you want to delete this process?')) {
      deleteProcess(id);
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        icon={Layers}
        title="Processes"
        subtitle="Configure printing processes and technologies"
        actions={
          <button onClick={openAddModal} className="btn-primary">
            <Plus className="h-4 w-4" />
            Add Process
          </button>
        }
      />

      {/* Processes Grid */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {processes.map((process) => (
          <div key={process.id} className="card-industrial p-5">
            <div className="flex items-start justify-between">
              <div>
                <div className="flex items-center gap-2">
                  <h3 className="font-semibold text-foreground">{process.name}</h3>
                  <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold uppercase tracking-wider bg-primary/10 text-primary">
                    {processFamilyLabel(process.family)}
                  </span>
                </div>
                <p className="text-sm text-muted-foreground mt-1">{process.description || 'No description'}</p>
              </div>
              <div className="flex gap-1">
                <button onClick={() => openEditModal(process)} className="p-2 rounded hover:bg-muted transition-colors">
                  <Pencil className="h-4 w-4 text-muted-foreground" />
                </button>
                <button onClick={() => handleDelete(process.id)} className="p-2 rounded hover:bg-destructive/10 transition-colors">
                  <Trash2 className="h-4 w-4 text-destructive" />
                </button>
              </div>
            </div>
            <div className="mt-4 pt-4 border-t border-border">
              <div className="flex justify-between text-sm">
                <span className="text-muted-foreground">Base Multiplier</span>
                <span className="font-mono text-foreground">{process.baseMultiplier}x</span>
              </div>
            </div>
          </div>
        ))}
      </div>

      <Dialog open={isModalOpen} onOpenChange={setIsModalOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>{modalMode === 'add' ? 'Add Process' : 'Edit Process'}</DialogTitle>
          </DialogHeader>
          <div className="space-y-3">
            <div>
              <label className="text-sm font-medium text-foreground">Process Name</label>
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="input-field mt-1 w-full"
                placeholder="e.g. FDM"
              />
            </div>
            <div>
              <label className="text-sm font-medium text-foreground">Process Family</label>
              <select value={family} onChange={(e) => setFamily(e.target.value)} className="input-field mt-1 w-full">
                {PROCESS_FAMILIES.map((f) => (
                  <option key={f.value} value={f.value}>{f.label}</option>
                ))}
              </select>
              <p className="text-xs text-muted-foreground mt-1">
                The physics/cost model this process actually uses — cannot be inferred, must be set explicitly.
              </p>
            </div>
            <div>
              <label className="text-sm font-medium text-foreground">Base Multiplier</label>
              <input
                type="number"
                step="0.1"
                value={baseMultiplier}
                onChange={(e) => setBaseMultiplier(e.target.value)}
                className="input-field mt-1 w-full"
                placeholder="e.g. 1.0"
              />
            </div>
            <div>
              <label className="text-sm font-medium text-foreground">Description</label>
              <textarea
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                className="input-field mt-1 w-full h-24 resize-none"
                placeholder="e.g. Fused Deposition Modeling"
              />
            </div>
          </div>
          <DialogFooter>
            <button onClick={() => setIsModalOpen(false)} className="btn-secondary">
              Cancel
            </button>
            <button onClick={handleSave} className="btn-primary" disabled={!name || !baseMultiplier}>
              Save
            </button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
