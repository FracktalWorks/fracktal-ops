// What the customer's order page says about where an order is: the header
// (title + subtitle) and the "What's Next?" card. One table, so the two can't
// drift apart (#476, #485).
//
// Order of checks matters and matches the backend's review_stage:
// a cancelled/refunded order wins over everything, then the quote loop
// (declined, sent, being prepared), then payment, then fulfilment.
//
// No copy promises email: production email isn't set up yet (#395), so
// customers are pointed at this page instead.

export type OrderStatusTone = 'danger' | 'info' | 'pending' | 'warning' | 'success';

export type OrderStatusIcon =
  | 'stopped'
  | 'quote'
  | 'review'
  | 'payment'
  | 'production'
  | 'shipped'
  | 'delivered'
  | 'placed';

export interface OrderStatusCopy {
  key: string;
  title: string;
  subtitle: string;
  nextStep: string;
  tone: OrderStatusTone;
  icon: OrderStatusIcon;
  /** A link the What's Next card shows, when the next step happens elsewhere. */
  action?: { label: string; to: string };
}

export interface OrderStatusInput {
  status: string;
  reviewStage?: string | null;
  reviewBeforePayment?: boolean | null;
}

const COPY: Record<string, Omit<OrderStatusCopy, 'key'>> = {
  cancelled: {
    title: 'Order Cancelled',
    subtitle: 'No parts will be made for this order.',
    nextStep: 'You can start a new order anytime.',
    tone: 'danger',
    icon: 'stopped',
  },
  refunded: {
    title: 'Order Refunded',
    subtitle: 'Your payment was refunded and no parts will be made.',
    nextStep: 'You can start a new order anytime.',
    tone: 'danger',
    icon: 'stopped',
  },
  quote_rejected: {
    title: 'Quote declined',
    subtitle: 'You declined this quote. Our team has your feedback.',
    nextStep: 'Nothing is made or charged unless you accept a quote.',
    tone: 'danger',
    icon: 'stopped',
  },
  quote_sent: {
    title: 'Your Quote Is Ready',
    subtitle: 'Our engineers have prepared a quote for your parts.',
    nextStep: 'Accept it above with Accept quote and pay, or decline it. Production starts once payment is confirmed.',
    tone: 'info',
    icon: 'quote',
  },
  needs_quote: {
    title: 'Order Under Review',
    subtitle: 'Our engineers are reviewing your parts and preparing a quote.',
    nextStep: 'When the quote is ready it appears in My Quotes. Nothing is charged until you accept it.',
    tone: 'pending',
    icon: 'review',
  },
  pending_payment: {
    title: 'Awaiting payment',
    subtitle: 'Payment for this order hasn’t been completed yet.',
    nextStep: 'Use Retry Payment above so we can start on your order.',
    tone: 'warning',
    icon: 'payment',
  },
  quote_approved: {
    title: 'Quote accepted',
    subtitle: 'You accepted the quote for this order.',
    nextStep: 'Complete payment to start production.',
    tone: 'warning',
    icon: 'payment',
  },
  in_production: {
    title: 'In Production',
    subtitle: 'Your parts are being made.',
    nextStep: 'Your order moves through manufacturing and quality checks. Follow its progress on this page.',
    tone: 'info',
    icon: 'production',
  },
  ready: {
    title: 'Order Ready',
    subtitle: 'Your parts are made and checked.',
    nextStep: 'It will be dispatched, or be ready for pickup, shortly.',
    tone: 'info',
    icon: 'production',
  },
  shipped: {
    title: 'Order Shipped',
    subtitle: 'Your order is on its way.',
    nextStep: 'Follow its progress on this page until it’s delivered.',
    tone: 'info',
    icon: 'shipped',
  },
  delivered: {
    title: 'Order Delivered',
    subtitle: 'Your order has been delivered.',
    nextStep: 'Thank you for printing with Fracktal Works!',
    tone: 'success',
    icon: 'delivered',
  },
  paid: {
    title: 'Payment Received',
    subtitle: 'Thank you, your order is confirmed.',
    nextStep: 'Our team will start production. Follow its progress on this page.',
    tone: 'success',
    icon: 'placed',
  },
  // Staff confirmed it. Not "paid": a pay-later or bank-transfer order can be
  // confirmed before its payment arrives.
  confirmed: {
    title: 'Order Confirmed',
    subtitle: 'Our team has confirmed your order.',
    nextStep: 'Production starts next. Follow its progress on this page.',
    tone: 'success',
    icon: 'placed',
  },
  placed: {
    title: 'Order Placed Successfully!',
    subtitle: 'Thank you for your order.',
    nextStep: 'Our team will review your order and start production. Follow its progress on this page.',
    tone: 'success',
    icon: 'placed',
  },
};

const STATUS_ALIASES: Record<string, string> = {
  quality_check: 'in_production',
};

export function orderStatusKey(order: OrderStatusInput): string {
  const { status, reviewStage } = order;
  if (status === 'cancelled' || status === 'refunded') return status;
  if (reviewStage === 'quote_rejected') return 'quote_rejected';
  if (reviewStage === 'quote_sent') return 'quote_sent';
  if (reviewStage === 'needs_quote' || (order.reviewBeforePayment && status === 'placed')) return 'needs_quote';
  const key = STATUS_ALIASES[status] ?? status;
  return key in COPY ? key : 'placed';
}

// While online payment is paused, the steps that pointed at a Pay button
// say who acts next instead (see lib/checkoutMode.ts).
const OFFLINE_NEXT_STEP: Partial<Record<string, string>> = {
  quote_sent: 'Review the quote, then accept or decline it. Once you accept, our team will send you payment details.',
  pending_payment: "Our team will send you payment details. We start production as soon as your payment is received. You don't need to do anything until then.",
  quote_approved: "Our team will send you payment details. We start production as soon as your payment is received. You don't need to do anything until then.",
};

export function getOrderStatusCopy(
  order: OrderStatusInput,
  { onlinePayments = true }: { onlinePayments?: boolean } = {},
): OrderStatusCopy {
  const key = orderStatusKey(order);
  const copy = { key, ...COPY[key] };
  if (!onlinePayments && OFFLINE_NEXT_STEP[key]) copy.nextStep = OFFLINE_NEXT_STEP[key] as string;
  return copy;
}
