import { Routes, Route } from 'react-router-dom';
import { CustomerLayout } from '@/components/layout/CustomerLayout';

// Customer pages
import CustomerDashboard from '@/pages/customer/CustomerDashboard';
import UploadPage from '@/pages/customer/UploadPage';
import JobPage from '@/pages/customer/JobPage';
import CheckoutPage from '@/pages/customer/CheckoutPage';
import OrderPage from '@/pages/customer/OrderPage';
import QuoteDetailPage from '@/pages/customer/QuoteDetailPage';
import QuotesListPage from '@/pages/customer/QuotesListPage';
import ProjectsPage from '@/pages/customer/ProjectsPage';
import ProjectDetailPage from '@/pages/customer/ProjectDetailPage';
import OrdersListPage from '@/pages/customer/OrdersListPage';

export function CustomerRouter() {
  return (
    <Routes>
      <Route element={<CustomerLayout />}>
        <Route index element={<CustomerDashboard />} />
        <Route path="upload" element={<UploadPage />} />
        <Route path="job" element={<JobPage />} />
        <Route path="cart" element={<CheckoutPage />} />
        <Route path="checkout" element={<CheckoutPage />} />
        <Route path="order/:id" element={<OrderPage />} />
        <Route path="orders" element={<OrdersListPage />} />
        <Route path="quote/:id" element={<QuoteDetailPage />} />
        <Route path="quotes" element={<QuotesListPage />} />
        <Route path="projects" element={<ProjectsPage />} />
        <Route path="projects/:id" element={<ProjectDetailPage />} />
      </Route>
    </Routes>
  );
}
