import { useAdminStore } from '@/store/adminStore';
import { Plus, Pencil, Trash2, Database } from 'lucide-react';

export default function AdminMaterials() {
  const { materials } = useAdminStore();

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
            <Database className="h-5 w-5 text-primary" />
          </div>
          <div>
            <h1 className="text-3xl font-bold text-foreground">Materials</h1>
            <p className="text-muted-foreground">
              Configure materials and their pricing parameters
            </p>
          </div>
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
                Colors
              </th>
              <th className="px-6 py-4 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                Density
              </th>
              <th className="px-6 py-4 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                Price/gram
              </th>
              <th className="px-6 py-4 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                Description
              </th>
              <th className="px-6 py-4 text-right text-xs font-medium uppercase tracking-wider text-muted-foreground">
                Actions
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {materials.map((material) => (
              <tr key={material.id} className="hover:bg-muted/30 transition-colors">
                <td className="px-6 py-4">
                  <p className="font-medium text-foreground">{material.name}</p>
                </td>
                <td className="px-6 py-4">
                  <div className="flex flex-wrap gap-1">
                    {material.colors.slice(0, 4).map((color) => (
                      <span
                        key={color}
                        className="px-2 py-0.5 rounded bg-muted text-xs text-muted-foreground"
                      >
                        {color}
                      </span>
                    ))}
                    {material.colors.length > 4 && (
                      <span className="px-2 py-0.5 rounded bg-muted text-xs text-muted-foreground">
                        +{material.colors.length - 4}
                      </span>
                    )}
                  </div>
                </td>
                <td className="px-6 py-4">
                  <span className="font-mono text-foreground">
                    {material.density ? `${material.density.toFixed(2)} g/cm³` : '—'}
                  </span>
                </td>
                <td className="px-6 py-4">
                  <span className="font-mono text-foreground">
                    ₹{material.pricePerGram.toFixed(2)}
                  </span>
                </td>
                <td className="px-6 py-4">
                  <span className="text-sm text-muted-foreground">
                    {material.description || '-'}
                  </span>
                </td>
                <td className="px-6 py-4 text-right">
                  <div className="flex justify-end gap-2">
                    <button className="p-2 rounded hover:bg-muted transition-colors">
                      <Pencil className="h-4 w-4 text-muted-foreground" />
                    </button>
                    <button className="p-2 rounded hover:bg-destructive/10 transition-colors">
                      <Trash2 className="h-4 w-4 text-destructive" />
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
