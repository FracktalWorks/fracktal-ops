import { Routes, Route } from 'react-router-dom';
import { CustomerLayout } from '@/components/layout/CustomerLayout';

// Customer pages
import CustomerDashboard from '@/pages/customer/CustomerDashboard';
import UploadPage from '@/pages/customer/UploadPage';
import JobPage from '@/pages/customer/JobPage';
import CartPage from '@/pages/customer/CartPage';
import CheckoutPage from '@/pages/customer/CheckoutPage';
import OrderPage from '@/pages/customer/OrderPage';
import QuoteDetailPage from '@/pages/customer/QuoteDetailPage';
import QuotesListPage from '@/pages/customer/QuotesListPage';

export function CustomerRouter() {
  return (
    <Routes>
      <Route element={<CustomerLayout />}>
        <Route index element={<CustomerDashboard />} />
        <Route path="upload" element={<UploadPage />} />
        <Route path="job" element={<JobPage />} />
        <Route path="cart" element={<CartPage />} />
        <Route path="checkout" element={<CheckoutPage />} />
        <Route path="order/:id" element={<OrderPage />} />
        <Route path="quote/:id" element={<QuoteDetailPage />} />
        <Route path="quotes" element={<QuotesListPage />} />
      </Route>
    </Routes>
  );
}
