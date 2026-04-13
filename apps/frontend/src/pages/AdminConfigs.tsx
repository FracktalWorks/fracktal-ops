import { MainLayout } from '@/components/layout/MainLayout';
import { mockInfills, mockPrecisions } from '@/lib/mockData';
import { Plus, Pencil, Trash2, Layers, Target } from 'lucide-react';

export default function AdminConfigs() {
  return (
    <MainLayout>
      <div className="space-y-8">
        {/* Header */}
        <div>
          <h1 className="text-3xl font-bold text-foreground">Infill & Precision</h1>
          <p className="mt-1 text-muted-foreground">
            Configure infill patterns and layer precision settings
          </p>
        </div>

        {/* Infill Section */}
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-xl font-semibold text-foreground">Infill Patterns</h2>
            <button className="btn-secondary">
              <Plus className="h-4 w-4" />
              Add Infill
            </button>
          </div>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {mockInfills.map((infill) => (
              <div
                key={infill.id}
                className="card-industrial p-5 hover:border-primary/50 transition-colors"
              >
                <div className="flex items-start justify-between">
                  <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10">
                    <Layers className="h-5 w-5 text-primary" />
                  </div>
                  <div className="flex gap-1">
                    <button className="flex h-7 w-7 items-center justify-center rounded text-muted-foreground hover:bg-muted hover:text-foreground transition-colors">
                      <Pencil className="h-3.5 w-3.5" />
                    </button>
                    <button className="flex h-7 w-7 items-center justify-center rounded text-muted-foreground hover:bg-destructive/10 hover:text-destructive transition-colors">
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
                <div className="mt-3">
                  <div className="flex items-center justify-between">
                    <h3 className="font-semibold text-foreground">{infill.name}</h3>
                    <span className="font-mono text-sm text-primary">{infill.percentage}%</span>
                  </div>
                  <p className="mt-1 text-sm text-muted-foreground">
                    {infill.description}
                  </p>
                </div>
              </div>
            ))}
          </div>
        </div>

        {/* Precision Section */}
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-xl font-semibold text-foreground">Precision Levels</h2>
            <button className="btn-secondary">
              <Plus className="h-4 w-4" />
              Add Precision
            </button>
          </div>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {mockPrecisions.map((precision) => (
              <div
                key={precision.id}
                className="card-industrial p-5 hover:border-primary/50 transition-colors"
              >
                <div className="flex items-start justify-between">
                  <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-accent/10">
                    <Target className="h-5 w-5 text-accent" />
                  </div>
                  <div className="flex gap-1">
                    <button className="flex h-7 w-7 items-center justify-center rounded text-muted-foreground hover:bg-muted hover:text-foreground transition-colors">
                      <Pencil className="h-3.5 w-3.5" />
                    </button>
                    <button className="flex h-7 w-7 items-center justify-center rounded text-muted-foreground hover:bg-destructive/10 hover:text-destructive transition-colors">
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
                <div className="mt-3">
                  <div className="flex items-center justify-between">
                    <h3 className="font-semibold text-foreground">{precision.name}</h3>
                    <span className="font-mono text-sm text-muted-foreground">{precision.layerHeight}mm</span>
                  </div>
                  <p className="mt-1 text-sm text-muted-foreground">
                    {precision.description}
                  </p>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </MainLayout>
  );
}
