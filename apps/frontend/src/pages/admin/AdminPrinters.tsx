import { useState } from 'react';
import { useAdminStore } from '@/store/adminStore';
import { Plus, Pencil, Trash2, Printer, Check, X } from 'lucide-react';
import { cn } from '@/lib/utils';

export default function AdminPrinters() {
  const { printers, addPrinter, updatePrinter, deletePrinter } = useAdminStore();
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [modalMode, setModalMode] = useState<'add' | 'edit'>('add');
  const [selectedPrinter, setSelectedPrinter] = useState<any>(null);

  // Form states
  const [name, setName] = useState('');
  const [model, setModel] = useState('');
  const [buildVolumeX, setBuildVolumeX] = useState('');
  const [buildVolumeY, setBuildVolumeY] = useState('');
  const [buildVolumeZ, setBuildVolumeZ] = useState('');
  const [nozzleDiameter, setNozzleDiameter] = useState('');
  const [costPerHour, setCostPerHour] = useState('');
  const [isAvailable, setIsAvailable] = useState(true);

  const openAddModal = () => {
    setName('');
    setModel('');
    setBuildVolumeX('200');
    setBuildVolumeY('200');
    setBuildVolumeZ('200');
    setNozzleDiameter('0.4');
    setCostPerHour('150');
    setIsAvailable(true);
    setModalMode('add');
    setIsModalOpen(true);
  };

  const openEditModal = (printer: any) => {
    setSelectedPrinter(printer);
    setName(printer.name);
    setModel(printer.model);
    setBuildVolumeX(printer.buildVolume[0].toString());
    setBuildVolumeY(printer.buildVolume[1].toString());
    setBuildVolumeZ(printer.buildVolume[2].toString());
    setNozzleDiameter(printer.nozzleDiameter.toString());
    setCostPerHour(printer.costPerHour.toString());
    setIsAvailable(printer.isAvailable);
    setModalMode('edit');
    setIsModalOpen(true);
  };

  const handleSave = () => {
    const printerData = {
      name,
      model,
      buildVolume: [
        parseFloat(buildVolumeX) || 0,
        parseFloat(buildVolumeY) || 0,
        parseFloat(buildVolumeZ) || 0,
      ] as [number, number, number],
      nozzleDiameter: parseFloat(nozzleDiameter) || 0.4,
      costPerHour: parseFloat(costPerHour) || 0,
      isAvailable,
    };

    if (modalMode === 'add') {
      addPrinter({
        id: crypto.randomUUID(),
        ...printerData,
      });
    } else {
      updatePrinter(selectedPrinter.id, printerData);
    }
    setIsModalOpen(false);
  };

  const handleDelete = (id: string) => {
    if (confirm("Are you sure you want to delete this printer?")) {
      deletePrinter(id);
    }
  };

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
        <button onClick={openAddModal} className="btn-primary">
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
                    <button 
                      onClick={() => openEditModal(printer)}
                      className="p-2 rounded hover:bg-muted transition-colors"
                    >
                      <Pencil className="h-4 w-4 text-muted-foreground" />
                    </button>
                    <button 
                      onClick={() => handleDelete(printer.id)}
                      className="p-2 rounded hover:bg-destructive/10 transition-colors"
                    >
                      <Trash2 className="h-4 w-4 text-destructive" />
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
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
              {modalMode === 'add' ? 'Add Printer' : 'Edit Printer'}
            </h2>
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="text-sm font-medium text-foreground">Printer Name</label>
                  <input
                    type="text"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    className="input-field mt-1 w-full"
                    placeholder="e.g. Julia Pro"
                  />
                </div>
                <div>
                  <label className="text-sm font-medium text-foreground">Model</label>
                  <input
                    type="text"
                    value={model}
                    onChange={(e) => setModel(e.target.value)}
                    className="input-field mt-1 w-full"
                    placeholder="e.g. Fracktal Julia Pro"
                  />
                </div>
              </div>
              <div>
                <label className="text-sm font-medium text-foreground">Build Volume (X × Y × Z mm)</label>
                <div className="grid grid-cols-3 gap-2 mt-1">
                  <input
                    type="number"
                    value={buildVolumeX}
                    onChange={(e) => setBuildVolumeX(e.target.value)}
                    className="input-field w-full text-center"
                    placeholder="X"
                  />
                  <input
                    type="number"
                    value={buildVolumeY}
                    onChange={(e) => setBuildVolumeY(e.target.value)}
                    className="input-field w-full text-center"
                    placeholder="Y"
                  />
                  <input
                    type="number"
                    value={buildVolumeZ}
                    onChange={(e) => setBuildVolumeZ(e.target.value)}
                    className="input-field w-full text-center"
                    placeholder="Z"
                  />
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="text-sm font-medium text-foreground">Nozzle Diameter (mm)</label>
                  <input
                    type="number"
                    step="0.1"
                    value={nozzleDiameter}
                    onChange={(e) => setNozzleDiameter(e.target.value)}
                    className="input-field mt-1 w-full"
                    placeholder="e.g. 0.4"
                  />
                </div>
                <div>
                  <label className="text-sm font-medium text-foreground">Cost per Hour (₹)</label>
                  <input
                    type="number"
                    step="1"
                    value={costPerHour}
                    onChange={(e) => setCostPerHour(e.target.value)}
                    className="input-field mt-1 w-full"
                    placeholder="e.g. 150"
                  />
                </div>
              </div>
              <div className="flex items-center gap-2 pt-2">
                <input
                  type="checkbox"
                  id="isAvailable"
                  checked={isAvailable}
                  onChange={(e) => setIsAvailable(e.target.checked)}
                  className="rounded border-border bg-muted focus:ring-primary"
                />
                <label htmlFor="isAvailable" className="text-sm font-medium text-foreground cursor-pointer">
                  Available for use
                </label>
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
                disabled={!name || !model || !costPerHour}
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
