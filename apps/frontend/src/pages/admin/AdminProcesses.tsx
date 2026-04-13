import { useAdminStore } from '@/store/adminStore';
import { Plus, Pencil, Trash2, Layers } from 'lucide-react';

export default function AdminProcesses() {
  const { processes } = useAdminStore();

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
        <button className="btn-primary">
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
                <button className="p-2 rounded hover:bg-muted transition-colors">
                  <Pencil className="h-4 w-4 text-muted-foreground" />
                </button>
                <button className="p-2 rounded hover:bg-destructive/10 transition-colors">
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
    </div>
  );
}
