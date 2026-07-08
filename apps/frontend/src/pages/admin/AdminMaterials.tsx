import { useState } from 'react';
import { useAdminStore } from '@/store/adminStore';
import { Plus, Pencil, Trash2, Database, X, Layers, FlaskConical } from 'lucide-react';
import type { MaterialOption } from '@/types/customer';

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
  const [marginPercent, setMarginPercent] = useState(initial?.marginPercent?.toString() ?? '');
  const [pricePerArea, setPricePerArea] = useState(initial?.pricePerArea?.toString() ?? '');
  const [startupCostBase, setStartupCostBase] = useState(initial?.startupCostBase?.toString() ?? '');
  const [printerCostPerHour, setPrinterCostPerHour] = useState(initial?.printerCostPerHour?.toString() ?? '');

  const handleSave = () => {
    const colorList = colors.split(',').map((c) => c.trim()).filter(Boolean);
    onSave({
      name,
      colors: colorList,
      density: density ? parseFloat(density) : undefined,
      pricePerGram: parseFloat(pricePerGram) || 0,
      description: description || undefined,
      marginPercent: marginPercent ? parseFloat(marginPercent) : undefined,
      pricePerArea: pricePerArea ? parseFloat(pricePerArea) : undefined,
      startupCostBase: startupCostBase ? parseFloat(startupCostBase) : undefined,
      printerCostPerHour: printerCostPerHour ? parseFloat(printerCostPerHour) : undefined,
    });
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
      <div className="card-industrial w-full max-w-md p-6 space-y-4 relative bg-background border border-border rounded-xl shadow-2xl">
        <button
          onClick={onClose}
          className="absolute top-4 right-4 text-muted-foreground hover:text-foreground transition-colors"
        >
          <X className="h-5 w-5" />
        </button>

        <h2 className="text-xl font-bold text-foreground">
          {mode === 'add' ? 'Add Material' : 'Edit Material'}
        </h2>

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
                <label className="text-sm font-medium text-foreground">Printer Cost (₹/hr)</label>
                <input
                  type="number"
                  step="1"
                  value={printerCostPerHour}
                  onChange={(e) => setPrinterCostPerHour(e.target.value)}
                  className="input-field mt-1 w-full"
                  placeholder="e.g. 100"
                />
              </div>
            </div>
          </div>
        </div>

        <div className="flex justify-end gap-2 pt-2">
          <button onClick={onClose} className="btn-secondary">
            Cancel
          </button>
          <button
            onClick={handleSave}
            className="btn-primary"
            disabled={!name || !pricePerGram}
          >
            {mode === 'add' ? 'Add' : 'Save'}
          </button>
        </div>
      </div>
    </div>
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
  return (
    <div className="card-industrial overflow-hidden animate-fade-in">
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
                  <button
                    onClick={() => onEdit(material)}
                    className="p-2 rounded hover:bg-muted transition-colors"
                    title="Edit"
                  >
                    <Pencil className="h-4 w-4 text-muted-foreground" />
                  </button>
                  <button
                    onClick={() => onDelete(material.id)}
                    className="p-2 rounded hover:bg-destructive/10 transition-colors"
                    title="Delete"
                  >
                    <Trash2 className="h-4 w-4 text-destructive" />
                  </button>
                </div>
              </td>
            </tr>
          ))}
          {materials.length === 0 && (
            <tr>
              <td colSpan={6} className="px-6 py-16 text-center text-muted-foreground">
                No materials yet.{' '}
                <span className="text-primary font-medium">{emptyLabel}</span>
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────
// Main Page
// ─────────────────────────────────────────────────────────────
export default function AdminMaterials() {
  const {
    materials,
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

  const handleFracktalSave = (data: Omit<MaterialOption, 'id'>) => {
    if (modalMode === 'add') {
      addMaterial({ id: crypto.randomUUID(), ...data });
    } else if (selectedMaterial) {
      updateMaterial(selectedMaterial.id, data);
    }
    setIsModalOpen(false);
  };

  const handleFracktalDelete = (id: string) => {
    if (confirm('Are you sure you want to delete this material?')) {
      deleteMaterial(id);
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
      {/* ── Header ── */}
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
        <button onClick={onAdd} className="btn-primary">
          <Plus className="h-4 w-4" />
          Add Material
        </button>
      </div>

      {/* ── Tab Switcher ── */}
      <div className="flex gap-1 rounded-lg border border-border bg-muted/30 p-1 w-fit">
        <button
          onClick={() => setActiveTab('fracktal')}
          className={`flex items-center gap-2 rounded-md px-4 py-2 text-sm font-medium transition-all ${
            activeTab === 'fracktal'
              ? 'bg-primary text-primary-foreground shadow-sm'
              : 'text-muted-foreground hover:text-foreground hover:bg-muted/50'
          }`}
        >
          <Layers className="h-4 w-4" />
          Fracktal Materials
          <span
            className={`ml-1 rounded-full px-1.5 py-0.5 text-xs font-bold ${
              activeTab === 'fracktal'
                ? 'bg-primary-foreground/20 text-primary-foreground'
                : 'bg-muted text-muted-foreground'
            }`}
          >
            {materials.length}
          </span>
        </button>
        <button
          onClick={() => setActiveTab('generic')}
          className={`flex items-center gap-2 rounded-md px-4 py-2 text-sm font-medium transition-all ${
            activeTab === 'generic'
              ? 'bg-primary text-primary-foreground shadow-sm'
              : 'text-muted-foreground hover:text-foreground hover:bg-muted/50'
          }`}
        >
          <FlaskConical className="h-4 w-4" />
          Generic Materials
          <span
            className={`ml-1 rounded-full px-1.5 py-0.5 text-xs font-bold ${
              activeTab === 'generic'
                ? 'bg-primary-foreground/20 text-primary-foreground'
                : 'bg-muted text-muted-foreground'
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
