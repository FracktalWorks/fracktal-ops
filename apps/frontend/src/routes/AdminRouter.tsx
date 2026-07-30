import { Routes, Route, Navigate } from 'react-router-dom';
import { AdminLayout } from '@/components/layout/AdminLayout';

// Admin pages
import AdminMaterials from '@/pages/admin/AdminMaterials';
import AdminProcesses from '@/pages/admin/AdminProcesses';
import AdminPrinters from '@/pages/admin/AdminPrinters';
import AdminInfill from '@/pages/admin/AdminInfill';
import AdminPricing from '@/pages/admin/AdminPricing';
import AdminSettings from '@/pages/admin/AdminSettings';

export function AdminRouter() {
  return (
    <Routes>
      <Route element={<AdminLayout />}>
        <Route index element={<Navigate to="materials" replace />} />
        <Route path="materials" element={<AdminMaterials />} />
        <Route path="processes" element={<AdminProcesses />} />
        <Route path="printers" element={<AdminPrinters />} />
        <Route path="infill" element={<AdminInfill />} />
        <Route path="pricing" element={<AdminPricing />} />
        <Route path="settings" element={<AdminSettings />} />
      </Route>
    </Routes>
  );
}
