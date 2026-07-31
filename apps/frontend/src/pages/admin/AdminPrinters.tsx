import { useState } from 'react';
import { useAdminStore } from '@/store/adminStore';
import { Plus, Pencil, Trash2, Printer, Check, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog';
import { PageHeader } from '@/components/shared/PageHeader';
import { DataTable, type DataTableColumn } from '@/components/shared/DataTable';
import { PROCESS_FAMILIES, processFamilyLabel } from '@/config/processFamilies';
import type { PrinterOption } from '@/types/internal';

export default function AdminPrinters() {
  const { printers, addPrinter, updatePrinter, deletePrinter } = useAdminStore();
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [modalMode, setModalMode] = useState<'add' | 'edit'>('add');
  const [selectedPrinter, setSelectedPrinter] = useState<PrinterOption | null>(null);

  // Form states
  const [name, setName] = useState('');
  const [model, setModel] = useState('');
  const [buildVolumeX, setBuildVolumeX] = useState('');
  const [buildVolumeY, setBuildVolumeY] = useState('');
  const [buildVolumeZ, setBuildVolumeZ] = useState('');
  const [nozzleDiameter, setNozzleDiameter] = useState('');
  const [costPerHour, setCostPerHour] = useState('');
  const [family, setFamily] = useState(PROCESS_FAMILIES[0].value);
  const [isAvailable, setIsAvailable] = useState(true);

  const openAddModal = () => {
    setName('');
    setModel('');
    setBuildVolumeX('200');
    setBuildVolumeY('200');
    setBuildVolumeZ('200');
    setNozzleDiameter('0.4');
    setCostPerHour('150');
    setFamily(PROCESS_FAMILIES[0].value);
    setIsAvailable(true);
    setModalMode('add');
    setIsModalOpen(true);
  };

  const openEditModal = (printer: PrinterOption) => {
    setSelectedPrinter(printer);
    setName(printer.name);
    setModel(printer.model);
    setBuildVolumeX(printer.buildVolume[0].toString());
    setBuildVolumeY(printer.buildVolume[1].toString());
    setBuildVolumeZ(printer.buildVolume[2].toString());
    setNozzleDiameter(printer.nozzleDiameter.toString());
    setCostPerHour(printer.costPerHour.toString());
    setFamily(printer.family);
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
      family,
      isAvailable,
    };

    if (modalMode === 'add') {
      addPrinter({
        id: crypto.randomUUID(),
        ...printerData,
      });
    } else if (selectedPrinter) {
      updatePrinter(selectedPrinter.id, printerData);
    }
    setIsModalOpen(false);
  };

  const handleDelete = (id: string) => {
    if (confirm("Are you sure you want to delete this printer?")) {
      deletePrinter(id);
    }
  };

  const columns: DataTableColumn<PrinterOption>[] = [
    {
      key: 'printer',
      header: 'Printer',
      render: (printer) => (
        <>
          <p className="font-medium text-foreground">{printer.name}</p>
          <p className="text-xs text-muted-foreground">{printer.model}</p>
        </>
      ),
    },
    {
      key: 'buildVolume',
      header: 'Build Volume',
      render: (printer) => <span className="font-mono text-sm text-foreground">{printer.buildVolume.join(' × ')} mm</span>,
    },
    {
      key: 'nozzle',
      header: 'Nozzle',
      render: (printer) => <span className="font-mono text-foreground">{printer.nozzleDiameter}mm</span>,
    },
    {
      key: 'family',
      header: 'Process',
      render: (printer) => (
        <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold uppercase tracking-wider bg-primary/10 text-primary">
          {processFamilyLabel(printer.family)}
        </span>
      ),
    },
    {
      key: 'cost',
      header: 'Cost/Hour',
      render: (printer) => <span className="font-mono text-foreground">₹{printer.costPerHour}</span>,
    },
    {
      key: 'status',
      header: 'Status',
      render: (printer) => (
        <span
          className={cn(
            'inline-flex items-center gap-1 px-2 py-1 rounded-full text-xs font-medium',
            printer.isAvailable ? 'bg-success/10 text-success' : 'bg-muted text-muted-foreground'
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
      ),
    },
    {
      key: 'actions',
      header: 'Actions',
      align: 'right',
      render: (printer) => (
        <div className="flex justify-end gap-2">
          <button onClick={() => openEditModal(printer)} className="p-2 rounded hover:bg-muted transition-colors">
            <Pencil className="h-4 w-4 text-muted-foreground" />
          </button>
          <button onClick={() => handleDelete(printer.id)} className="p-2 rounded hover:bg-destructive/10 transition-colors">
            <Trash2 className="h-4 w-4 text-destructive" />
          </button>
        </div>
      ),
    },
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        icon={Printer}
        title="Printers"
        subtitle="Manage printer fleet and availability"
        actions={
          <button onClick={openAddModal} className="btn-primary">
            <Plus className="h-4 w-4" />
            Add Printer
          </button>
        }
      />

      <DataTable columns={columns} data={printers} getRowKey={(p) => p.id} emptyMessage="No printers yet." />

      <Dialog open={isModalOpen} onOpenChange={setIsModalOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>{modalMode === 'add' ? 'Add Printer' : 'Edit Printer'}</DialogTitle>
          </DialogHeader>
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
              <div>
                <label className="text-sm font-medium text-foreground">Process Family</label>
                <select value={family} onChange={(e) => setFamily(e.target.value)} className="input-field mt-1 w-full">
                  {PROCESS_FAMILIES.map((f) => (
                    <option key={f.value} value={f.value}>{f.label}</option>
                  ))}
                </select>
                <p className="text-xs text-muted-foreground mt-1">
                  A physical machine is always one process type — this determines which materials/processes it's compatible with at quote time.
                </p>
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
          <DialogFooter>
            <button onClick={() => setIsModalOpen(false)} className="btn-secondary">
              Cancel
            </button>
            <button onClick={handleSave} className="btn-primary" disabled={!name || !model || !costPerHour}>
              Save
            </button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
