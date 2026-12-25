import { HashRouter, Navigate, Route, Routes } from 'react-router-dom';
import { AuthProvider } from './auth/AuthProvider';
import Layout from './components/Layout';
import ErrorBoundary from './components/ErrorBoundary';
import AlertsPage from './pages/AlertsPage';
import AgentWorkbenchPage from './pages/AgentWorkbenchPage';
import AuditPage from './pages/AuditPage';
import LearningPage from './pages/LearningPage';
import LoginPage from './pages/LoginPage';
import NotFoundPage from './pages/NotFoundPage';
import OverviewPage from './pages/OverviewPage';
import RulesAndItemsPage from './pages/RulesAndItemsPage';
import SessionsPage from './pages/SessionsPage';
import SettingsPage from './pages/SettingsPage';

export default function App() {
  return (
    <AuthProvider>
      <HashRouter>
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<Navigate to="/overview" replace />} />
            <Route
              path="/overview"
              element={
                <ErrorBoundary>
                  <OverviewPage />
                </ErrorBoundary>
              }
            />
            <Route
              path="/agent"
              element={
                <ErrorBoundary>
                  <AgentWorkbenchPage />
                </ErrorBoundary>
              }
            />
            <Route
              path="/sessions"
              element={
                <ErrorBoundary>
                  <SessionsPage />
                </ErrorBoundary>
              }
            />
            <Route
              path="/alerts"
              element={
                <ErrorBoundary>
                  <AlertsPage />
                </ErrorBoundary>
              }
            />
            <Route
              path="/learning"
              element={
                <ErrorBoundary>
                  <LearningPage />
                </ErrorBoundary>
              }
            />
            <Route
              path="/login"
              element={
                <ErrorBoundary>
                  <LoginPage />
                </ErrorBoundary>
              }
            />
            <Route
              path="/rules"
              element={
                <ErrorBoundary>
                  <RulesAndItemsPage />
                </ErrorBoundary>
              }
            />
            <Route
              path="/audit"
              element={
                <ErrorBoundary>
                  <AuditPage />
                </ErrorBoundary>
              }
            />
            <Route
              path="/settings"
              element={
                <ErrorBoundary>
                  <SettingsPage />
                </ErrorBoundary>
              }
            />
            <Route path="*" element={<NotFoundPage />} />
          </Route>
        </Routes>
      </HashRouter>
    </AuthProvider>
  );
}
