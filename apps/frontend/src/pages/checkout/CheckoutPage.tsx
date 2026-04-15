import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { MainLayout } from '@/components/layout/MainLayout';
import { useJobStore } from '@/store/jobStore';
import type { CustomerInfo, DeliveryMethod } from '@/types/job';
import { 
  CreditCard, 
  ArrowRight, 
  ArrowLeft,
  Truck,
  Package,
  Clock,
  Zap,
  Building2,
  Check
} from 'lucide-react';
import { cn } from '@/lib/utils';

const deliveryOptions: Array<{
  method: DeliveryMethod;
  label: string;
  description: string;
  days: number;
  cost: number;
  icon: typeof Truck;
}> = [
  { method: 'standard', label: 'Standard Delivery', description: '5-7 business days', days: 7, cost: 150, icon: Truck },
  { method: 'express', label: 'Express Delivery', description: '2-3 business days', days: 3, cost: 350, icon: Zap },
  { method: 'pickup', label: 'Factory Pickup', description: 'Ready in 3-5 days', days: 5, cost: 0, icon: Building2 },
];

export default function CheckoutPage() {
  const navigate = useNavigate();
  const { cart, getCartTotal, setCustomerInfo, setDeliveryInfo, placeOrder } = useJobStore();

  const [formData, setFormData] = useState<CustomerInfo>({
    name: '',
    company: '',
    email: '',
    phone: '',
    poNumber: '',
    address: {
      line1: '',
      line2: '',
      city: '',
      state: '',
      postalCode: '',
      country: 'India',
    },
  });

  const [selectedDelivery, setSelectedDelivery] = useState<DeliveryMethod>('standard');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});

  // Redirect if cart is empty
  if (cart.length === 0) {
    navigate('/upload');
    return null;
  }

  const subtotal = getCartTotal();
  const delivery = deliveryOptions.find(d => d.method === selectedDelivery)!;
  const tax = subtotal * 0.18;
  const total = subtotal + delivery.cost + tax;

  const validateForm = (): boolean => {
    const newErrors: Record<string, string> = {};

    if (!formData.name.trim()) newErrors.name = 'Name is required';
    if (!formData.email.trim()) newErrors.email = 'Email is required';
    else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(formData.email)) newErrors.email = 'Invalid email';
    if (!formData.phone.trim()) newErrors.phone = 'Phone is required';
    if (!formData.address.line1.trim()) newErrors.line1 = 'Address is required';
    if (!formData.address.city.trim()) newErrors.city = 'City is required';
    if (!formData.address.state.trim()) newErrors.state = 'State is required';
    if (!formData.address.postalCode.trim()) newErrors.postalCode = 'PIN code is required';

    setErrors(newErrors);
    return Object.keys(newErrors).length === 0;
  };

  const handleSubmit = async () => {
    if (!validateForm()) return;

    setIsSubmitting(true);

    // Save customer and delivery info
    setCustomerInfo(formData);
    setDeliveryInfo({
      method: selectedDelivery,
      estimatedDays: delivery.days,
      cost: delivery.cost,
    });

    // Simulate API call
    await new Promise(resolve => setTimeout(resolve, 1500));

    // Place order
    const order = placeOrder();
    
    if (order) {
      navigate(`/order/${order.id}`);
    }

    setIsSubmitting(false);
  };

  const updateField = (field: string, value: string) => {
    if (field.startsWith('address.')) {
      const addressField = field.replace('address.', '');
      setFormData({
        ...formData,
        address: { ...formData.address, [addressField]: value },
      });
    } else {
      setFormData({ ...formData, [field]: value });
    }
    // Clear error on change
    if (errors[field.replace('address.', '')]) {
      setErrors({ ...errors, [field.replace('address.', '')]: '' });
    }
  };

  return (
    <MainLayout>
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
          <button
            onClick={() => navigate('/checkout')}
            className="btn-secondary"
          >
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
                  <label className="text-sm font-medium text-foreground">Full Name *</label>
                  <input
                    type="text"
                    value={formData.name}
                    onChange={(e) => updateField('name', e.target.value)}
                    className={cn('input-field mt-1.5', errors.name && 'border-destructive')}
                    placeholder="John Doe"
                  />
                  {errors.name && <p className="text-xs text-destructive mt-1">{errors.name}</p>}
                </div>
                <div>
                  <label className="text-sm font-medium text-foreground">Company</label>
                  <input
                    type="text"
                    value={formData.company}
                    onChange={(e) => updateField('company', e.target.value)}
                    className="input-field mt-1.5"
                    placeholder="ACME Corp"
                  />
                </div>
                <div>
                  <label className="text-sm font-medium text-foreground">Email *</label>
                  <input
                    type="email"
                    value={formData.email}
                    onChange={(e) => updateField('email', e.target.value)}
                    className={cn('input-field mt-1.5', errors.email && 'border-destructive')}
                    placeholder="john@example.com"
                  />
                  {errors.email && <p className="text-xs text-destructive mt-1">{errors.email}</p>}
                </div>
                <div>
                  <label className="text-sm font-medium text-foreground">Phone *</label>
                  <input
                    type="tel"
                    value={formData.phone}
                    onChange={(e) => updateField('phone', e.target.value)}
                    className={cn('input-field mt-1.5', errors.phone && 'border-destructive')}
                    placeholder="+91 98765 43210"
                  />
                  {errors.phone && <p className="text-xs text-destructive mt-1">{errors.phone}</p>}
                </div>
                <div className="sm:col-span-2">
                  <label className="text-sm font-medium text-foreground">PO Number (Optional)</label>
                  <input
                    type="text"
                    value={formData.poNumber}
                    onChange={(e) => updateField('poNumber', e.target.value)}
                    className="input-field mt-1.5"
                    placeholder="PO-12345"
                  />
                </div>
              </div>
            </div>

            {/* Shipping Address */}
            <div className="card-industrial p-5 space-y-4">
              <h2 className="font-semibold text-foreground">Shipping Address</h2>
              
              <div className="grid gap-4">
                <div>
                  <label className="text-sm font-medium text-foreground">Address Line 1 *</label>
                  <input
                    type="text"
                    value={formData.address.line1}
                    onChange={(e) => updateField('address.line1', e.target.value)}
                    className={cn('input-field mt-1.5', errors.line1 && 'border-destructive')}
                    placeholder="123 Main Street"
                  />
                  {errors.line1 && <p className="text-xs text-destructive mt-1">{errors.line1}</p>}
                </div>
                <div>
                  <label className="text-sm font-medium text-foreground">Address Line 2</label>
                  <input
                    type="text"
                    value={formData.address.line2}
                    onChange={(e) => updateField('address.line2', e.target.value)}
                    className="input-field mt-1.5"
                    placeholder="Apt, Suite, Building (optional)"
                  />
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  <div>
                    <label className="text-sm font-medium text-foreground">City *</label>
                    <input
                      type="text"
                      value={formData.address.city}
                      onChange={(e) => updateField('address.city', e.target.value)}
                      className={cn('input-field mt-1.5', errors.city && 'border-destructive')}
                      placeholder="Bangalore"
                    />
                    {errors.city && <p className="text-xs text-destructive mt-1">{errors.city}</p>}
                  </div>
                  <div>
                    <label className="text-sm font-medium text-foreground">State *</label>
                    <input
                      type="text"
                      value={formData.address.state}
                      onChange={(e) => updateField('address.state', e.target.value)}
                      className={cn('input-field mt-1.5', errors.state && 'border-destructive')}
                      placeholder="Karnataka"
                    />
                    {errors.state && <p className="text-xs text-destructive mt-1">{errors.state}</p>}
                  </div>
                  <div>
                    <label className="text-sm font-medium text-foreground">PIN Code *</label>
                    <input
                      type="text"
                      value={formData.address.postalCode}
                      onChange={(e) => updateField('address.postalCode', e.target.value)}
                      className={cn('input-field mt-1.5', errors.postalCode && 'border-destructive')}
                      placeholder="560001"
                    />
                    {errors.postalCode && <p className="text-xs text-destructive mt-1">{errors.postalCode}</p>}
                  </div>
                  <div>
                    <label className="text-sm font-medium text-foreground">Country</label>
                    <input
                      type="text"
                      value={formData.address.country}
                      disabled
                      className="input-field mt-1.5 bg-muted"
                    />
                  </div>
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
                    onClick={() => setSelectedDelivery(option.method)}
                    className={cn(
                      'flex items-center gap-4 p-4 rounded-lg border transition-all text-left',
                      selectedDelivery === option.method
                        ? 'border-primary bg-primary/10'
                        : 'border-border hover:border-primary/50'
                    )}
                  >
                    <div className={cn(
                      'h-10 w-10 rounded-lg flex items-center justify-center',
                      selectedDelivery === option.method ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground'
                    )}>
                      <option.icon className="h-5 w-5" />
                    </div>
                    <div className="flex-1">
                      <p className="font-medium text-foreground">{option.label}</p>
                      <p className="text-xs text-muted-foreground">{option.description}</p>
                    </div>
                    <div className="text-right">
                      <p className="font-mono font-semibold text-foreground">
                        {option.cost === 0 ? 'Free' : `₹${option.cost}`}
                      </p>
                    </div>
                    {selectedDelivery === option.method && (
                      <Check className="h-5 w-5 text-primary" />
                    )}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* Order Summary */}
          <div className="space-y-4">
            <div className="card-industrial p-5 space-y-4 sticky top-6">
              <h2 className="font-semibold text-foreground">Order Summary</h2>

              {/* Items preview */}
              <div className="space-y-2 max-h-48 overflow-y-auto">
                {cart.map((item) => (
                  <div key={item.jobItemId} className="flex items-center gap-3 p-2 rounded bg-muted/30">
                    <div className="h-10 w-10 rounded bg-muted flex items-center justify-center shrink-0">
                      <Package className="h-4 w-4 text-muted-foreground" />
                    </div>
                    <div className="flex-1 min-w-0">
                      <p className="text-xs font-mono truncate">{item.jobItem.file.name}</p>
                      <p className="text-xs text-muted-foreground">Qty: {item.quantity}</p>
                    </div>
                    <p className="text-xs font-mono">₹{item.totalPrice.toFixed(0)}</p>
                  </div>
                ))}
              </div>

              <div className="space-y-3 text-sm pt-4 border-t border-border">
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Subtotal</span>
                  <span className="font-mono text-foreground">₹{subtotal.toFixed(0)}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Shipping</span>
                  <span className="font-mono text-foreground">
                    {delivery.cost === 0 ? 'Free' : `₹${delivery.cost}`}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">GST (18%)</span>
                  <span className="font-mono text-foreground">₹{tax.toFixed(0)}</span>
                </div>
              </div>

              <div className="pt-4 border-t border-border">
                <div className="flex justify-between items-center">
                  <span className="font-semibold text-foreground">Total</span>
                  <span className="font-mono font-bold text-2xl text-foreground">₹{total.toFixed(0)}</span>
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
    </MainLayout>
  );
}
