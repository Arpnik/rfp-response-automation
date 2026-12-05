import { Navigate, Route, Routes } from 'react-router-dom';
import { Layout } from './components/Layout';
import { ImportsPage } from './pages/ImportsPage';
import { InboxPage } from './pages/InboxPage';
import { OrchestrationPage } from './pages/OrchestrationPage';
import { RfpDetailPage } from './pages/RfpDetailPage';
import { RfpListPage } from './pages/RfpListPage';
import { SettingsPage } from './pages/SettingsPage';
import { ShippersPage } from './pages/ShippersPage';

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Navigate to="/inbox" replace />} />
        <Route path="/inbox" element={<InboxPage />} />
        <Route path="/inbox/:emailId" element={<InboxPage />} />
        <Route path="/imports" element={<ImportsPage />} />
        <Route path="/imports/:importId" element={<ImportsPage />} />
        <Route path="/rfps" element={<RfpListPage />} />
        <Route path="/rfps/:rfpRef" element={<RfpDetailPage />} />
        <Route path="/shippers" element={<ShippersPage />} />
        <Route path="/orchestration" element={<OrchestrationPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="/inbox" replace />} />
      </Route>
    </Routes>
  );
}
