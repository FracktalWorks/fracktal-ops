import { useAdminStore } from '@/store/adminStore';
import { Plus, Pencil, Trash2, Gauge, Target } from 'lucide-react';

export default function AdminInfill() {
  const { infillOptions, precisionOptions } = useAdminStore();

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
          <Gauge className="h-5 w-5 text-primary" />
        </div>
        <div>
          <h1 className="text-3xl font-bold text-foreground">Infill & Precision</h1>
          <p className="text-muted-foreground">
            Configure infill patterns and precision levels
          </p>
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        {/* Infill Options */}
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-semibold text-foreground">Infill Options</h2>
            <button className="btn-secondary text-sm">
              <Plus className="h-4 w-4" />
              Add
            </button>
          </div>

          <div className="space-y-3">
            {infillOptions.map((option) => (
              <div key={option.id} className="card-industrial p-4">
                <div className="flex items-start justify-between">
                  <div className="flex-1">
                    <div className="flex items-center gap-3">
                      <h3 className="font-medium text-foreground">{option.name}</h3>
                      <span className="px-2 py-0.5 rounded bg-primary/10 text-xs font-mono text-primary">
                        {option.percent}%
                      </span>
                    </div>
                    <p className="text-sm text-muted-foreground mt-1">
                      {option.description || 'No description'}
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
              </div>
            ))}
          </div>
        </div>

        {/* Precision Options */}
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-semibold text-foreground flex items-center gap-2">
              <Target className="h-5 w-5 text-primary" />
              Precision Levels
            </h2>
            <button className="btn-secondary text-sm">
              <Plus className="h-4 w-4" />
              Add
            </button>
          </div>

          <div className="space-y-3">
            {precisionOptions.map((option) => (
              <div key={option.id} className="card-industrial p-4">
                <div className="flex items-start justify-between">
                  <div className="flex-1">
                    <div className="flex items-center gap-3">
                      <h3 className="font-medium text-foreground">{option.name}</h3>
                      <span className="px-2 py-0.5 rounded bg-muted text-xs font-mono text-muted-foreground">
                        {option.layerHeight}mm
                      </span>
                    </div>
                    <p className="text-sm text-muted-foreground mt-1">
                      {option.description || 'No description'}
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
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
