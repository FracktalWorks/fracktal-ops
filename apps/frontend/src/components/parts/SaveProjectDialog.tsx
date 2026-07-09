import { FolderOpen, FolderPlus, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import type { SavedProject } from '@/store/projectStore';

interface SaveProjectDialogProps {
  existingProject: SavedProject;
  onAddToExisting: () => void;
  onCreateNew: () => void;
  onDismiss: () => void;
}

/**
 * Shown when the user imports a new file while a session project already exists.
 * Lets them choose whether to add the new part to the existing project or start fresh.
 */
export function SaveProjectDialog({
  existingProject,
  onAddToExisting,
  onCreateNew,
  onDismiss,
}: SaveProjectDialogProps) {
  return (
    /* Backdrop */
    <div className="fixed inset-0 z-[60] flex items-center justify-center">
      <div
        className="absolute inset-0 bg-black/70 backdrop-blur-sm"
        onClick={onDismiss}
      />

      {/* Modal card */}
      <div className="relative z-10 w-full max-w-sm mx-4 bg-card border border-border rounded-2xl shadow-elevated overflow-hidden">
        {/* Header */}
        <div className="flex items-start justify-between p-5 border-b border-border">
          <div>
            <h2 className="text-base font-semibold text-foreground">Add to Project?</h2>
            <p className="text-xs text-muted-foreground mt-0.5">
              You already have a project in this session.
            </p>
          </div>
          <button
            onClick={onDismiss}
            className="p-1.5 rounded-lg hover:bg-secondary text-muted-foreground hover:text-foreground transition-colors"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Options */}
        <div className="p-4 space-y-3">
          {/* Add to existing */}
          <button
            onClick={onAddToExisting}
            className={cn(
              'w-full flex items-center gap-3 p-3.5 rounded-xl border text-left transition-all duration-200 shadow-sm',
              'bg-secondary/40 border-border hover:border-primary/50 hover:bg-primary/5',
              'hover:shadow-[0_0_12px_rgba(var(--primary-rgb),0.12)]'
            )}
          >
            <div className="h-9 w-9 rounded-lg bg-primary/15 flex items-center justify-center shrink-0">
              <FolderOpen className="h-4.5 w-4.5 text-primary" style={{ width: 18, height: 18 }} />
            </div>
            <div className="min-w-0">
              <p className="text-sm font-medium text-foreground">Add to existing project</p>
              <p className="text-xs text-muted-foreground truncate mt-0.5">
                {existingProject.name} · {existingProject.items[0]?.fileName ?? 'No files'}
              </p>
            </div>
          </button>

          {/* New project */}
          <button
            onClick={onCreateNew}
            className={cn(
              'w-full flex items-center gap-3 p-3.5 rounded-xl border text-left transition-all duration-200 shadow-sm',
              'bg-secondary/40 border-border hover:border-amber-500/40 hover:bg-amber-500/5'
            )}
          >
            <div className="h-9 w-9 rounded-lg bg-amber-500/15 flex items-center justify-center shrink-0">
              <FolderPlus className="h-4.5 w-4.5 text-amber-500 dark:text-amber-400" style={{ width: 18, height: 18 }} />
            </div>
            <div>
              <p className="text-sm font-medium text-foreground">Start a new project</p>
              <p className="text-xs text-muted-foreground mt-0.5">This file becomes its own project</p>
            </div>
          </button>
        </div>

        <div className="px-4 pb-4">
          <button
            onClick={onDismiss}
            className="w-full text-xs text-muted-foreground hover:text-foreground transition-colors py-1"
          >
            Cancel
          </button>
        </div>
      </div>
    </div>
  );
}
