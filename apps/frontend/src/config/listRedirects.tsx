import { Navigate, type RouteObject } from 'react-router-dom';

/** The Needs a quote tab of Orders & quotes, where All Quotes' requests now live. */
export const NEEDS_QUOTE_LIST_URL = '/dashboard/orders?stage=needs_quote';

/**
 * All Quotes merged into Orders & quotes (task 1537). Its old URLs, and the
 * older /internal one, open the Needs a quote tab. Top level, not under
 * /dashboard, so the redirect happens before the dashboard's sign-in gate.
 */
export const ordersAndQuotesRedirects: RouteObject[] = [
  { path: '/dashboard/quotes', element: <Navigate to={NEEDS_QUOTE_LIST_URL} replace /> },
  { path: '/internal/quotes', element: <Navigate to={NEEDS_QUOTE_LIST_URL} replace /> },
];
