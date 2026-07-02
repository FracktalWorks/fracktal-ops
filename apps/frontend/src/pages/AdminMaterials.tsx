import { MainLayout } from '@/components/layout/MainLayout';
import { useAdminStore } from '@/store/adminStore';
import { cn } from '@/lib/utils';
import { Plus, Pencil, Trash2, Check, X } from 'lucide-react';

export default function AdminMaterials() {
  const { materials } = useAdminStore();

  return (
    <MainLayout>
      <div className="space-y-6">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-3xl font-bold text-foreground">Materials</h1>
            <p className="mt-1 text-muted-foreground">
              Configure materials and their pricing parameters
            </p>
          </div>
          <button className="btn-primary">
            <Plus className="h-4 w-4" />
            Add Material
          </button>
        </div>

        {/* Materials Table */}
        <div className="card-industrial overflow-hidden">
          <table className="w-full">
            <thead>
              <tr className="border-b border-border bg-muted/50">
                <th className="px-6 py-4 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                  Material
                </th>
                <th className="px-6 py-4 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                  Density
                </th>
                <th className="px-6 py-4 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                  Cost/kg
                </th>
                <th className="px-6 py-4 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                  Speed Factor
                </th>
                <th className="px-6 py-4 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                  Status
                </th>
                <th className="px-6 py-4 text-right text-xs font-medium uppercase tracking-wider text-muted-foreground">
                  Actions
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {materials.map((material) => (
                <tr
                  key={material.id}
                  className="hover:bg-muted/30 transition-colors"
                >
                  <td className="px-6 py-4">
                    <div className="flex items-center gap-3">
                      <div
                        className="h-4 w-4 rounded-full ring-2 ring-background"
                        style={{ backgroundColor: material.color }}
                      />
                      <span className="font-medium text-foreground">{material.name}</span>
                    </div>
                  </td>
                  <td className="px-6 py-4">
                    <span className="font-mono text-foreground">{material.density} g/cm³</span>
                  </td>
                  <td className="px-6 py-4">
                    <span className="font-mono text-foreground">₹{material.costPerKg}</span>
                  </td>
                  <td className="px-6 py-4">
                    <span className="font-mono text-foreground">{material.speedFactor}x</span>
                  </td>
                  <td className="px-6 py-4">
                    <div
                      className={cn(
                        'inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium',
                        material.available
                          ? 'bg-success/10 text-success'
                          : 'bg-muted text-muted-foreground'
                      )}
                    >
                      {material.available ? (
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
                    </div>
                  </td>
                  <td className="px-6 py-4">
                    <div className="flex items-center justify-end gap-2">
                      <button className="flex h-8 w-8 items-center justify-center rounded-lg text-muted-foreground hover:bg-muted hover:text-foreground transition-colors">
                        <Pencil className="h-4 w-4" />
                      </button>
                      <button className="flex h-8 w-8 items-center justify-center rounded-lg text-muted-foreground hover:bg-destructive/10 hover:text-destructive transition-colors">
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </MainLayout>
  );
}
