import { useNavigate } from 'react-router-dom';
import { useCustomerJobStore } from '@/store/customerJobStore';
import { useUIStore } from '@/store/uiStore';
import {
  ShoppingCart,
  ArrowRight,
  ArrowLeft,
  Trash2,
  Package,
  Minus,
  Plus,
} from 'lucide-react';

export default function CartPage() {
  const navigate = useNavigate();
  const { cart, removeFromCart, updateCartQuantity, clearCart, getCartTotal } =
    useCustomerJobStore();
  const { addNotification } = useUIStore();

  const subtotal = getCartTotal();
  const tax = subtotal * 0.18;
  const total = subtotal + tax;

  const handleRemoveItem = (itemId: string, itemName: string) => {
    const itemExists = cart.some((item) => item.jobItemId === itemId);

    if (!itemExists) {
      addNotification({
        type: 'error',
        title: 'Item not found',
        message: 'This part is no longer in the cart.',
      });
      return;
    }

    removeFromCart(itemId);
    addNotification({
      type: 'success',
      title: 'Removed from cart',
      message: `${itemName} was removed successfully.`,
    });
  };

  const handleClearCart = () => {
    if (cart.length === 0) {
      addNotification({
        type: 'warning',
        title: 'Cart already empty',
        message: 'There is nothing left to clear.',
      });
      return;
    }

    clearCart();
    addNotification({
      type: 'info',
      title: 'Cart cleared',
      message: 'All items were removed from the cart.',
    });
  };

  if (cart.length === 0) {
    return (
      <div className="max-w-2xl mx-auto text-center py-16">
        <div className="mx-auto h-20 w-20 rounded-2xl bg-muted flex items-center justify-center mb-6">
          <ShoppingCart className="h-10 w-10 text-muted-foreground" />
        </div>
        <h1 className="text-2xl font-bold text-foreground">Your cart is empty</h1>
        <p className="text-muted-foreground mt-2">
          Add some parts to your cart to proceed with checkout
        </p>
        <button onClick={() => navigate('/upload')} className="btn-primary mt-6">
          <Package className="h-4 w-4" />
          Upload Parts
        </button>
      </div>
    );
  }

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="animate-fade-in">
          <div className="flex items-center gap-3 mb-1">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
              <ShoppingCart className="h-5 w-5 text-primary" />
            </div>
            <h1 className="text-3xl font-bold text-foreground">Your Cart</h1>
          </div>
          <p className="text-muted-foreground ml-[52px]">
            Review your parts before checkout
          </p>
        </div>
        <button onClick={() => navigate('/job')} className="btn-secondary">
          <ArrowLeft className="h-4 w-4" />
          Back to Job
        </button>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        {/* Cart Items */}
        <div className="lg:col-span-2 space-y-4">
          <div className="card-industrial overflow-hidden">
            <div className="p-4 border-b border-border flex items-center justify-between">
              <h2 className="font-semibold text-foreground">
                Items ({cart.length})
              </h2>
              <button
                onClick={handleClearCart}
                className="text-xs text-muted-foreground hover:text-destructive transition-colors"
              >
                Clear All
              </button>
            </div>

            <div className="divide-y divide-border">
              {cart.map((item, index) => (
                <div
                  key={item.jobItemId}
                  className="p-4 animate-fade-in"
                  style={{ animationDelay: `${index * 50}ms` }}
                >
                  <div className="flex items-start gap-4">
                    {/* Thumbnail */}
                    <div className="h-20 w-20 rounded-lg bg-gradient-to-br from-muted to-muted/50 flex items-center justify-center shrink-0">
                      <Package className="h-8 w-8 text-muted-foreground/50" />
                    </div>

                    {/* Info */}
                    <div className="flex-1 min-w-0">
                      <p className="font-mono text-sm font-medium text-foreground truncate">
                        {item.jobItem.file.name}
                      </p>
                      <p className="text-xs text-muted-foreground mt-0.5">
                        {(item.jobItem.file.volumeMm3 / 1000).toFixed(1)} cm³ •{' '}
                        {item.jobItem.file.boundingBox
                          .map((d) => d.toFixed(0))
                          .join(' × ')}{' '}
                        mm
                      </p>

                      {/* Config summary */}
                      <div className="flex flex-wrap gap-1.5 mt-2">
                        <span className="px-2 py-0.5 rounded bg-muted text-xs text-muted-foreground">
                          {item.jobItem.config.color}
                        </span>
                        <span className="px-2 py-0.5 rounded bg-muted text-xs text-muted-foreground">
                          {item.jobItem.config.infillPercent}% infill
                        </span>
                      </div>

                      {/* Quantity controls */}
                      <div className="flex items-center gap-2 mt-3">
                        <button
                          onClick={() =>
                            updateCartQuantity(
                              item.jobItemId,
                              Math.max(1, item.quantity - 1)
                            )
                          }
                          disabled={item.quantity <= 1}
                          className="flex h-8 w-8 items-center justify-center rounded border border-border bg-card text-foreground transition-colors hover:bg-muted disabled:opacity-50"
                        >
                          <Minus className="h-3 w-3" />
                        </button>
                        <span className="font-mono text-sm w-8 text-center">
                          {item.quantity}
                        </span>
                        <button
                          onClick={() =>
                            updateCartQuantity(item.jobItemId, item.quantity + 1)
                          }
                          className="flex h-8 w-8 items-center justify-center rounded border border-border bg-card text-foreground transition-colors hover:bg-muted"
                        >
                          <Plus className="h-3 w-3" />
                        </button>
                      </div>
                    </div>

                    {/* Price */}
                    <div className="text-right">
                      <p className="font-mono font-semibold text-foreground">
                        ₹{item.totalPrice.toLocaleString()}
                      </p>
                      <p className="text-xs text-muted-foreground">
                        ₹{item.unitPrice.toLocaleString()}/unit
                      </p>
                      <button
                        onClick={() => handleRemoveItem(item.jobItemId, item.jobItem.file.name)}
                        className="mt-2 p-1.5 text-muted-foreground hover:text-destructive transition-colors"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>

        {/* Order Summary */}
        <div className="space-y-4">
          <div className="card-industrial p-5 space-y-4 sticky top-6">
            <h2 className="font-semibold text-foreground">Order Summary</h2>

            <div className="space-y-3 text-sm">
              <div className="flex justify-between">
                <span className="text-muted-foreground">Subtotal</span>
                <span className="font-mono text-foreground">
                  ₹{subtotal.toLocaleString()}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground">GST (18%)</span>
                <span className="font-mono text-foreground">
                  ₹{tax.toLocaleString()}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground">Shipping</span>
                <span className="text-foreground">Calculated at checkout</span>
              </div>
            </div>

            <div className="pt-4 border-t border-border">
              <div className="flex justify-between items-center">
                <span className="font-semibold text-foreground">
                  Estimated Total
                </span>
                <span className="font-mono font-bold text-xl text-foreground">
                  ₹{total.toLocaleString()}
                </span>
              </div>
              <p className="text-xs text-muted-foreground mt-1">
                Final price may vary based on delivery
              </p>
            </div>

            <button
              onClick={() => navigate('/checkout')}
              className="w-full btn-primary group"
            >
              Proceed to Checkout
              <ArrowRight className="h-4 w-4 group-hover:translate-x-1 transition-transform" />
            </button>

            <p className="text-xs text-center text-muted-foreground">
              Secure checkout • No payment required yet
            </p>
          </div>

          {/* Help */}
          <div className="card-industrial p-4">
            <h3 className="text-sm font-medium text-foreground mb-2">
              Need Help?
            </h3>
            <p className="text-xs text-muted-foreground">
              Contact our team for custom quotes, bulk orders, or technical
              questions.
            </p>
            <a
              href="mailto:quotes@fracktal.in"
              className="text-xs text-primary hover:underline mt-2 block"
            >
              quotes@fracktal.in
            </a>
          </div>
        </div>
      </div>
    </div>
  );
}
