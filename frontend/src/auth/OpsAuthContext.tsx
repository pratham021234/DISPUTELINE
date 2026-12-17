import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { opsApiClient, OpsApiError } from '../api/opsClient';
import type { OpsDashboardResponse } from '../api/opsTypes';

export interface OpsAuthContextValue {
  /** Strictly in-memory credential; resets on reload and never persisted to browser storage. */
  apiKey: string | null;
  isAuthenticated: boolean;
  authNotice: string | null;
  login: (rawKey: string) => Promise<OpsDashboardResponse>;
  logout: (notice?: string) => void;
  clearAuthNotice: () => void;
}

const OpsAuthContext = createContext<OpsAuthContextValue | null>(null);

export interface OpsAuthProviderProps {
  children: ReactNode;
  verifyCredential?: (apiKey: string) => Promise<OpsDashboardResponse>;
}

export function OpsAuthProvider({
  children,
  verifyCredential = (key) => opsApiClient.getDashboard(key),
}: OpsAuthProviderProps) {
  const [apiKey, setApiKey] = useState<string | null>(null);
  const [authNotice, setAuthNotice] = useState<string | null>(null);

  const login = useCallback(
    async (rawKey: string): Promise<OpsDashboardResponse> => {
      const trimmed = rawKey.trim();
      if (!trimmed) {
        throw new OpsApiError(
          'validation',
          null,
          'EMPTY_OPS_KEY',
          'Enter an Operations API key before signing in.',
        );
      }
      // Always validate credentials against the backend before granting operations access.
      const verifiedDashboard = await verifyCredential(trimmed);
      setApiKey(trimmed);
      setAuthNotice(null);
      return verifiedDashboard;
    },
    [verifyCredential],
  );

  const logout = useCallback((notice?: string) => {
    setApiKey(null);
    setAuthNotice(notice ?? null);
  }, []);

  const clearAuthNotice = useCallback(() => {
    setAuthNotice(null);
  }, []);

  const value = useMemo<OpsAuthContextValue>(
    () => ({
      apiKey,
      isAuthenticated: apiKey !== null && apiKey.length > 0,
      authNotice,
      login,
      logout,
      clearAuthNotice,
    }),
    [apiKey, authNotice, login, logout, clearAuthNotice],
  );

  return (
    <OpsAuthContext.Provider value={value}>{children}</OpsAuthContext.Provider>
  );
}

// eslint-disable-next-line react-refresh/only-export-components
export function useOpsAuth(): OpsAuthContextValue {
  const ctx = useContext(OpsAuthContext);
  if (!ctx) {
    throw new Error('useOpsAuth must be used inside OpsAuthProvider.');
  }
  return ctx;
}
