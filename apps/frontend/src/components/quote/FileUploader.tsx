import { useCallback, useState } from 'react';
import { cn } from '@/lib/utils';
import { Upload, File, X, CheckCircle, FileType, Sparkles } from 'lucide-react';
import { useQuoteStore } from '@/store/quoteStore';

const ACCEPTED_TYPES = ['.stl', '.step', '.stp', '.3mf', '.obj', '.iges', '.igs'];

export function FileUploader() {
  const [isDragging, setIsDragging] = useState(false);
  const { uploadedFile, setUploadedFile } = useQuoteStore();

  const handleDrag = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
  }, []);

  const handleDragIn = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(true);
  }, []);

  const handleDragOut = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
  }, []);

  const processFile = useCallback((file: File) => {
    const extension = '.' + file.name.split('.').pop()?.toLowerCase();
    if (!ACCEPTED_TYPES.includes(extension)) {
      return;
    }

    // Create object URL for the file to load in 3D viewer
    const url = URL.createObjectURL(file);

    setUploadedFile({
      id: crypto.randomUUID(),
      name: file.name,
      size: file.size,
      type: extension,
      url: url,
    }, file); // pass raw File so NewQuote can send it to the slicer service
  }, [setUploadedFile]);

  const handleDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);

    const files = e.dataTransfer.files;
    if (files && files.length > 0) {
      processFile(files[0]);
    }
  }, [processFile]);

  const handleFileSelect = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (files && files.length > 0) {
      processFile(files[0]);
    }
  }, [processFile]);

  const handleRemoveFile = useCallback(() => {
    if (uploadedFile?.url) {
      URL.revokeObjectURL(uploadedFile.url);
    }
    setUploadedFile(null);
  }, [setUploadedFile, uploadedFile]);

  if (uploadedFile) {
    return (
      <div className="card-industrial p-4 animate-fade-in group hover:border-primary/30 transition-all duration-300">
        <div className="flex items-center gap-4">
          <div className="relative">
            <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-success/10 ring-2 ring-success/20">
              <CheckCircle className="h-6 w-6 text-success" />
            </div>
            <div className="absolute -top-1 -right-1 h-3 w-3 rounded-full bg-success animate-pulse" />
          </div>
          <div className="flex-1 min-w-0">
            <p className="font-mono font-medium text-foreground truncate text-sm">
              {uploadedFile.name}
            </p>
            <div className="flex items-center gap-2 mt-1">
              <span className="text-xs text-muted-foreground">
                {(uploadedFile.size / (1024 * 1024)).toFixed(2)} MB
              </span>
              <span className="text-muted-foreground">•</span>
              <span className="inline-flex items-center rounded-md bg-primary/10 px-2 py-0.5 text-xs font-mono text-primary">
                {uploadedFile.type.toUpperCase().replace('.', '')}
              </span>
            </div>
          </div>
          <button
            onClick={handleRemoveFile}
            className="flex h-9 w-9 items-center justify-center rounded-lg text-muted-foreground hover:bg-destructive/10 hover:text-destructive transition-all duration-200 opacity-0 group-hover:opacity-100"
          >
            <X className="h-5 w-5" />
          </button>
        </div>
      </div>
    );
  }

  return (
    <div
      onDragEnter={handleDragIn}
      onDragLeave={handleDragOut}
      onDragOver={handleDrag}
      onDrop={handleDrop}
      className={cn(
        'relative rounded-xl border-2 border-dashed transition-all duration-300 cursor-pointer overflow-hidden group',
        isDragging
          ? 'border-primary bg-primary/5 shadow-glow scale-[1.02]'
          : 'border-border bg-card/50 hover:border-primary/50 hover:bg-primary/5'
      )}
    >
      {/* Background pattern */}
      <div className="absolute inset-0 bg-grid opacity-30 pointer-events-none" />
      
      {/* Glow effect on drag */}
      {isDragging && (
        <div className="absolute inset-0 bg-gradient-to-b from-primary/10 to-transparent pointer-events-none" />
      )}
      
      <input
        type="file"
        accept={ACCEPTED_TYPES.join(',')}
        onChange={handleFileSelect}
        className="absolute inset-0 opacity-0 cursor-pointer z-10"
      />
      
      <div className="relative flex flex-col items-center justify-center py-16 px-6">
        <div
          className={cn(
            'relative flex h-20 w-20 items-center justify-center rounded-2xl transition-all duration-300',
            isDragging ? 'bg-primary/20 scale-110' : 'bg-muted group-hover:bg-primary/10'
          )}
        >
          <Upload
            className={cn(
              'h-10 w-10 transition-all duration-300',
              isDragging ? 'text-primary scale-110' : 'text-muted-foreground group-hover:text-primary'
            )}
          />
          {isDragging && (
            <Sparkles className="absolute -top-2 -right-2 h-5 w-5 text-primary animate-pulse" />
          )}
        </div>
        
        <h3 className="mt-6 text-lg font-semibold text-foreground">
          {isDragging ? 'Drop your file here' : 'Upload 3D Model'}
        </h3>
        <p className="mt-2 text-sm text-muted-foreground text-center max-w-xs">
          {isDragging 
            ? 'Release to start analyzing your model'
            : 'Drag and drop your CAD file or click to browse'
          }
        </p>
        
        <div className="mt-6 flex flex-wrap justify-center gap-2">
          {ACCEPTED_TYPES.slice(0, 5).map((type) => (
            <span
              key={type}
              className={cn(
                'rounded-lg px-3 py-1.5 text-xs font-mono transition-colors duration-200',
                isDragging 
                  ? 'bg-primary/20 text-primary' 
                  : 'bg-muted text-muted-foreground group-hover:bg-primary/10 group-hover:text-primary/80'
              )}
            >
              {type.replace('.', '').toUpperCase()}
            </span>
          ))}
          <span className="rounded-lg bg-muted px-3 py-1.5 text-xs font-mono text-muted-foreground">
            +{ACCEPTED_TYPES.length - 5} more
          </span>
        </div>
      </div>
    </div>
  );
}
