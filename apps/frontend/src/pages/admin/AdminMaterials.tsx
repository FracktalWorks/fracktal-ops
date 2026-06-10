import { useState } from 'react';
import { useAdminStore } from '@/store/adminStore';
import { Plus, Pencil, Trash2, Database, X } from 'lucide-react';

export default function AdminMaterials() {
  const { materials, addMaterial, updateMaterial, deleteMaterial } = useAdminStore();
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [modalMode, setModalMode] = useState<'add' | 'edit'>('add');
  const [selectedMaterial, setSelectedMaterial] = useState<any>(null);

  // Form states
  const [name, setName] = useState('');
  const [colors, setColors] = useState('');
  const [density, setDensity] = useState('');
  const [pricePerGram, setPricePerGram] = useState('');
  const [description, setDescription] = useState('');

  const openAddModal = () => {
    setName('');
    setColors('White, Black, Gray');
    setDensity('1.24');
    setPricePerGram('8');
    setDescription('');
    setModalMode('add');
    setIsModalOpen(true);
  };

  const openEditModal = (material: any) => {
    setSelectedMaterial(material);
    setName(material.name);
    setColors(material.colors.join(', '));
    setDensity(material.density?.toString() || '');
    setPricePerGram(material.pricePerGram.toString());
    setDescription(material.description || '');
    setModalMode('edit');
    setIsModalOpen(true);
  };

  const handleSave = () => {
    const colorList = colors.split(',').map(c => c.trim()).filter(Boolean);
    const materialData = {
      name,
      colors: colorList,
      density: density ? parseFloat(density) : undefined,
      pricePerGram: parseFloat(pricePerGram) || 0,
      description: description || undefined,
    };

    if (modalMode === 'add') {
      addMaterial({
        id: crypto.randomUUID(),
        ...materialData,
      });
    } else {
      updateMaterial(selectedMaterial.id, materialData);
    }
    setIsModalOpen(false);
  };

  const handleDelete = (id: string) => {
    if (confirm("Are you sure you want to delete this material?")) {
      deleteMaterial(id);
    }
  };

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
        <button onClick={openAddModal} className="btn-primary">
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
                    <button 
                      onClick={() => openEditModal(material)}
                      className="p-2 rounded hover:bg-muted transition-colors"
                    >
                      <Pencil className="h-4 w-4 text-muted-foreground" />
                    </button>
                    <button 
                      onClick={() => handleDelete(material.id)}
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
              {modalMode === 'add' ? 'Add Material' : 'Edit Material'}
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
                disabled={!name || !pricePerGram}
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
