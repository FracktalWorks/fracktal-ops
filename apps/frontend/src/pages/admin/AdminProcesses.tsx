import { useState } from 'react';
import { useAdminStore } from '@/store/adminStore';
import { Plus, Pencil, Trash2, Layers, X } from 'lucide-react';

export default function AdminProcesses() {
  const { processes, addProcess, updateProcess, deleteProcess } = useAdminStore();
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [modalMode, setModalMode] = useState<'add' | 'edit'>('add');
  const [selectedProcess, setSelectedProcess] = useState<any>(null);

  // Form states
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [baseMultiplier, setBaseMultiplier] = useState('');

  const openAddModal = () => {
    setName('');
    setDescription('');
    setBaseMultiplier('1.0');
    setModalMode('add');
    setIsModalOpen(true);
  };

  const openEditModal = (process: any) => {
    setSelectedProcess(process);
    setName(process.name);
    setDescription(process.description || '');
    setBaseMultiplier(process.baseMultiplier.toString());
    setModalMode('edit');
    setIsModalOpen(true);
  };

  const handleSave = () => {
    const processData = {
      name,
      description,
      baseMultiplier: parseFloat(baseMultiplier) || 1.0,
    };

    if (modalMode === 'add') {
      addProcess({
        id: crypto.randomUUID(),
        ...processData,
      });
    } else {
      updateProcess(selectedProcess.id, processData);
    }
    setIsModalOpen(false);
  };

  const handleDelete = (id: string) => {
    if (confirm("Are you sure you want to delete this process?")) {
      deleteProcess(id);
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
            <Layers className="h-5 w-5 text-primary" />
          </div>
          <div>
            <h1 className="text-3xl font-bold text-foreground">Processes</h1>
            <p className="text-muted-foreground">
              Configure printing processes and technologies
            </p>
          </div>
        </div>
        <button onClick={openAddModal} className="btn-primary">
          <Plus className="h-4 w-4" />
          Add Process
        </button>
      </div>

      {/* Processes Grid */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {processes.map((process) => (
          <div key={process.id} className="card-industrial p-5">
            <div className="flex items-start justify-between">
              <div>
                <h3 className="font-semibold text-foreground">{process.name}</h3>
                <p className="text-sm text-muted-foreground mt-1">
                  {process.description || 'No description'}
                </p>
              </div>
              <div className="flex gap-1">
                <button 
                  onClick={() => openEditModal(process)}
                  className="p-2 rounded hover:bg-muted transition-colors"
                >
                  <Pencil className="h-4 w-4 text-muted-foreground" />
                </button>
                <button 
                  onClick={() => handleDelete(process.id)}
                  className="p-2 rounded hover:bg-destructive/10 transition-colors"
                >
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

      {/* Glassmorphic Modal Dialog */}
      {isModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
          <div className="card-industrial w-full max-w-md p-6 space-y-4 relative bg-background border border-border rounded-xl shadow-2xl">
            <button 
              onClick={() => setIsModalOpen(false)}
              className="absolute top-4 right-4 text-muted-foreground hover:text-foreground"
            >
              <X className="h-5 w-5" />
            </button>
            <h2 className="text-xl font-bold text-foreground">
              {modalMode === 'add' ? 'Add Process' : 'Edit Process'}
            </h2>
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
            <div className="flex justify-end gap-2 pt-2">
              <button 
                onClick={() => setIsModalOpen(false)}
                className="btn-secondary"
              >
                Cancel
              </button>
              <button 
                onClick={handleSave}
                className="btn-primary"
                disabled={!name || !baseMultiplier}
              >
                Save
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
