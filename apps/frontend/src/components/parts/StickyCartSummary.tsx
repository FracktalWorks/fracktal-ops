import { useState } from 'react';
import { ShoppingCart, X, ArrowRight, Trash2 } from 'lucide-react';
import { cn } from '@/lib/utils';

interface CartItem {
  id: string;
  name: string;
  thumbnailUrl?: string;
  quantity: number;
  unitPrice: number;
  totalPrice: number;
  material: string;
  color: string;
}

interface StickyCartSummaryProps {
  items: CartItem[];
  onRemoveItem: (id: string) => void;
  onUpdateQuantity: (id: string, quantity: number) => void;
  onCheckout: () => void;
  onClearCart: () => void;
}

export function StickyCartSummary({
  items,
  onRemoveItem,
  onUpdateQuantity,
  onCheckout,
  onClearCart,
}: StickyCartSummaryProps) {
  const [isExpanded, setIsExpanded] = useState(false);

  const itemCount = items.reduce((sum, item) => sum + item.quantity, 0);
  const subtotal = items.reduce((sum, item) => sum + item.totalPrice, 0);
  const tax = subtotal * 0.18;
  const total = subtotal + tax;

  if (items.length === 0) return null;

  return (
    <>
      {/* Backdrop */}
      {isExpanded && (
        <div
          className="fixed inset-0 bg-black/20 z-40 animate-fade-in"
          onClick={() => setIsExpanded(false)}
        />
      )}

      {/* Sticky Cart Bar */}
      <div className="fixed bottom-0 left-0 right-0 z-50">
        {/* Collapsed View */}
        {!isExpanded && (
          <div className="bg-card/95 backdrop-blur-md border-t border-border shadow-elevated">
            <div className="max-w-7xl mx-auto px-4 py-3">
              <div className="flex items-center justify-between gap-4">
                <button
                  onClick={() => setIsExpanded(true)}
                  className="flex items-center gap-3 hover:opacity-80 transition-opacity"
                >
                  <div className="relative">
                    <ShoppingCart className="h-6 w-6 text-foreground" />
                    <span className="absolute -top-2 -right-2 bg-primary text-primary-foreground text-xs font-bold rounded-full h-5 w-5 flex items-center justify-center shadow-sm">
                      {itemCount}
                    </span>
                  </div>
                  <div className="text-left">
                    <p className="text-sm font-medium text-foreground">
                      {items.length} {items.length === 1 ? 'item' : 'items'}
                    </p>
                    <p className="text-xs text-muted-foreground">Click to review</p>
                  </div>
                </button>

                <div className="flex items-center gap-4">
                  <div className="text-right">
                    <p className="text-xs text-muted-foreground">Total</p>
                    <p className="text-lg font-bold text-foreground">
                      ₹{total.toLocaleString('en-IN')}
                    </p>
                  </div>
                  <button
                    onClick={onCheckout}
                    className="bg-primary/80 backdrop-blur-md border border-primary/50 text-primary-foreground hover:bg-primary/90 hover:-translate-y-0.5 px-6 py-2.5 rounded-xl font-medium transition-all duration-300 flex items-center gap-2"
                  >
                    Checkout
                    <ArrowRight className="h-4 w-4" />
                  </button>
                </div>
              </div>
            </div>
          </div>
        )}

        {/* Expanded View */}
        {isExpanded && (
          <div className="bg-card border-t border-border shadow-elevated max-h-[80vh] flex flex-col animate-slide-up">
            {/* Header */}
            <div className="flex items-center justify-between px-6 py-4 border-b border-border">
              <div className="flex items-center gap-3">
                <ShoppingCart className="h-5 w-5 text-foreground" />
                <h2 className="text-lg font-semibold text-foreground">
                  Your Cart ({items.length})
                </h2>
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={onClearCart}
                  className="text-sm text-muted-foreground hover:text-destructive transition-colors"
                >
                  Clear All
                </button>
                <button
                  onClick={() => setIsExpanded(false)}
                  className="p-2 hover:bg-secondary rounded-lg transition-colors text-foreground"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>
            </div>

            {/* Cart Items */}
            <div className="flex-1 overflow-y-auto px-6 py-4">
              <div className="space-y-3">
                {items.map((item) => (
                  <div
                    key={item.id}
                    className="flex items-center gap-4 p-3 bg-secondary/50 border border-border/60 rounded-xl shadow-sm"
                  >
                    {/* Thumbnail */}
                    <div className="w-16 h-16 bg-secondary rounded-lg flex items-center justify-center shrink-0 border border-border/40">
                      {item.thumbnailUrl ? (
                        <img
                          src={item.thumbnailUrl}
                          alt={item.name}
                          className="w-full h-full object-contain"
                        />
                      ) : (
                        <div className="w-8 h-8 bg-muted rounded" />
                      )}
                    </div>

                    {/* Details */}
                    <div className="flex-1 min-w-0">
                      <p className="font-medium text-foreground truncate">
                        {item.name}
                      </p>
                      <p className="text-xs text-muted-foreground">
                        {item.material} • {item.color}
                      </p>
                    </div>

                    {/* Quantity */}
                    <div className="flex items-center gap-2">
                      <button
                        onClick={() =>
                          item.quantity > 1 &&
                          onUpdateQuantity(item.id, item.quantity - 1)
                        }
                        disabled={item.quantity <= 1}
                        className="w-7 h-7 rounded border border-border flex items-center justify-center hover:bg-secondary disabled:opacity-50 text-foreground font-semibold"
                      >
                        -
                      </button>
                      <span className="w-8 text-center text-sm font-medium text-foreground">
                        {item.quantity}
                      </span>
                      <button
                        onClick={() => onUpdateQuantity(item.id, item.quantity + 1)}
                        className="w-7 h-7 rounded border border-border flex items-center justify-center hover:bg-secondary text-foreground font-semibold"
                      >
                        +
                      </button>
                    </div>

                    {/* Price */}
                    <div className="text-right w-24">
                      <p className="font-semibold text-foreground font-mono">
                        ₹{item.totalPrice.toLocaleString('en-IN')}
                      </p>
                      {item.quantity > 1 && (
                        <p className="text-xs text-muted-foreground">
                          ₹{item.unitPrice.toLocaleString('en-IN')} each
                        </p>
                      )}
                    </div>

                    {/* Remove */}
                    <button
                      onClick={() => onRemoveItem(item.id)}
                      className="p-2 hover:bg-destructive/10 hover:text-destructive rounded-lg transition-colors text-muted-foreground"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                ))}
              </div>
            </div>

            {/* Footer with totals */}
            <div className="border-t border-border px-6 py-4 bg-secondary/30">
              <div className="space-y-2 mb-4">
                <div className="flex justify-between text-sm">
                  <span className="text-muted-foreground">Subtotal</span>
                  <span className="font-medium text-foreground font-mono">
                    ₹{subtotal.toLocaleString('en-IN')}
                  </span>
                </div>
                <div className="flex justify-between text-sm">
                  <span className="text-muted-foreground">Tax (18%)</span>
                  <span className="font-medium text-foreground font-mono">
                    ₹{tax.toLocaleString('en-IN')}
                  </span>
                </div>
                <div className="flex justify-between text-lg font-bold pt-2 border-t border-border/60 text-foreground">
                  <span>Total</span>
                  <span className="font-mono text-primary">₹{total.toLocaleString('en-IN')}</span>
                </div>
              </div>

              <button
                onClick={onCheckout}
                className="w-full bg-primary/80 backdrop-blur-md border border-primary/50 text-primary-foreground hover:bg-primary/90 hover:-translate-y-0.5 py-3 rounded-xl font-medium transition-all duration-300 flex items-center justify-center gap-2"
              >
                Proceed to Checkout
                <ArrowRight className="h-5 w-5" />
              </button>
            </div>
          </div>
        )}
      </div>
    </>
  );
}
