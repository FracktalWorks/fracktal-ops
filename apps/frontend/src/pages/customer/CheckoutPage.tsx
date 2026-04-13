import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useCustomerJobStore } from '@/store/customerJobStore';
import { useUIStore } from '@/store/uiStore';
import type { CustomerInfo, DeliveryInfo, PaymentInfo } from '@/types/customer';
import {
  CreditCard,
  ArrowRight,
  ArrowLeft,
  Truck,
  Package,
  Clock,
  Zap,
  Building2,
  Check,
  AlertCircle,
} from 'lucide-react';
import { cn } from '@/lib/utils';

const deliveryOptions = [
  {
    method: 'pickup' as const,
    label: 'Factory Pickup',
    description: 'Pick up from our facility',
    days: 3,
    cost: 0,
    icon: Building2,
  },
  {
    method: 'courier' as const,
    label: 'Standard Courier',
    description: '5-7 business days',
    days: 7,
    cost: 150,
    icon: Truck,
  },
];

const paymentOptions = [
  { method: 'bank_transfer' as const, label: 'Bank Transfer', description: 'Pay via NEFT/RTGS' },
  { method: 'upi' as const, label: 'UPI', description: 'Pay via UPI' },
  { method: 'pay_later' as const, label: 'Pay Later', description: 'Invoice on delivery' },
];

interface FormErrors {
  fullName?: string;
  email?: string;
  phone?: string;
  addressLine1?: string;
  city?: string;
  state?: string;
  postalCode?: string;
}

export default function CheckoutPage() {
  const navigate = useNavigate();
  const { cart, getCartTotal, setCheckoutInfo, placeOrder } = useCustomerJobStore();
  const { addNotification } = useUIStore();

  const [customer, setCustomer] = useState<CustomerInfo>({
    fullName: '',
    company: '',
    email: '',
    phone: '',
  });

  const [delivery, setDelivery] = useState<DeliveryInfo>({
    method: 'pickup',
    address: {
      line1: '',
      line2: '',
      city: '',
      state: '',
      postalCode: '',
      country: 'India',
    },
  });

  const [payment, setPayment] = useState<PaymentInfo>({
    method: 'bank_transfer',
  });

  const [notes, setNotes] = useState('');
  const [errors, setErrors] = useState<FormErrors>({});
  const [isSubmitting, setIsSubmitting] = useState(false);

  // Redirect if cart is empty
  if (cart.length === 0) {
    navigate('/cart');
    return null;
  }

  const subtotal = getCartTotal();
  const selectedDelivery = deliveryOptions.find((d) => d.method === delivery.method)!;
  const tax = subtotal * 0.18;
  const total = subtotal + selectedDelivery.cost + tax;

  const validateForm = (): boolean => {
    const newErrors: FormErrors = {};

    if (!customer.fullName.trim()) {
      newErrors.fullName = 'Full name is required';
    }

    if (!customer.email.trim()) {
      newErrors.email = 'Email is required';
    } else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(customer.email)) {
      newErrors.email = 'Invalid email address';
    }

    if (!customer.phone.trim()) {
      newErrors.phone = 'Phone number is required';
    } else if (!/^[+]?[\d\s-]{10,}$/.test(customer.phone)) {
      newErrors.phone = 'Invalid phone number';
    }

    if (delivery.method === 'courier') {
      if (!delivery.address?.line1.trim()) {
        newErrors.addressLine1 = 'Address is required';
      }
      if (!delivery.address?.city.trim()) {
        newErrors.city = 'City is required';
      }
      if (!delivery.address?.state.trim()) {
        newErrors.state = 'State is required';
      }
      if (!delivery.address?.postalCode.trim()) {
        newErrors.postalCode = 'PIN code is required';
      }
    }

    setErrors(newErrors);
    return Object.keys(newErrors).length === 0;
  };

  const handleSubmit = async () => {
    if (!validateForm()) {
      addNotification({
        type: 'error',
        title: 'Validation Error',
        message: 'Please fill in all required fields',
      });
      return;
    }

    setIsSubmitting(true);

    // Save checkout info
    setCheckoutInfo({
      customer,
      delivery,
      payment,
      notes,
    });

    // Simulate API call
    await new Promise((resolve) => setTimeout(resolve, 1500));

    // Place order
    const order = placeOrder();

    if (order) {
      addNotification({
        type: 'success',
        title: 'Order Placed!',
        message: `Your order ${order.orderNumber} has been placed successfully`,
      });
      navigate(`/order/${order.id}`);
    } else {
      addNotification({
        type: 'error',
        title: 'Error',
        message: 'Failed to place order. Please try again.',
      });
    }

    setIsSubmitting(false);
  };

  return (
    <div className="max-w-5xl mx-auto space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="animate-fade-in">
          <div className="flex items-center gap-3 mb-1">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
              <CreditCard className="h-5 w-5 text-primary" />
            </div>
            <h1 className="text-3xl font-bold text-foreground">Checkout</h1>
          </div>
          <p className="text-muted-foreground ml-[52px]">
            Complete your order details
          </p>
        </div>
        <button onClick={() => navigate('/cart')} className="btn-secondary">
          <ArrowLeft className="h-4 w-4" />
          Back to Cart
        </button>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        {/* Form */}
        <div className="lg:col-span-2 space-y-6">
          {/* Contact Information */}
          <div className="card-industrial p-5 space-y-4">
            <h2 className="font-semibold text-foreground">Contact Information</h2>

            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label className="text-sm font-medium text-foreground">
                  Full Name *
                </label>
                <input
                  type="text"
                  value={customer.fullName}
                  onChange={(e) =>
                    setCustomer({ ...customer, fullName: e.target.value })
                  }
                  className={cn('input-field mt-1.5', errors.fullName && 'border-destructive')}
                  placeholder="John Doe"
                />
                {errors.fullName && (
                  <p className="text-xs text-destructive mt-1 flex items-center gap-1">
                    <AlertCircle className="h-3 w-3" />
                    {errors.fullName}
                  </p>
                )}
              </div>
              <div>
                <label className="text-sm font-medium text-foreground">
                  Company (Optional)
                </label>
                <input
                  type="text"
                  value={customer.company}
                  onChange={(e) =>
                    setCustomer({ ...customer, company: e.target.value })
                  }
                  className="input-field mt-1.5"
                  placeholder="ACME Corp"
                />
              </div>
              <div>
                <label className="text-sm font-medium text-foreground">Email *</label>
                <input
                  type="email"
                  value={customer.email}
                  onChange={(e) =>
                    setCustomer({ ...customer, email: e.target.value })
                  }
                  className={cn('input-field mt-1.5', errors.email && 'border-destructive')}
                  placeholder="john@example.com"
                />
                {errors.email && (
                  <p className="text-xs text-destructive mt-1 flex items-center gap-1">
                    <AlertCircle className="h-3 w-3" />
                    {errors.email}
                  </p>
                )}
              </div>
              <div>
                <label className="text-sm font-medium text-foreground">Phone *</label>
                <input
                  type="tel"
                  value={customer.phone}
                  onChange={(e) =>
                    setCustomer({ ...customer, phone: e.target.value })
                  }
                  className={cn('input-field mt-1.5', errors.phone && 'border-destructive')}
                  placeholder="+91 98765 43210"
                />
                {errors.phone && (
                  <p className="text-xs text-destructive mt-1 flex items-center gap-1">
                    <AlertCircle className="h-3 w-3" />
                    {errors.phone}
                  </p>
                )}
              </div>
            </div>
          </div>

          {/* Delivery Method */}
          <div className="card-industrial p-5 space-y-4">
            <h2 className="font-semibold text-foreground">Delivery Method</h2>

            <div className="grid gap-3">
              {deliveryOptions.map((option) => (
                <button
                  key={option.method}
                  onClick={() => setDelivery({ ...delivery, method: option.method })}
                  className={cn(
                    'flex items-center gap-4 p-4 rounded-lg border transition-all text-left',
                    delivery.method === option.method
                      ? 'border-primary bg-primary/10'
                      : 'border-border hover:border-primary/50'
                  )}
                >
                  <div
                    className={cn(
                      'h-10 w-10 rounded-lg flex items-center justify-center',
                      delivery.method === option.method
                        ? 'bg-primary text-primary-foreground'
                        : 'bg-muted text-muted-foreground'
                    )}
                  >
                    <option.icon className="h-5 w-5" />
                  </div>
                  <div className="flex-1">
                    <p className="font-medium text-foreground">{option.label}</p>
                    <p className="text-xs text-muted-foreground">
                      {option.description}
                    </p>
                  </div>
                  <div className="text-right">
                    <p className="font-mono font-semibold text-foreground">
                      {option.cost === 0 ? 'Free' : `₹${option.cost}`}
                    </p>
                  </div>
                  {delivery.method === option.method && (
                    <Check className="h-5 w-5 text-primary" />
                  )}
                </button>
              ))}
            </div>

            {/* Address fields for courier */}
            {delivery.method === 'courier' && (
              <div className="grid gap-4 pt-4 border-t border-border">
                <div>
                  <label className="text-sm font-medium text-foreground">
                    Address Line 1 *
                  </label>
                  <input
                    type="text"
                    value={delivery.address?.line1}
                    onChange={(e) =>
                      setDelivery({
                        ...delivery,
                        address: { ...delivery.address!, line1: e.target.value },
                      })
                    }
                    className={cn(
                      'input-field mt-1.5',
                      errors.addressLine1 && 'border-destructive'
                    )}
                    placeholder="123 Main Street"
                  />
                  {errors.addressLine1 && (
                    <p className="text-xs text-destructive mt-1">{errors.addressLine1}</p>
                  )}
                </div>
                <div>
                  <label className="text-sm font-medium text-foreground">
                    Address Line 2
                  </label>
                  <input
                    type="text"
                    value={delivery.address?.line2}
                    onChange={(e) =>
                      setDelivery({
                        ...delivery,
                        address: { ...delivery.address!, line2: e.target.value },
                      })
                    }
                    className="input-field mt-1.5"
                    placeholder="Apt, Suite, Building"
                  />
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  <div>
                    <label className="text-sm font-medium text-foreground">City *</label>
                    <input
                      type="text"
                      value={delivery.address?.city}
                      onChange={(e) =>
                        setDelivery({
                          ...delivery,
                          address: { ...delivery.address!, city: e.target.value },
                        })
                      }
                      className={cn('input-field mt-1.5', errors.city && 'border-destructive')}
                      placeholder="Bangalore"
                    />
                    {errors.city && (
                      <p className="text-xs text-destructive mt-1">{errors.city}</p>
                    )}
                  </div>
                  <div>
                    <label className="text-sm font-medium text-foreground">State *</label>
                    <input
                      type="text"
                      value={delivery.address?.state}
                      onChange={(e) =>
                        setDelivery({
                          ...delivery,
                          address: { ...delivery.address!, state: e.target.value },
                        })
                      }
                      className={cn('input-field mt-1.5', errors.state && 'border-destructive')}
                      placeholder="Karnataka"
                    />
                    {errors.state && (
                      <p className="text-xs text-destructive mt-1">{errors.state}</p>
                    )}
                  </div>
                  <div>
                    <label className="text-sm font-medium text-foreground">
                      PIN Code *
                    </label>
                    <input
                      type="text"
                      value={delivery.address?.postalCode}
                      onChange={(e) =>
                        setDelivery({
                          ...delivery,
                          address: { ...delivery.address!, postalCode: e.target.value },
                        })
                      }
                      className={cn(
                        'input-field mt-1.5',
                        errors.postalCode && 'border-destructive'
                      )}
                      placeholder="560001"
                    />
                    {errors.postalCode && (
                      <p className="text-xs text-destructive mt-1">{errors.postalCode}</p>
                    )}
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* Payment Method */}
          <div className="card-industrial p-5 space-y-4">
            <h2 className="font-semibold text-foreground">Payment Method</h2>

            <div className="grid gap-2">
              {paymentOptions.map((option) => (
                <button
                  key={option.method}
                  onClick={() => setPayment({ method: option.method })}
                  className={cn(
                    'flex items-center gap-3 p-3 rounded-lg border transition-all text-left',
                    payment.method === option.method
                      ? 'border-primary bg-primary/10'
                      : 'border-border hover:border-primary/50'
                  )}
                >
                  <div
                    className={cn(
                      'h-4 w-4 rounded-full border-2 flex items-center justify-center',
                      payment.method === option.method
                        ? 'border-primary'
                        : 'border-muted-foreground'
                    )}
                  >
                    {payment.method === option.method && (
                      <div className="h-2 w-2 rounded-full bg-primary" />
                    )}
                  </div>
                  <div>
                    <p className="font-medium text-foreground">{option.label}</p>
                    <p className="text-xs text-muted-foreground">{option.description}</p>
                  </div>
                </button>
              ))}
            </div>
          </div>

          {/* Notes */}
          <div className="card-industrial p-5 space-y-4">
            <h2 className="font-semibold text-foreground">Order Notes (Optional)</h2>
            <textarea
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              className="input-field min-h-[100px] resize-none"
              placeholder="Any special instructions for your order..."
            />
          </div>
        </div>

        {/* Order Summary */}
        <div className="space-y-4">
          <div className="card-industrial p-5 space-y-4 sticky top-6">
            <h2 className="font-semibold text-foreground">Order Summary</h2>

            {/* Items preview */}
            <div className="space-y-2 max-h-48 overflow-y-auto">
              {cart.map((item) => (
                <div
                  key={item.jobItemId}
                  className="flex items-center gap-3 p-2 rounded bg-muted/30"
                >
                  <div className="h-10 w-10 rounded bg-muted flex items-center justify-center shrink-0">
                    <Package className="h-4 w-4 text-muted-foreground" />
                  </div>
                  <div className="flex-1 min-w-0">
                    <p className="text-xs font-mono truncate">
                      {item.jobItem.file.name}
                    </p>
                    <p className="text-xs text-muted-foreground">
                      Qty: {item.quantity}
                    </p>
                  </div>
                  <p className="text-xs font-mono">
                    ₹{item.totalPrice.toLocaleString()}
                  </p>
                </div>
              ))}
            </div>

            <div className="space-y-3 text-sm pt-4 border-t border-border">
              <div className="flex justify-between">
                <span className="text-muted-foreground">Subtotal</span>
                <span className="font-mono text-foreground">
                  ₹{subtotal.toLocaleString()}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground">Shipping</span>
                <span className="font-mono text-foreground">
                  {selectedDelivery.cost === 0
                    ? 'Free'
                    : `₹${selectedDelivery.cost}`}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground">GST (18%)</span>
                <span className="font-mono text-foreground">
                  ₹{tax.toLocaleString()}
                </span>
              </div>
            </div>

            <div className="pt-4 border-t border-border">
              <div className="flex justify-between items-center">
                <span className="font-semibold text-foreground">Total</span>
                <span className="font-mono font-bold text-2xl text-foreground">
                  ₹{total.toLocaleString()}
                </span>
              </div>
            </div>

            <button
              onClick={handleSubmit}
              disabled={isSubmitting}
              className="w-full btn-primary group"
            >
              {isSubmitting ? (
                <>
                  <Clock className="h-4 w-4 animate-spin" />
                  Processing...
                </>
              ) : (
                <>
                  Place Order
                  <ArrowRight className="h-4 w-4 group-hover:translate-x-1 transition-transform" />
                </>
              )}
            </button>

            <p className="text-xs text-center text-muted-foreground">
              By placing this order, you agree to our terms and conditions
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
