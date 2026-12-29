import { Box } from 'lucide-react';
import { formatMegabytes } from '@/lib/uploadLimits';

interface LargeFilePreviewProps {
  fileName: string;
  sizeBytes: number;
  /** [x, y, z] mm, once the server has read it (after the upload). */
  boundingBox?: [number, number, number] | number[] | null;
  className?: string;
  /** Overrides the note, e.g. while the size is still unknown. */
  note?: string;
}

/**
 * Stands in for the 3D viewer and thumbnail for a very large file: loading
 * a few hundred MB of STL into the browser would stall or crash the tab.
 */
export function LargeFilePreview({ fileName, sizeBytes, boundingBox, className, note }: LargeFilePreviewProps) {
  const hasBox = Array.isArray(boundingBox) && boundingBox.length === 3 && boundingBox.some((v) => v > 0);
  return (
    <div
      className={`w-full h-full flex flex-col items-center justify-center gap-1.5 p-4 text-center ${className ?? ''}`}
      data-testid="large-file-preview"
    >
      <Box className="h-7 w-7 text-muted-foreground" />
      <p className="text-xs font-medium text-foreground break-all">{fileName}</p>
      <p className="text-[11px] font-mono text-muted-foreground">
        {sizeBytes > 0 ? formatMegabytes(sizeBytes) : 'Size unknown'}
        {hasBox && (
          <>
            {' · '}
            {boundingBox![0].toFixed(1)} × {boundingBox![1].toFixed(1)} × {boundingBox![2].toFixed(1)} mm
          </>
        )}
      </p>
      <p className="text-[11px] text-muted-foreground">{note ?? 'Large file: preview not shown'}</p>
    </div>
  );
}
