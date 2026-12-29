import { useState } from 'react';
import { Loader2, Trash2 } from 'lucide-react';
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
import { getAuthHeaders, extractErrorMessage } from '@/lib/api';
import { toast } from '@/hooks/use-toast';
import { cn } from '@/lib/utils';

const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';

/** Fired after a discard, so the sidebar's "Awaiting checkout" count refreshes. */
export const DRAFTS_CHANGED_EVENT = 'fracktal:drafts-changed';

interface Props {
  orderId: string;
  orderNumber: string;
  /** Called after the server discarded it. */
  onDiscarded: () => void;
  className?: string;
}

/**
 * Drops a draft the customer never checked out (#574). The server cancels
 * it and frees its parts; nothing is charged and no email is sent. The
 * project and its parts stay, so the customer can confirm them again.
 */
export function DiscardDraftButton({ orderId, orderNumber, onDiscarded, className }: Props) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);

  const discard = async () => {
    setBusy(true);
    try {
      const res = await fetch(`${BACKEND}/api/customers/orders/${orderId}/discard`, {
        method: 'POST',
        headers: getAuthHeaders(),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(typeof body.detail === 'string' ? body.detail : `HTTP ${res.status}`);
      }
      toast({ title: 'Discarded', description: `${orderNumber} was removed. Your project and its parts are still saved.` });
      setOpen(false);
      window.dispatchEvent(new Event(DRAFTS_CHANGED_EVENT));
      onDiscarded();
    } catch (err: any) {
      toast({
        title: "Couldn't discard",
        description: extractErrorMessage(err, 'Please try again.'),
        variant: 'destructive',
      });
    } finally {
      setBusy(false);
    }
  };

  // The dialog renders in a portal but its events bubble through the React
  // tree: without this, a click on its backdrop reached the card behind it
  // and opened checkout.
  return (
    <span className="contents" onClick={(e) => e.stopPropagation()}>
      <button
        type="button"
        data-testid={`discard-draft-${orderId}`}
        onClick={(e) => {
          e.stopPropagation();
          setOpen(true);
        }}
        className={cn(
          'px-3 py-1.5 rounded-md border border-border text-xs font-medium text-muted-foreground hover:text-destructive hover:border-destructive/50 transition-colors inline-flex items-center gap-1.5',
          className,
        )}
      >
        <Trash2 className="h-3.5 w-3.5" />
        Discard
      </button>
      <AlertDialog open={open} onOpenChange={(o) => !busy && setOpen(o)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Discard {orderNumber}?</AlertDialogTitle>
            <AlertDialogDescription>
              It was never placed, so nothing is charged. Your project and its parts stay saved, and you can
              confirm them again any time.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={busy}>Keep it</AlertDialogCancel>
            <AlertDialogAction
              data-testid="discard-draft-confirm"
              disabled={busy}
              onClick={(e) => {
                e.preventDefault();
                discard();
              }}
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
            >
              {busy && <Loader2 className="h-4 w-4 animate-spin mr-1.5" />}
              Discard
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </span>
  );
}
