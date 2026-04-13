import { useAdminStore } from '@/store/adminStore';
import { Plus, Pencil, Trash2, Printer, Check, X } from 'lucide-react';
import { cn } from '@/lib/utils';

export default function AdminPrinters() {
  const { printers } = useAdminStore();

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
            <Printer className="h-5 w-5 text-primary" />
          </div>
          <div>
            <h1 className="text-3xl font-bold text-foreground">Printers</h1>
            <p className="text-muted-foreground">
              Manage printer fleet and availability
            </p>
          </div>
        </div>
        <button className="btn-primary">
          <Plus className="h-4 w-4" />
          Add Printer
        </button>
      </div>

      {/* Printers Table */}
      <div className="card-industrial overflow-hidden">
        <table className="w-full">
          <thead>
            <tr className="border-b border-border bg-muted/50">
              <th className="px-6 py-4 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                Printer
              </th>
              <th className="px-6 py-4 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                Build Volume
              </th>
              <th className="px-6 py-4 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                Nozzle
              </th>
              <th className="px-6 py-4 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                Cost/Hour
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
            {printers.map((printer) => (
              <tr key={printer.id} className="hover:bg-muted/30 transition-colors">
                <td className="px-6 py-4">
                  <div>
                    <p className="font-medium text-foreground">{printer.name}</p>
                    <p className="text-xs text-muted-foreground">{printer.model}</p>
                  </div>
                </td>
                <td className="px-6 py-4">
                  <span className="font-mono text-sm text-foreground">
                    {printer.buildVolume.join(' × ')} mm
                  </span>
                </td>
                <td className="px-6 py-4">
                  <span className="font-mono text-foreground">
                    {printer.nozzleDiameter}mm
                  </span>
                </td>
                <td className="px-6 py-4">
                  <span className="font-mono text-foreground">
                    ₹{printer.costPerHour}
                  </span>
                </td>
                <td className="px-6 py-4">
                  <span
                    className={cn(
                      'inline-flex items-center gap-1 px-2 py-1 rounded-full text-xs font-medium',
                      printer.isAvailable
                        ? 'bg-success/10 text-success'
                        : 'bg-muted text-muted-foreground'
                    )}
                  >
                    {printer.isAvailable ? (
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
