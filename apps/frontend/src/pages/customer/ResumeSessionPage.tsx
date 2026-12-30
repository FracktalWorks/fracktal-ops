import { useEffect, useState, useRef } from 'react';
import { useSearchParams, useNavigate } from 'react-router-dom';
import { resumeSession, extractErrorMessage } from '@/lib/api';
import { useProjectStore } from '@/store/projectStore';
import { toast } from '@/hooks/use-toast';
import { Loader2, AlertCircle } from 'lucide-react';
import { BrandLogo } from '@/components/layout/BrandLogo';

export function ResumeSessionPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const token = searchParams.get('token');
  const attemptRef = useRef(false);

  useEffect(() => {
    if (!token) {
      setError('This link is incomplete. Open the full link from your email.');
      return;
    }

    if (attemptRef.current) return;
    attemptRef.current = true;

    async function attemptResume() {
      try {
        const data = await resumeSession(token!);
        const projectId = data.project.id;
        
        // Sync project state
        const { setActiveSessionProject, fetchProjectFromBackend, localIdFor } = useProjectStore.getState();
        await fetchProjectFromBackend(projectId, data.accessToken);
        // projectId is the backend id. A project this browser already holds
        // keeps its local id, so point the session at that: an id no local
        // project has made the home page create a duplicate project.
        setActiveSessionProject(localIdFor(projectId) ?? projectId);
        
        toast({
          title: 'Session Resumed',
          description: 'Your project has been successfully restored.',
        });
        
        navigate('/', { replace: true });
      } catch (err: any) {
        setError(extractErrorMessage(err, 'Failed to resume session. The link might be expired or invalid.'));
      }
    }

    attemptResume();
  }, [token, navigate]);

  return (
    <div className="flex min-h-[60vh] flex-col items-center justify-center p-6">
      <BrandLogo className="mb-8 scale-110" />
      
      <div className="bg-card border border-border shadow-elevated rounded-2xl p-8 max-w-md w-full text-center flex flex-col items-center">
        {error ? (
          <>
            <div className="h-12 w-12 rounded-full bg-destructive/10 flex items-center justify-center mb-4">
              <AlertCircle className="h-6 w-6 text-destructive" />
            </div>
            <h1 className="text-xl font-bold text-foreground mb-2">Resume Failed</h1>
            <p className="text-sm text-muted-foreground mb-6">{error}</p>
            <button
              onClick={() => navigate('/', { replace: true })}
              className="px-6 py-2.5 bg-primary hover:bg-primary/90 text-primary-foreground font-semibold rounded-xl transition-all shadow-glow"
            >
              Go to Homepage
            </button>
          </>
        ) : (
          <>
            <Loader2 className="h-8 w-8 text-primary animate-spin mb-4" />
            <h1 className="text-xl font-bold text-foreground mb-2">Resuming Session</h1>
            <p className="text-sm text-muted-foreground">Please wait while we restore your project...</p>
          </>
        )}
      </div>
    </div>
  );
}
