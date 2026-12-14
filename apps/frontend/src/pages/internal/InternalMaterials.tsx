import { useState } from 'react';
import { toast } from '@/hooks/use-toast';
import { isAxiosError } from 'axios';
import { useAdminStore } from '@/store/adminStore';
import { useMaterialsQuery, useInvalidateReferenceData } from '@/hooks/useReferenceData';
import { Plus, Pencil, Trash2, Database, Layers, FlaskConical } from 'lucide-react';
import type { MaterialOption } from '@/types/customer';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog';
import { PageHeader } from '@/components/shared/PageHeader';
import { DataTable, type DataTableColumn } from '@/components/shared/DataTable';
import { PROCESS_FAMILIES, processFamilyLabel } from '@/config/processFamilies';
import { tidyColors } from '@/lib/materialColors';
import { extractErrorMessage } from '@/lib/api';

type Tab = 'fracktal' | 'generic';

// ─────────────────────────────────────────────────────────────
// Shared Add/Edit Modal
// ─────────────────────────────────────────────────────────────
interface MaterialModalProps {
  mode: 'add' | 'edit';
  initial?: MaterialOption | null;
  onSave: (data: Omit<MaterialOption, 'id'>) => void;
  onClose: () => void;
}

function MaterialModal({ mode, initial, onSave, onClose }: MaterialModalProps) {
  const [name, setName] = useState(initial?.name ?? '');
  const [colors, setColors] = useState(initial?.colors.join(', ') ?? 'White, Black, Gray');
  const [density, setDensity] = useState(initial?.density?.toString() ?? '');
  const [pricePerGram, setPricePerGram] = useState(initial?.pricePerGram?.toString() ?? '');
  const [description, setDescription] = useState(initial?.description ?? '');
  const [family, setFamily] = useState(initial?.family ?? PROCESS_FAMILIES[0].value);
  const [marginPercent, setMarginPercent] = useState(initial?.marginPercent?.toString() ?? '');
  const [pricePerArea, setPricePerArea] = useState(initial?.pricePerArea?.toString() ?? '');
  const [startupCostBase, setStartupCostBase] = useState(initial?.startupCostBase?.toString() ?? '');
  const [machineCostPerHour, setMachineCostPerHour] = useState(initial?.machineCostPerHour?.toString() ?? '');

  const handleSave = () => {
    // "white, White " is one colour (production had ['white', 'Black', 'Grey']).
    const colorList = tidyColors(colors.split(','));
    onSave({
      name,
      colors: colorList,
      density: density ? parseFloat(density) : undefined,
      pricePerGram: parseFloat(pricePerGram) || 0,
      description: description || undefined,
      family,
      marginPercent: marginPercent ? parseFloat(marginPercent) : undefined,
      pricePerArea: pricePerArea ? parseFloat(pricePerArea) : undefined,
      startupCostBase: startupCostBase ? parseFloat(startupCostBase) : undefined,
      machineCostPerHour: machineCostPerHour ? parseFloat(machineCostPerHour) : undefined,
    });
  };

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>{mode === 'add' ? 'Add Material' : 'Edit Material'}</DialogTitle>
        </DialogHeader>

        <div className="space-y-3">
          <div>
            <label className="text-sm font-medium text-foreground">Name</label>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="input-field mt-1 w-full"
              placeholder="e.g. PLA"
            />
          </div>
          <div>
            <label className="text-sm font-medium text-foreground">Colors (comma separated)</label>
            <p className="text-xs text-muted-foreground">
              The colours customers can choose for this material. Leave empty to offer the standard list. Colour doesn't change the price.
            </p>
            <input
              type="text"
              value={colors}
              onChange={(e) => setColors(e.target.value)}
              className="input-field mt-1 w-full"
              placeholder="e.g. White, Black, Gray"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="text-sm font-medium text-foreground">Density (g/cm³)</label>
              <input
                type="number"
                step="0.01"
                value={density}
                onChange={(e) => setDensity(e.target.value)}
                className="input-field mt-1 w-full"
                placeholder="e.g. 1.24"
              />
            </div>
            <div>
              <label className="text-sm font-medium text-foreground">Price per Gram (₹)</label>
              <input
                type="number"
                step="1"
                value={pricePerGram}
                onChange={(e) => setPricePerGram(e.target.value)}
                className="input-field mt-1 w-full"
                placeholder="e.g. 8"
              />
            </div>
          </div>
          <div>
            <label className="text-sm font-medium text-foreground">Description</label>
            <textarea
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="input-field mt-1 w-full h-20 resize-none"
              placeholder="Optional material description"
            />
          </div>
          <div>
            <label className="text-sm font-medium text-foreground">Process Family</label>
            <select value={family} onChange={(e) => setFamily(e.target.value)} className="input-field mt-1 w-full">
              {PROCESS_FAMILIES.map((f) => (
                <option key={f.value} value={f.value}>{f.label}</option>
              ))}
            </select>
            <p className="text-xs text-muted-foreground mt-1">
              Which process this material is used with — validated at quote time against the selected process.
            </p>
          </div>

          <div className="pt-1">
            <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground mb-2">
              Pricing overrides (optional — blank uses global defaults)
            </p>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="text-sm font-medium text-foreground">Margin (%)</label>
                <input
                  type="number"
                  step="0.1"
                  value={marginPercent}
                  onChange={(e) => setMarginPercent(e.target.value)}
                  className="input-field mt-1 w-full"
                  placeholder="e.g. 25"
                />
              </div>
              <div>
                <label className="text-sm font-medium text-foreground">Price per Area (₹/mm²)</label>
                <input
                  type="number"
                  step="0.001"
                  value={pricePerArea}
                  onChange={(e) => setPricePerArea(e.target.value)}
                  className="input-field mt-1 w-full"
                  placeholder="e.g. 0.01"
                />
              </div>
              <div>
                <label className="text-sm font-medium text-foreground">Startup Cost (₹/job)</label>
                <input
                  type="number"
                  step="1"
                  value={startupCostBase}
                  onChange={(e) => setStartupCostBase(e.target.value)}
                  className="input-field mt-1 w-full"
                  placeholder="e.g. 100"
                />
              </div>
              <div>
                <label className="text-sm font-medium text-foreground">Machine Cost (₹/hr)</label>
                <input
                  type="number"
                  step="1"
                  value={machineCostPerHour}
                  onChange={(e) => setMachineCostPerHour(e.target.value)}
                  className="input-field mt-1 w-full"
                  placeholder="e.g. 100"
                />
              </div>
            </div>
          </div>
        </div>

        <DialogFooter>
          <button onClick={onClose} className="btn-secondary">
            Cancel
          </button>
          <button onClick={handleSave} className="btn-primary" disabled={!name || !pricePerGram}>
            {mode === 'add' ? 'Add' : 'Save'}
          </button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

// ─────────────────────────────────────────────────────────────
// Shared Materials Table
// ─────────────────────────────────────────────────────────────
interface MaterialsTableProps {
  materials: MaterialOption[];
  onEdit: (material: MaterialOption) => void;
  onDelete: (id: string) => void;
  emptyLabel: string;
}

function MaterialsTable({ materials, onEdit, onDelete, emptyLabel }: MaterialsTableProps) {
  const columns: DataTableColumn<MaterialOption>[] = [
    { key: 'name', header: 'Material', render: (m) => <p className="font-medium text-foreground">{m.name}</p> },
    {
      key: 'colors',
      header: 'Colors',
      render: (m) => (
        <div className="flex flex-wrap gap-1">
          {m.colors.length === 0 && <span className="text-xs text-muted-foreground">Standard list</span>}
          {m.colors.slice(0, 4).map((color) => (
            <span key={color} className="px-2 py-0.5 rounded bg-muted text-xs text-muted-foreground">
              {color}
            </span>
          ))}
          {m.colors.length > 4 && (
            <span className="px-2 py-0.5 rounded bg-muted text-xs text-muted-foreground">+{m.colors.length - 4}</span>
          )}
        </div>
      ),
    },
    {
      key: 'family',
      header: 'Process',
      render: (m) => (
        <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold uppercase tracking-wider bg-primary/10 text-primary">
          {processFamilyLabel(m.family)}
        </span>
      ),
    },
    {
      key: 'density',
      header: 'Density',
      render: (m) => <span className="font-mono text-foreground">{m.density ? `${m.density.toFixed(2)} g/cm³` : '—'}</span>,
    },
    {
      key: 'price',
      header: 'Price/gram',
      render: (m) => <span className="font-mono text-foreground">₹{m.pricePerGram.toFixed(2)}</span>,
    },
    {
      key: 'description',
      header: 'Description',
      render: (m) => <span className="text-sm text-muted-foreground">{m.description || '-'}</span>,
    },
    {
      key: 'actions',
      header: 'Actions',
      align: 'right',
      render: (m) => (
        <div className="flex justify-end gap-2">
          <button onClick={() => onEdit(m)} className="p-2 rounded hover:bg-muted transition-colors" title="Edit">
            <Pencil className="h-4 w-4 text-muted-foreground" />
          </button>
          <button onClick={() => onDelete(m.id)} className="p-2 rounded hover:bg-destructive/10 transition-colors" title="Delete">
            <Trash2 className="h-4 w-4 text-destructive" />
          </button>
        </div>
      ),
    },
  ];

  return (
    <DataTable
      columns={columns}
      data={materials}
      getRowKey={(m) => m.id}
      emptyMessage={`No materials yet. ${emptyLabel}`}
    />
  );
}

// ─────────────────────────────────────────────────────────────
// Main Page
// ─────────────────────────────────────────────────────────────
export default function InternalMaterials() {
  // "Fracktal Materials" tab is real, DB-backed reference data — migrated
  // to useReferenceData.ts's react-query hook (was adminStore.ts's own
  // fetch). "Generic Materials" has no backend route at all (adminStore.ts's
  // comment confirms: "manually entered, local store") so it stays on
  // adminStore.ts entirely — useReferenceData.ts has no equivalent for it.
  const { data: materials = [] } = useMaterialsQuery();
  const { invalidateMaterials } = useInvalidateReferenceData();
  const {
    addMaterial,
    updateMaterial,
    deleteMaterial,
    genericMaterials,
    addGenericMaterial,
    updateGenericMaterial,
    deleteGenericMaterial,
  } = useAdminStore();

  const [activeTab, setActiveTab] = useState<Tab>('fracktal');

  // Modal state — shared by both tabs
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [modalMode, setModalMode] = useState<'add' | 'edit'>('add');
  const [selectedMaterial, setSelectedMaterial] = useState<MaterialOption | null>(null);

  // ── Fracktal handlers ──────────────────────────────────────
  const handleFracktalAdd = () => {
    setSelectedMaterial(null);
    setModalMode('add');
    setIsModalOpen(true);
  };

  const handleFracktalEdit = (material: MaterialOption) => {
    setSelectedMaterial(material);
    setModalMode('edit');
    setIsModalOpen(true);
  };

  const handleFracktalSave = async (data: Omit<MaterialOption, 'id'>) => {
    try {
      if (modalMode === 'add') {
        await addMaterial({ id: crypto.randomUUID(), ...data });
      } else if (selectedMaterial) {
        await updateMaterial(selectedMaterial.id, data);
      }
      invalidateMaterials();
      setIsModalOpen(false);
    } catch (err) {
      toast({
        title: modalMode === 'add' ? 'Cannot add material' : 'Cannot update material',
        // A 422 from Pydantic (e.g. a fractional pricePerGram, which the
        // backend types as int) has an array `detail`; rendering it raw
        // crashes the toast, so flatten it to text.
        description: extractErrorMessage(err, 'An unexpected error occurred while saving the material.'),
        variant: 'destructive',
      });
    }
  };

  const handleFracktalDelete = async (id: string) => {
    if (confirm('Are you sure you want to delete this material?')) {
      try {
        await deleteMaterial(id);
        invalidateMaterials();
      } catch (err) {
        if (isAxiosError(err) && err.response?.data?.detail) {
          toast({
            title: 'Cannot delete material',
            description: err.response.data.detail,
            variant: 'destructive',
          });
        } else {
          toast({
            title: 'Delete failed',
            description: 'An unexpected error occurred while deleting the material.',
            variant: 'destructive',
          });
        }
      }
    }
  };

  // ── Generic handlers ───────────────────────────────────────
  const handleGenericAdd = () => {
    setSelectedMaterial(null);
    setModalMode('add');
    setIsModalOpen(true);
  };

  const handleGenericEdit = (material: MaterialOption) => {
    setSelectedMaterial(material);
    setModalMode('edit');
    setIsModalOpen(true);
  };

  const handleGenericSave = (data: Omit<MaterialOption, 'id'>) => {
    if (modalMode === 'add') {
      addGenericMaterial({ id: crypto.randomUUID(), ...data });
    } else if (selectedMaterial) {
      updateGenericMaterial(selectedMaterial.id, data);
    }
    setIsModalOpen(false);
  };

  const handleGenericDelete = (id: string) => {
    if (confirm('Are you sure you want to delete this material?')) {
      deleteGenericMaterial(id);
    }
  };

  // ── Derived values ─────────────────────────────────────────
  const isFracktal = activeTab === 'fracktal';
  const onAdd = isFracktal ? handleFracktalAdd : handleGenericAdd;
  const onSave = isFracktal ? handleFracktalSave : handleGenericSave;

  return (
    <div className="space-y-6">
      <PageHeader
        icon={Database}
        title="Materials"
        subtitle="Configure materials and their pricing parameters"
        actions={
          <button onClick={onAdd} className="btn-primary">
            <Plus className="h-4 w-4" />
            Add Material
          </button>
        }
      />

      {/* ── Tab Switcher ── */}
      <div className="flex gap-1 rounded-lg border border-border bg-muted/30 p-1 w-fit">
        <button
          onClick={() => setActiveTab('fracktal')}
          className={`flex items-center gap-2 rounded-md px-4 py-2 text-sm font-medium transition-all ${
            activeTab === 'fracktal'
              ? 'bg-primary text-primary-foreground'
              : 'text-muted-foreground hover:text-foreground hover:bg-muted/50'
          }`}
        >
          <Layers className="h-4 w-4" />
          Fracktal Materials
          <span
            className={`ml-1 rounded-full px-1.5 py-0.5 text-xs font-bold ${
              activeTab === 'fracktal' ? 'bg-primary-foreground/20 text-primary-foreground' : 'bg-muted text-muted-foreground'
            }`}
          >
            {materials.length}
          </span>
        </button>
        <button
          onClick={() => setActiveTab('generic')}
          className={`flex items-center gap-2 rounded-md px-4 py-2 text-sm font-medium transition-all ${
            activeTab === 'generic'
              ? 'bg-primary text-primary-foreground'
              : 'text-muted-foreground hover:text-foreground hover:bg-muted/50'
          }`}
        >
          <FlaskConical className="h-4 w-4" />
          Generic Materials
          <span
            className={`ml-1 rounded-full px-1.5 py-0.5 text-xs font-bold ${
              activeTab === 'generic' ? 'bg-primary-foreground/20 text-primary-foreground' : 'bg-muted text-muted-foreground'
            }`}
          >
            {genericMaterials.length}
          </span>
        </button>
      </div>

      {/* ── Fracktal Materials Table ── */}
      {activeTab === 'fracktal' && (
        <MaterialsTable
          materials={materials}
          onEdit={handleFracktalEdit}
          onDelete={handleFracktalDelete}
          emptyLabel="Click Add Material to get started."
        />
      )}

      {/* ── Generic Materials Table ── */}
      {activeTab === 'generic' && (
        <MaterialsTable
          materials={genericMaterials}
          onEdit={handleGenericEdit}
          onDelete={handleGenericDelete}
          emptyLabel="Click Add Material to add a generic material."
        />
      )}

      {/* ── Modal ── */}
      {isModalOpen && (
        <MaterialModal
          mode={modalMode}
          initial={modalMode === 'edit' ? selectedMaterial : null}
          onSave={onSave}
          onClose={() => setIsModalOpen(false)}
        />
      )}
    </div>
  );
}
