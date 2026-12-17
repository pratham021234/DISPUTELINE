import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { OpsAuthProvider, useOpsAuth } from './auth/OpsAuthContext';
import { OpsLayout, ProtectedOpsRoute } from './components/ops/OpsLayout';
import { CustomerDisputeWorkspacePage } from './pages/CustomerDisputeWorkspacePage';
import { CustomerPortalHomePage } from './pages/CustomerPortalHomePage';
import { OpsCaseDetailPage } from './pages/OpsCaseDetailPage';
import { OpsCasesPage } from './pages/OpsCasesPage';
import { OpsActivityPage } from './pages/OpsActivityPage';
import { OpsConversationDetailPage } from './pages/OpsConversationDetailPage';
import { OpsConversationsPage } from './pages/OpsConversationsPage';
import { OpsDashboardPage } from './pages/OpsDashboardPage';
import { OpsLoginPage } from './pages/OpsLoginPage';
import { OpsProcessingPage } from './pages/OpsProcessingPage';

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

function ProtectedConversationsRoute() {
  const { logout } = useOpsAuth();
  return <OpsConversationsPage onUnauthorized={(msg) => logout(msg)} />;
}

function ProtectedConversationDetailRoute() {
  const { logout } = useOpsAuth();
  return <OpsConversationDetailPage onUnauthorized={(msg) => logout(msg)} />;
}

function ProtectedProcessingRoute() {
  const { logout } = useOpsAuth();
  return <OpsProcessingPage onUnauthorized={(msg) => logout(msg)} />;
}

function ProtectedActivityRoute() {
  const { logout } = useOpsAuth();
  return <OpsActivityPage onUnauthorized={(msg) => logout(msg)} />;
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<CustomerPortalHomePage />} />
      <Route path="/dispute" element={<CustomerDisputeWorkspacePage />} />
      <Route
        path="/dispute/:sessionReference"
        element={<CustomerDisputeWorkspacePage />}
      />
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
        <Route path="conversations" element={<ProtectedConversationsRoute />} />
        <Route
          path="conversations/:conversationId"
          element={<ProtectedConversationDetailRoute />}
        />
        <Route path="activity" element={<ProtectedActivityRoute />} />
        <Route path="processing" element={<ProtectedProcessingRoute />} />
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
