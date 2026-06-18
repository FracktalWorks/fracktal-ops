import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useProjectStore, type SavedProject, type ProjectStatus } from '@/store/projectStore';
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
  Layers,
  Palette,
  Upload,
  ChevronRight,
  HelpCircle,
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

  const handleSaveName = () => {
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

  const savedDate = new Date(project.savedAt).toLocaleDateString('en-IN', {
    day: '2-digit', month: 'short', year: 'numeric',
  });

  return (
    <div 
      onClick={() => navigate(`/projects/${project.id}`)}
      className="group relative bg-[#111] border border-[#222] rounded-2xl overflow-hidden hover:border-[#333] cursor-pointer transition-all duration-300 hover:shadow-[0_0_30px_rgba(0,0,0,0.4)] flex flex-col h-full"
    >
      <div className="p-5 flex flex-col flex-1">
        {/* Header */}
        <div className="flex items-start justify-between gap-3 mb-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="h-8 w-8 rounded-lg bg-primary/15 flex items-center justify-center shrink-0">
              <FolderOpen className="h-4 w-4 text-primary" />
            </div>
            {editing ? (
              <div className="flex items-center gap-1.5 flex-1 min-w-0">
                <input
                  autoFocus
                  value={editName}
                  onChange={(e) => setEditName(e.target.value)}
                  onKeyDown={(e) => { if (e.key === 'Enter') handleSaveName(); if (e.key === 'Escape') setEditing(false); }}
                  onClick={(e) => e.stopPropagation()}
                  className="flex-1 bg-[#1a1a1a] border border-primary/50 rounded px-2 py-0.5 text-sm text-white focus:outline-none"
                />
                <button onClick={(e) => { e.stopPropagation(); handleSaveName(); }} className="text-emerald-400 hover:text-emerald-300 transition-colors">
                  <Check className="h-4 w-4" />
                </button>
                <button onClick={(e) => { e.stopPropagation(); setEditing(false); }} className="text-gray-500 hover:text-gray-300 transition-colors">
                  <X className="h-4 w-4" />
                </button>
              </div>
            ) : (
              <button
                onClick={(e) => { e.stopPropagation(); setEditing(true); }}
                className="flex items-center gap-1.5 group/name min-w-0"
              >
                <span className="text-sm font-semibold text-white truncate">{project.name}</span>
                <Pencil className="h-3 w-3 text-gray-600 opacity-0 group-hover/name:opacity-100 transition-opacity shrink-0" />
              </button>
            )}
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            <button
              onClick={handleEditConfig}
              title="Edit in Quote page"
              className="p-1 rounded hover:bg-primary/15 text-gray-600 hover:text-primary transition-all opacity-0 group-hover:opacity-100"
            >
              <Palette className="h-3.5 w-3.5" />
            </button>
            <button
              onClick={(e) => { e.stopPropagation(); setIsDeleteOpen(true); }}
              className="p-1 rounded hover:bg-red-500/15 text-gray-600 hover:text-red-400 transition-all opacity-0 group-hover:opacity-100"
            >
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        {/* Item Count & Rate */}
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3 mt-auto">
          <div className="flex items-center gap-1.5 px-2 py-1 bg-[#1a1a1a] rounded text-xs text-gray-400">
            <Package className="h-3.5 w-3.5" />
            <span>{project.items?.length || 0} Parts</span>
          </div>
          {project.totalPrice != null && project.totalPrice > 0 && (
            <div className="text-sm font-mono font-semibold text-cyan-300">
              ₹{project.totalPrice.toLocaleString('en-IN', { minimumFractionDigits: 0, maximumFractionDigits: 0 })}
            </div>
          )}
        </div>

        {/* Date footer */}
        <div className="flex items-end justify-between mt-4 pt-3 border-t border-[#1e1e1e]">
          <div className="flex items-center gap-1 text-[10px] text-gray-600">
            <Clock className="h-3 w-3" />
            {savedDate}
          </div>
        </div>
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
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
            {projects.map((project) => (
              <ProjectCard key={project.id} project={project} />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
