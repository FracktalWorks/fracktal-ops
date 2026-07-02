import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useProjectStore, type SavedProject } from '@/store/projectStore';
import { useCustomerJobStore } from '@/store/customerJobStore';
import { useUIStore } from '@/store/uiStore';
import { cn } from '@/lib/utils';
import {
  FolderOpen,
  Trash2,
  Pencil,
  Check,
  X,
  Clock,
  Package,
  Palette,
  Upload,
  ChevronRight,
  FileText,
  ShoppingCart,
} from 'lucide-react';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';

function ProjectCard({ project }: { project: SavedProject }) {
  const navigate = useNavigate();
  const { updateProject, removeProject, deleteFromBackend, setActiveSessionProject } = useProjectStore();
  const { addNotification } = useUIStore();
  const [editing, setEditing] = useState(false);
  const [editName, setEditName] = useState(project.name);
  const [isDeleteOpen, setIsDeleteOpen] = useState(false);

  const handleSaveName = (e?: React.MouseEvent | React.KeyboardEvent) => {
    e?.stopPropagation();
    if (editName.trim()) {
      updateProject(project.id, { name: editName.trim() });
    }
    setEditing(false);
  };

  const handleDelete = async () => {
    await deleteFromBackend(project.id);
    removeProject(project.id);
    addNotification({ type: 'success', title: 'Project removed', message: project.name });
  };

  const handleEditConfig = (e: React.MouseEvent) => {
    e.stopPropagation();
    setActiveSessionProject(project.id);
    navigate('/');
  };

  const handlePlaceOrder = (e: React.MouseEvent) => {
    e.stopPropagation();

    if (!project.items || project.items.length === 0) {
      addNotification({
        type: 'error',
        title: 'Empty Project',
        message: 'This project has no parts to order. Please upload parts first.',
      });
      return;
    }

    if (project.status !== 'quoted') {
      addNotification({
        type: 'error',
        title: 'Action Not Allowed',
        message: project.status === 'ordered'
          ? 'This project has already been ordered.'
          : project.status === 'needs_help' || project.status === 'in_review'
          ? 'This project is currently under review by our support team.'
          : 'Please configure and confirm this project on the Home Page first.',
      });
      return;
    }

    // Convert SavedProjectItem to CartItem
    const cartItems = project.items.map((item) => {
      const uPrice = item.unitPrice || 100; // default minimum price
      const tPrice = item.totalPrice || (uPrice * item.quantity);
      const itemId = item.id || crypto.randomUUID();

      return {
        jobItemId: itemId,
        jobItem: {
          id: itemId,
          file: {
            id: itemId,
            name: item.fileName.endsWith('.stl') || item.fileName.endsWith('.step') || item.fileName.endsWith('.stp') ? item.fileName : item.fileName + '.stl',
            size: 0,
            type: '.stl',
            url: item.fileUrl || '',
            uploadedAt: new Date(project.savedAt),
            volumeMm3: 0,
            surfaceAreaMm2: 0,
            boundingBox: [0, 0, 0] as [number, number, number],
            triangleCount: 0,
            isManifold: true,
            geometryHash: '',
            analysisStatus: 'ready' as const,
          },
          config: {
            materialId: item.materialName || 'PLA',
            color: item.color || 'White',
            infillPercent: item.infillPercent ?? 20,
            infillOptionId: null,
            precisionId: '2',
            precisionOptionId: null,
            quantity: item.quantity || 1,
            applicationCategoryId: item.applicationCategory || null,
            subApplicationId: item.subApplication || null,
            selectedProcessKey: item.processName || null,
            fileUrl: item.fileUrl,
          },
          viewer: {
            units: 'mm' as const,
            lastOrientation: 'FRONT' as const,
            isWireframe: false,
          },
          revision: 1,
          existsInLibrary: true,
          addedAt: new Date(project.savedAt),
          pricing: {
            unitPrice: uPrice,
            totalPrice: tPrice,
            breakdown: { materialCost: 0, printingCost: 0, finishingCost: 0 },
            estimatedDays: 3,
          },
        },
        quantity: item.quantity,
        unitPrice: uPrice,
        totalPrice: tPrice,
        addedToCartAt: new Date(),
      };
    });

    // Populate current job
    useCustomerJobStore.setState({
      currentJob: {
        id: project.id,
        status: 'configuring',
        items: cartItems.map(c => c.jobItem),
        createdAt: new Date(project.savedAt),
        updatedAt: new Date(),
      }
    });

    // Populate cart
    useCustomerJobStore.getState().clearCart();
    useCustomerJobStore.setState({
      cart: cartItems
    });

    // Set active session project
    setActiveSessionProject(project.id);

    // Navigate to checkout
    navigate('/checkout');
    addNotification({
      type: 'success',
      title: 'Proceeding to checkout',
      message: `Loaded ${project.name} parts into your cart.`,
    });
  };

  const savedDate = new Date(project.savedAt).toLocaleDateString('en-IN', {
    day: '2-digit', month: 'short', year: 'numeric',
  });

  const statusConfig = {
    configuring: { label: 'Draft', className: 'text-gray-400 bg-gray-500/10 border-gray-500/20' },
    ordered: { label: 'Ordered', className: 'text-emerald-400 bg-emerald-500/10 border-emerald-500/20' },
    quoted: { label: 'Quoted', className: 'text-violet-400 bg-violet-500/10 border-violet-500/20' },
    in_review: { label: 'In Review', className: 'text-blue-400 bg-blue-500/10 border-blue-500/20' },
    needs_help: { label: 'Needs Help', className: 'text-amber-400 bg-amber-500/10 border-amber-500/20' },
  }[project.status || 'configuring'];

  return (
    <div 
      onClick={handleEditConfig}
      className="group relative bg-[#111] border border-[#222] rounded-2xl overflow-hidden hover:border-[#333] cursor-pointer transition-all duration-300 hover:shadow-[0_0_30px_rgba(0,0,0,0.4)] flex flex-col h-full"
    >
      <div className="p-5 flex flex-col flex-1">
        {/* Header */}
        <div className="flex items-start justify-between gap-3 mb-4">
          <div className="flex items-center gap-2.5 min-w-0 flex-1">
            <div className="h-8 w-8 rounded-lg bg-primary/15 flex items-center justify-center shrink-0">
              <FolderOpen className="h-4 w-4 text-primary" />
            </div>
            {editing ? (
              <div className="flex items-center gap-1.5 flex-1 min-w-0" onClick={(e) => e.stopPropagation()}>
                <input
                  autoFocus
                  value={editName}
                  onChange={(e) => setEditName(e.target.value)}
                  onKeyDown={(e) => { if (e.key === 'Enter') handleSaveName(); if (e.key === 'Escape') setEditing(false); }}
                  className="flex-1 bg-[#1a1a1a] border border-primary/50 rounded px-2 py-0.5 text-xs text-white focus:outline-none"
                />
                <button onClick={(e) => handleSaveName(e)} className="text-emerald-400 hover:text-emerald-300 transition-colors">
                  <Check className="h-4 w-4" />
                </button>
                <button onClick={(e) => { e.stopPropagation(); setEditing(false); }} className="text-gray-500 hover:text-gray-300 transition-colors">
                  <X className="h-4 w-4" />
                </button>
              </div>
            ) : (
              <div className="flex items-center gap-1.5 min-w-0 flex-1">
                <span className="text-sm font-semibold text-white truncate">{project.name}</span>
                <button
                  onClick={(e) => { e.stopPropagation(); setEditing(true); }}
                  className="p-1 rounded hover:bg-neutral-800 text-gray-500 hover:text-gray-300 transition-colors shrink-0"
                >
                  <Pencil className="h-3 w-3" />
                </button>
              </div>
            )}
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {project.status && project.status !== 'needs_help' && (
              <span className={cn("text-[9px] font-semibold px-2 py-0.5 rounded-full border", statusConfig.className)}>
                {statusConfig.label}
              </span>
            )}
            <button
              onClick={(e) => { e.stopPropagation(); setIsDeleteOpen(true); }}
              className="p-1 rounded hover:bg-red-500/15 text-gray-600 hover:text-red-400 transition-all shrink-0"
              title="Delete Project"
            >
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        {/* Parts List Summary */}
        <div className="space-y-2 mb-5">
          <p className="text-[10px] font-semibold uppercase tracking-wider text-gray-500">Parts List</p>
          <div className="space-y-1.5 max-h-32 overflow-y-auto pr-1">
            {project.items?.slice(0, 3).map((item, idx) => (
              <div key={item.id || idx} className="flex items-center justify-between gap-3 text-xs bg-[#171717] px-3 py-2 rounded-lg border border-[#222]">
                <div className="flex items-center gap-2 min-w-0">
                  <FileText className="h-3.5 w-3.5 text-gray-500 shrink-0" />
                  <span className="font-mono text-gray-300 truncate" title={item.fileName}>
                    {item.fileName}
                  </span>
                </div>
                <div className="flex items-center gap-2 shrink-0 text-[10px]">
                  {item.materialName && (
                    <span className="text-gray-500 bg-[#222] px-1.5 py-0.5 rounded font-medium">
                      {item.materialName}
                    </span>
                  )}
                  <span className="text-primary font-semibold">
                    x{item.quantity}
                  </span>
                </div>
              </div>
            ))}
            {project.items?.length > 3 && (
              <div className="text-[10px] text-gray-500 text-center font-medium py-1">
                + {project.items.length - 3} more {project.items.length - 3 === 1 ? 'part' : 'parts'}
              </div>
            )}
            {(!project.items || project.items.length === 0) && (
              <div className="text-xs text-gray-600 italic py-2 text-center bg-[#171717] rounded-lg border border-[#222]">
                No parts in this project
              </div>
            )}
          </div>
        </div>

        {/* Date & Price Footer */}
        <div className="flex items-end justify-between mt-auto pt-3 border-t border-[#1e1e1e] text-xs">
          <div className="flex items-center gap-1 text-[10px] text-gray-500">
            <Clock className="h-3 w-3" />
            {savedDate}
          </div>
          {project.status === 'quoted' || project.status === 'ordered' ? (
            project.totalPrice != null && project.totalPrice > 0 && (
              <div className="flex flex-col items-end">
                <span className="text-[9px] uppercase tracking-wider text-gray-500">Total Price</span>
                <span className="font-mono font-bold text-cyan-300 text-base">
                  ₹{project.totalPrice.toLocaleString('en-IN', { minimumFractionDigits: 0, maximumFractionDigits: 0 })}
                </span>
              </div>
            )
          ) : (
            <div className="flex flex-col items-end">
              <span className="text-[9px] uppercase tracking-wider text-gray-500">Status</span>
              <span className="font-semibold text-gray-400 text-sm mt-0.5">
                {project.status === 'needs_help' || project.status === 'in_review' ? 'Awaiting Quote' : 'Draft'}
              </span>
            </div>
          )}
        </div>
      </div>

      {/* Action Buttons */}
      <div className="grid grid-cols-2 border-t border-[#222] bg-[#141414]">
        <button
          onClick={handlePlaceOrder}
          disabled={project.status !== 'quoted'}
          className={cn(
            "flex items-center justify-center gap-2 py-3 text-xs font-semibold transition-all",
            (() => {
              if (project.status === 'quoted') {
                return "bg-emerald-600 hover:bg-emerald-500 text-white hover:shadow-[0_0_12px_rgba(16,185,129,0.2)] border-r border-[#222]";
              }
              if (project.status === 'ordered') {
                return "bg-emerald-500/10 text-emerald-400/80 cursor-default border-r border-[#222]";
              }
              if (project.status === 'needs_help') {
                return "bg-amber-500/10 text-amber-400/80 cursor-default border-r border-[#222]";
              }
              if (project.status === 'in_review') {
                return "bg-blue-500/10 text-blue-400/80 cursor-default border-r border-[#222]";
              }
              return "bg-[#111] text-gray-600 cursor-not-allowed border-r border-[#222]";
            })()
          )}
          title={
            project.status === 'quoted'
              ? "Place Order"
              : project.status === 'needs_help'
              ? "Awaiting Help - support team has been notified"
              : project.status === 'in_review'
              ? "Under Review - support team is analyzing your project"
              : project.status === 'ordered'
              ? "Order Completed - project already ordered"
              : "Please configure and confirm this project on the Home Page first"
          }
        >
          {(() => {
            if (project.status === 'ordered') {
              return (
                <>
                  <Check className="h-3.5 w-3.5 shrink-0" />
                  Ordered
                </>
              );
            }
            if (project.status === 'needs_help') {
              return (
                <>
                  <Clock className="h-3.5 w-3.5 text-amber-400 animate-pulse shrink-0" />
                  Awaiting Help
                </>
              );
            }
            if (project.status === 'in_review') {
              return (
                <>
                  <Clock className="h-3.5 w-3.5 text-blue-400 animate-pulse shrink-0" />
                  In Review
                </>
              );
            }
            return (
              <>
                <ShoppingCart className="h-3.5 w-3.5 shrink-0" />
                Place Order
              </>
            );
          })()}
        </button>

        <button
          onClick={handleEditConfig}
          className="flex items-center justify-center gap-2 py-3 text-xs font-semibold bg-primary/10 hover:bg-primary text-primary hover:text-primary-foreground transition-all"
        >
          <Palette className="h-3.5 w-3.5" />
          Configure
        </button>
      </div>

      <AlertDialog open={isDeleteOpen} onOpenChange={setIsDeleteOpen}>
        <AlertDialogContent className="bg-[#111] border-[#222] text-white" onClick={(e) => e.stopPropagation()}>
          <AlertDialogHeader>
            <AlertDialogTitle className="text-white">Are you sure you want to delete this project?</AlertDialogTitle>
            <AlertDialogDescription className="text-gray-400">
              This action cannot be undone. This will permanently delete the project and all associated files.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel 
              className="border-[#333] hover:bg-[#222] text-white bg-transparent" 
              onClick={(e) => { e.stopPropagation(); setIsDeleteOpen(false); }}
            >
              Cancel
            </AlertDialogCancel>
            <AlertDialogAction
              onClick={async (e) => {
                e.stopPropagation();
                await handleDelete();
                setIsDeleteOpen(false);
              }}
              className="bg-destructive hover:bg-destructive/90 text-white"
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

export default function ProjectsPage() {
  const navigate = useNavigate();
  const { projects } = useProjectStore();

  return (
    <div className="min-h-screen bg-[#0a0a0a] pb-16">
      {/* Header */}
      <div className="bg-[#111] border-b border-[#222] sticky top-0 z-30">
        <div className="max-w-7xl mx-auto px-4 py-4 flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-bold text-white">My Projects</h1>
            <p className="text-sm text-gray-400 mt-0.5">
              Saved sessions and parts needing review
            </p>
          </div>
        </div>
      </div>

      <div className="max-w-7xl mx-auto px-4 py-8">
        {projects.length === 0 ? (
          /* Empty state */
          <div className="flex flex-col items-center justify-center py-24 text-center">
            <div className="w-20 h-20 rounded-full bg-[#1a1a1a] flex items-center justify-center mb-5">
              <FolderOpen className="h-10 w-10 text-gray-600" />
            </div>
            <h2 className="text-lg font-semibold text-white mb-2">No projects yet</h2>
            <p className="text-sm text-gray-500 mb-6 max-w-xs">
              Upload a 3D file, configure it, and click <strong className="text-gray-300">Get Help</strong> to save it here.
            </p>
            <button
              onClick={() => navigate('/')}
              className="flex items-center gap-2 px-5 py-2.5 bg-primary text-primary-foreground rounded-lg font-semibold hover:opacity-90 transition-all"
            >
              <Upload className="h-4 w-4" />
              Upload Files
              <ChevronRight className="h-4 w-4" />
            </button>
          </div>
        ) : (
          /* Single grid of projects */
          <div className="grid grid-cols-1 gap-6 md:grid-cols-2 xl:grid-cols-3">
            {projects.map((project) => (
              <ProjectCard key={project.id} project={project} />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
