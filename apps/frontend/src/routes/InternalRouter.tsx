import { Routes, Route } from 'react-router-dom';
import { InternalLayout } from '@/components/layout/InternalLayout';

// Internal pages
import InternalDashboard from '@/pages/internal/InternalDashboard';
import InternalQuoteBuilder from '@/pages/internal/InternalQuoteBuilder';
import InternalQuoteDetail from '@/pages/internal/InternalQuoteDetail';
import InternalQuotesList from '@/pages/internal/InternalQuotesList';
import InternalOrdersList from '@/pages/internal/InternalOrdersList';

export function InternalRouter() {
  return (
    <Routes>
      <Route element={<InternalLayout />}>
        <Route index element={<InternalDashboard />} />
        <Route path="quote/new" element={<InternalQuoteBuilder />} />
        <Route path="quote/:id" element={<InternalQuoteDetail />} />
        <Route path="quotes" element={<InternalQuotesList />} />
        <Route path="orders" element={<InternalOrdersList />} />
      </Route>
    </Routes>
  );
}
