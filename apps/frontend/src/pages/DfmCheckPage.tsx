import { useCallback, useRef, useState } from 'react';
import {
  UploadCloud, Loader2, CheckCircle2, AlertTriangle, XCircle,
  RotateCcw, Sparkles,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { ModelViewer } from '@/components/quote/ModelViewer';
import { analyzeDfm, type DFMReport, type Verdict } from '@/lib/dfmCheckerApi';

const VERDICT_STYLES: Record<Verdict, { icon: any; color: string; bg: string }> = {
  pass: { icon: CheckCircle2, color: 'text-success', bg: 'bg-success/10' },
  warn: { icon: AlertTriangle, color: 'text-amber-500', bg: 'bg-amber-500/10' },
  fail: { icon: XCircle, color: 'text-destructive', bg: 'bg-destructive/10' },
};

function scoreColor(score: number): string {
  if (score >= 80) return 'text-success';
  if (score >= 50) return 'text-amber-500';
  return 'text-destructive';
}

export default function DfmCheckPage() {
  const [file, setFile] = useState<File | null>(null);
  const [fileUrl, setFileUrl] = useState<string | null>(null);
  const [report, setReport] = useState<DFMReport | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dragActive, setDragActive] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const runAnalysis = useCallback(async (selected: File) => {
    if (!selected.name.toLowerCase().endsWith('.stl')) {
      setError('Only STL files are supported right now.');
      return;
    }
    setFile(selected);
    setFileUrl(URL.createObjectURL(selected));
    setReport(null);
    setError(null);
    setLoading(true);
    try {
      // Explicit thresholds so this public tool's verdict matches the
      // customer portal's (InlinePartCard passes the same thinWallLimit/
      // overhangThreshold) — otherwise the same file can show as printable
      // here (this call's own default was 0.4mm) and flagged there (2mm),
      // which looks like the DFM engine disagreeing with itself.
      const result = await analyzeDfm({ file: selected, autoOrient: true, thinWallLimit: 2, overhangThreshold: 45 });
      setReport(result);
    } catch (err: any) {
      if (err?.response?.status === 429) {
        setError("You've hit the rate limit for this tool — try again in a minute.");
      } else if (err?.response?.status === 413) {
        setError('File is too large (50MB limit).');
      } else {
        setError(err?.response?.data?.detail || 'Analysis failed. Please try a different file.');
      }
    } finally {
      setLoading(false);
    }
  }, []);

  const handleDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setDragActive(false);
    const dropped = e.dataTransfer.files?.[0];
    if (dropped) runAnalysis(dropped);
  }, [runAnalysis]);

  const handleFileSelect = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const selected = e.target.files?.[0];
    if (selected) runAnalysis(selected);
  }, [runAnalysis]);

  const reset = () => {
    setFile(null);
    setFileUrl(null);
    setReport(null);
    setError(null);
    if (inputRef.current) inputRef.current.value = '';
  };

  return (
    <div className="min-h-screen bg-background">
      <div className="max-w-5xl mx-auto px-6 py-12 space-y-8">
        <div className="text-center space-y-2">
          <div className="inline-flex items-center gap-2 text-primary text-sm font-medium">
            <Sparkles className="h-4 w-4" />
            Free printability check
          </div>
          <h1 className="text-3xl font-bold text-foreground">DFM Checker</h1>
          <p className="text-muted-foreground max-w-xl mx-auto">
            Upload an STL and get an instant Design-for-Manufacturing report — mesh
            integrity, overhangs, wall thickness, trapped cavities, and a suggested
            print orientation. No account needed.
          </p>
        </div>

        {!file && (
          <div
            onDragOver={(e) => { e.preventDefault(); setDragActive(true); }}
            onDragLeave={() => setDragActive(false)}
            onDrop={handleDrop}
            onClick={() => inputRef.current?.click()}
            className={cn(
              'card-industrial border-2 border-dashed rounded-xl p-16 text-center cursor-pointer transition-colors',
              dragActive ? 'border-primary bg-primary/5' : 'border-border hover:border-primary/50',
            )}
          >
            <UploadCloud className="h-12 w-12 mx-auto text-muted-foreground mb-4" />
            <p className="text-foreground font-medium">Drop an STL file here, or click to browse</p>
            <p className="text-sm text-muted-foreground mt-1">Max 50MB · STL only</p>
            <input
              ref={inputRef}
              type="file"
              accept=".stl"
              className="hidden"
              onChange={handleFileSelect}
            />
          </div>
        )}

        {error && (
          <div className="rounded-lg border border-destructive/40 bg-destructive/10 px-4 py-3 text-sm text-destructive flex items-center justify-between">
            <span>{error}</span>
            <button onClick={reset} className="text-xs underline">Try again</button>
          </div>
        )}

        {file && (
          <div className="grid gap-6 lg:grid-cols-2">
            <div className="card-industrial overflow-hidden h-[400px]">
              <ModelViewer fileUrl={fileUrl || undefined} fileName={file.name} className="w-full h-full" />
            </div>

            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <p className="font-mono text-sm text-muted-foreground truncate">{file.name}</p>
                <button onClick={reset} className="btn-secondary text-sm shrink-0">
                  <RotateCcw className="h-3.5 w-3.5" />
                  New file
                </button>
              </div>

              {loading && (
                <div className="card-industrial p-8 flex flex-col items-center gap-3 text-muted-foreground">
                  <Loader2 className="h-6 w-6 animate-spin" />
                  <p className="text-sm">Analyzing geometry…</p>
                </div>
              )}

              {report && (
                <>
                  <div className="card-industrial p-6 text-center">
                    <p className={cn('text-5xl font-bold', scoreColor(report.score))}>{report.score}</p>
                    <p className="text-sm text-muted-foreground mt-1">Printability score</p>
                  </div>

                  <div className="card-industrial divide-y divide-border overflow-hidden">
                    {report.checks.map((check) => {
                      const style = VERDICT_STYLES[check.verdict];
                      const Icon = style.icon;
                      return (
                        <div key={check.name} className="flex items-start gap-3 p-4">
                          <div className={cn('flex h-8 w-8 items-center justify-center rounded-lg shrink-0', style.bg)}>
                            <Icon className={cn('h-4 w-4', style.color)} />
                          </div>
                          <div className="min-w-0">
                            <p className="font-medium text-foreground text-sm">{check.name}</p>
                            <p className="text-xs text-muted-foreground mt-0.5">{check.detail}</p>
                          </div>
                        </div>
                      );
                    })}
                  </div>

                  {report.recommendations.length > 0 && (
                    <div className="card-industrial p-4 space-y-2">
                      <h3 className="text-sm font-semibold text-foreground">Recommendations</h3>
                      <ul className="space-y-1.5">
                        {report.recommendations.map((rec, i) => (
                          <li key={i} className="text-sm text-muted-foreground">{rec}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
