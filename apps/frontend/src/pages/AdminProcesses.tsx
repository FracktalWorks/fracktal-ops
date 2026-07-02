import { MainLayout } from '@/components/layout/MainLayout';
import { useAdminStore } from '@/store/adminStore';
import { Plus, Pencil, Trash2, Layers } from 'lucide-react';

export default function AdminProcesses() {
  const { processes } = useAdminStore();

  return (
    <MainLayout>
      <div className="space-y-6">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-3xl font-bold text-foreground">Processes</h1>
            <p className="mt-1 text-muted-foreground">
              Configure printing processes and their parameters
            </p>
          </div>
          <button className="btn-primary">
            <Plus className="h-4 w-4" />
            Add Process
          </button>
        </div>

        {/* Processes Grid */}
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {processes.map((process) => (
            <div
              key={process.id}
              className="card-industrial p-6 hover:border-primary/50 transition-colors"
            >
              <div className="flex items-start justify-between">
                <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-primary/10">
                  <Layers className="h-6 w-6 text-primary" />
                </div>
                <div className="flex gap-1">
                  <button className="flex h-8 w-8 items-center justify-center rounded-lg text-muted-foreground hover:bg-muted hover:text-foreground transition-colors">
                    <Pencil className="h-4 w-4" />
                  </button>
                  <button className="flex h-8 w-8 items-center justify-center rounded-lg text-muted-foreground hover:bg-destructive/10 hover:text-destructive transition-colors">
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
              <div className="mt-4">
                <h3 className="font-semibold text-foreground">{process.name}</h3>
                <p className="mt-1 text-sm text-muted-foreground">
                  {process.description}
                </p>
              </div>
            </div>
          ))}
        </div>
      </div>
    </MainLayout>
  );
}
