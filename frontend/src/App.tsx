import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { OpsAuthProvider, useOpsAuth } from './auth/OpsAuthContext';
import { OpsLayout, ProtectedOpsRoute } from './components/ops/OpsLayout';
import { CustomerPortalPlaceholderPage } from './pages/CustomerPortalPlaceholderPage';
import { OpsCaseDetailPage } from './pages/OpsCaseDetailPage';
import { OpsCasesPage } from './pages/OpsCasesPage';
import { OpsComingSoonPage } from './pages/OpsComingSoonPage';
import { OpsDashboardPage } from './pages/OpsDashboardPage';
import { OpsLoginPage } from './pages/OpsLoginPage';

function ProtectedDashboardRoute() {
  const { logout } = useOpsAuth();
  return <OpsDashboardPage onUnauthorized={(msg) => logout(msg)} />;
}

function ProtectedCasesRoute() {
  const { logout } = useOpsAuth();
  return <OpsCasesPage onUnauthorized={(msg) => logout(msg)} />;
}

function ProtectedCaseDetailRoute() {
  const { logout } = useOpsAuth();
  return <OpsCaseDetailPage onUnauthorized={(msg) => logout(msg)} />;
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<CustomerPortalPlaceholderPage />} />
      <Route path="/ops/login" element={<OpsLoginPage />} />
      <Route
        path="/ops"
        element={
          <ProtectedOpsRoute>
            <OpsLayout />
          </ProtectedOpsRoute>
        }
      >
        <Route index element={<Navigate to="/ops/overview" replace />} />
        <Route path="overview" element={<ProtectedDashboardRoute />} />
        <Route path="cases" element={<ProtectedCasesRoute />} />
        <Route path="cases/:caseReference" element={<ProtectedCaseDetailRoute />} />
        <Route
          path="conversations"
          element={
            <OpsComingSoonPage
              sectionTitle="Conversations"
              endpointPath="/api/v1/ops/conversations"
              description="Paginated customer conversation browsing, draft revision history, and transaction selection audit views will be added in the next Operations Console milestone."
            />
          }
        />
        <Route
          path="activity"
          element={
            <OpsComingSoonPage
              sectionTitle="Agent Activity"
              endpointPath="/api/v1/ops/conversations/{conversation_id}/events"
              description="Chronological workflow event timelines and sanitized AI understanding activity views will be added in a subsequent Operations Console milestone."
            />
          }
        />
        <Route
          path="processing"
          element={
            <OpsComingSoonPage
              sectionTitle="Processing & Failures"
              endpointPath="/api/v1/ops/processing"
              description="Orchestration lease inspection, retry counts, and sanitized failure-code diagnostics will be added in a subsequent Operations Console milestone."
            />
          }
        />
        <Route path="*" element={<Navigate to="/ops/overview" replace />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

export function App() {
  return (
    <OpsAuthProvider>
      <BrowserRouter>
        <AppRoutes />
      </BrowserRouter>
    </OpsAuthProvider>
  );
}

export default App;
