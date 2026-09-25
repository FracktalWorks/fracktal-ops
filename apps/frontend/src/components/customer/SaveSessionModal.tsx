import { useState } from 'react';
import { Mail, Loader2, Send } from 'lucide-react';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { sendResumeLink, extractErrorMessage } from '@/lib/api';
import { toast } from '@/hooks/use-toast';

export interface SaveSessionModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  projectId: string;
}

export function SaveSessionModal({
  open,
  onOpenChange,
  projectId,
}: SaveSessionModalProps) {
  const [email, setEmail] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!email.trim() || !projectId) return;

    setIsLoading(true);
    setErrorMsg(null);

    try {
      await sendResumeLink(projectId, email);
      // The backend answers the same way whether or not it sent anything
      // (a link only ever goes to the address already on the project), so
      // the copy can't promise delivery to whatever address was typed.
      toast({
        title: 'Check your inbox',
        description: `If ${email} is the email for this project, a one-time link to resume it is on its way. It expires in 7 days.`,
      });
      setEmail('');
      onOpenChange(false);
    } catch (err: any) {
      const msg = extractErrorMessage(err, 'Failed to send resume link.');
      setErrorMsg(msg);
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="bg-card border-border text-foreground max-w-md rounded-2xl shadow-elevated p-6">
        <DialogHeader className="space-y-2">
          <DialogTitle className="text-xl font-bold text-foreground tracking-tight flex items-center gap-2">
            <Mail className="h-5 w-5 text-primary" />
            <span>Save Your Session</span>
          </DialogTitle>
          <DialogDescription className="text-muted-foreground text-xs">
            Enter your email address and we'll send you a secure link to resume your current project from any device.
          </DialogDescription>
        </DialogHeader>

        {errorMsg && (
          <div className="p-3 rounded-xl bg-destructive/10 border border-destructive/20 text-xs text-destructive mt-2">
            {errorMsg}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4 pt-2">
          <div>
            <label className="block text-xs font-semibold text-muted-foreground uppercase tracking-wider mb-1.5">
              Email address <span className="text-primary">*</span>
            </label>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@example.com"
              className="w-full px-3.5 py-2.5 bg-secondary/80 border border-border rounded-xl text-sm text-foreground placeholder:text-muted-foreground/50 focus:outline-none focus:ring-2 focus:ring-primary focus:border-transparent font-medium"
            />
          </div>

          <div className="flex items-center justify-end gap-3 pt-3 border-t border-border">
            <button
              type="button"
              onClick={() => onOpenChange(false)}
              className="px-4 py-2 text-xs font-semibold text-muted-foreground hover:text-foreground transition-colors"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isLoading || !email.trim()}
              className="flex items-center gap-1.5 px-5 py-2.5 bg-primary hover:bg-primary/90 text-primary-foreground rounded-xl font-semibold text-xs transition-all shadow-glow disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {isLoading ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Sending...
                </>
              ) : (
                <>
                  <Send className="h-3.5 w-3.5" />
                  Send Link
                </>
              )}
            </button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
