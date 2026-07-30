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
          <div className="bg-[#111] border-t border-[#333] shadow-lg">
            <div className="max-w-7xl mx-auto px-4 py-3">
              <div className="flex items-center justify-between gap-4">
                <button
                  onClick={() => setIsExpanded(true)}
                  className="flex items-center gap-3 hover:opacity-80 transition-opacity"
                >
                  <div className="relative">
                    <ShoppingCart className="h-6 w-6 text-gray-300" />
                    <span className="absolute -top-2 -right-2 bg-primary text-primary-foreground text-xs font-bold rounded-full h-5 w-5 flex items-center justify-center">
                      {itemCount}
                    </span>
                  </div>
                  <div className="text-left">
                    <p className="text-sm font-medium text-white">
                      {items.length} {items.length === 1 ? 'item' : 'items'}
                    </p>
                    <p className="text-xs text-gray-400">Click to review</p>
                  </div>
                </button>

                <div className="flex items-center gap-4">
                  <div className="text-right">
                    <p className="text-xs text-gray-400">Total</p>
                    <p className="text-lg font-bold text-white">
                      ₹{total.toLocaleString('en-IN')}
                    </p>
                  </div>
                  <button
                    onClick={onCheckout}
                    className="bg-primary text-primary-foreground px-6 py-2.5 rounded-lg font-medium hover:opacity-90 transition-all flex items-center gap-2"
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
          <div className="bg-[#111] border-t border-[#333] shadow-2xl max-h-[80vh] flex flex-col animate-slide-up">
            {/* Header */}
            <div className="flex items-center justify-between px-6 py-4 border-b border-[#333]">
              <div className="flex items-center gap-3">
                <ShoppingCart className="h-5 w-5 text-gray-300" />
                <h2 className="text-lg font-semibold text-white">
                  Your Cart ({items.length})
                </h2>
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={onClearCart}
                  className="text-sm text-gray-400 hover:text-red-500 transition-colors"
                >
                  Clear All
                </button>
                <button
                  onClick={() => setIsExpanded(false)}
                  className="p-2 hover:bg-[#222] rounded-lg transition-colors text-gray-300"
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
                    className="flex items-center gap-4 p-3 bg-[#1a1a1a] rounded-lg"
                  >
                    {/* Thumbnail */}
                    <div className="w-16 h-16 bg-[#111] rounded-lg flex items-center justify-center shrink-0">
                      {item.thumbnailUrl ? (
                        <img
                          src={item.thumbnailUrl}
                          alt={item.name}
                          className="w-full h-full object-contain"
                        />
                      ) : (
                        <div className="w-8 h-8 bg-[#333] rounded" />
                      )}
                    </div>

                    {/* Details */}
                    <div className="flex-1 min-w-0">
                      <p className="font-medium text-white truncate">
                        {item.name}
                      </p>
                      <p className="text-xs text-gray-400">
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
                        className="w-7 h-7 rounded border border-[#333] flex items-center justify-center hover:bg-[#222] disabled:opacity-50 text-white"
                      >
                        -
                      </button>
                      <span className="w-8 text-center text-sm font-medium text-white">
                        {item.quantity}
                      </span>
                      <button
                        onClick={() => onUpdateQuantity(item.id, item.quantity + 1)}
                        className="w-7 h-7 rounded border border-[#333] flex items-center justify-center hover:bg-[#222] text-white"
                      >
                        +
                      </button>
                    </div>

                    {/* Price */}
                    <div className="text-right w-24">
                      <p className="font-semibold text-white">
                        ₹{item.totalPrice.toLocaleString('en-IN')}
                      </p>
                      {item.quantity > 1 && (
                        <p className="text-xs text-gray-400">
                          ₹{item.unitPrice.toLocaleString('en-IN')} each
                        </p>
                      )}
                    </div>

                    {/* Remove */}
                    <button
                      onClick={() => onRemoveItem(item.id)}
                      className="p-2 hover:bg-red-900/20 hover:text-red-500 rounded-lg transition-colors text-gray-400"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                ))}
              </div>
            </div>

            {/* Footer with totals */}
            <div className="border-t border-[#333] px-6 py-4 bg-[#0a0a0a]">
              <div className="space-y-2 mb-4">
                <div className="flex justify-between text-sm">
                  <span className="text-gray-400">Subtotal</span>
                  <span className="font-medium text-white">
                    ₹{subtotal.toLocaleString('en-IN')}
                  </span>
                </div>
                <div className="flex justify-between text-sm">
                  <span className="text-gray-400">Tax (18%)</span>
                  <span className="font-medium text-white">
                    ₹{tax.toLocaleString('en-IN')}
                  </span>
                </div>
                <div className="flex justify-between text-lg font-bold pt-2 border-t border-[#444] text-white">
                  <span>Total</span>
                  <span>₹{total.toLocaleString('en-IN')}</span>
                </div>
              </div>

              <button
                onClick={onCheckout}
                className="w-full bg-primary text-primary-foreground py-3 rounded-lg font-medium hover:opacity-90 transition-all flex items-center justify-center gap-2"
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
