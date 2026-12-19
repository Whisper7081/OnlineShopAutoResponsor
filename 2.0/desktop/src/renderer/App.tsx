import { HashRouter, Navigate, Route, Routes } from 'react-router-dom';
import Layout from './components/Layout';
import AlertsPage from './pages/AlertsPage';
import AuditPage from './pages/AuditPage';
import LearningPage from './pages/LearningPage';
import LoginPage from './pages/LoginPage';
import OverviewPage from './pages/OverviewPage';
import RulesAndItemsPage from './pages/RulesAndItemsPage';
import SessionsPage from './pages/SessionsPage';
import SettingsPage from './pages/SettingsPage';

export default function App() {
  return (
    <HashRouter>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<Navigate to="/overview" replace />} />
          <Route path="/overview" element={<OverviewPage />} />
          <Route path="/sessions" element={<SessionsPage />} />
          <Route path="/alerts" element={<AlertsPage />} />
          <Route path="/learning" element={<LearningPage />} />
          <Route path="/login" element={<LoginPage />} />
          <Route path="/rules" element={<RulesAndItemsPage />} />
          <Route path="/audit" element={<AuditPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="*" element={<Navigate to="/sessions" replace />} />
        </Route>
      </Routes>
    </HashRouter>
  );
}
