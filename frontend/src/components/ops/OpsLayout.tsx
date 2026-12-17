import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react';
import {
  Activity,
  AlertOctagon,
  Briefcase,
  LayoutDashboard,
  LogOut,
  Menu,
  MessageSquare,
  RefreshCw,
  ShieldCheck,
  X,
} from 'lucide-react';
import { NavLink, Outlet, useLocation } from 'react-router-dom';
import { useOpsAuth } from '../../auth/OpsAuthContext';
import { SimulationNoticeBanner } from './SimulationNoticeBanner';

interface OpsNavItem {
  to: string;
  label: string;
  title: string;
  icon: typeof LayoutDashboard;
  implemented: boolean;
}

const OPS_NAV_ITEMS: readonly OpsNavItem[] = [
  {
    to: '/ops/overview',
    label: 'Overview',
    title: 'Operations Overview',
    icon: LayoutDashboard,
    implemented: true,
  },
  {
    to: '/ops/cases',
    label: 'Dispute Cases',
    title: 'Dispute Cases',
    icon: Briefcase,
    implemented: true,
  },
  {
    to: '/ops/conversations',
    label: 'Conversations',
    title: 'Customer Conversations',
    icon: MessageSquare,
    implemented: false,
  },
  {
    to: '/ops/activity',
    label: 'Agent Activity',
    title: 'Agent Activity & Audit Trail',
    icon: Activity,
    implemented: false,
  },
  {
    to: '/ops/processing',
    label: 'Processing & Failures',
    title: 'Processing & Failures',
    icon: AlertOctagon,
    implemented: false,
  },
];

interface HeaderRefreshState {
  handler: (() => void) | null;
  isRefreshing: boolean;
}

interface OpsHeaderContextValue {
  registerRefresh: (handler: (() => void) | null, isRefreshing: boolean) => void;
}

const OpsHeaderContext = createContext<OpsHeaderContextValue | null>(null);

// eslint-disable-next-line react-refresh/only-export-components
export function useOpsHeaderRefresh() {
  return useContext(OpsHeaderContext);
}

export function OpsLayout() {
  const { logout } = useOpsAuth();
  const location = useLocation();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [refreshState, setRefreshState] = useState<HeaderRefreshState>({
    handler: null,
    isRefreshing: false,
  });

  const registerRefresh = useCallback(
    (handler: (() => void) | null, isRefreshing: boolean) => {
      setRefreshState({ handler, isRefreshing });
    },
    [],
  );

  const activeNav =
    OPS_NAV_ITEMS.find((item) => location.pathname.startsWith(item.to)) ??
    OPS_NAV_ITEMS[0];

  const closeMenu = () => setMobileMenuOpen(false);

  useEffect(() => {
    if (!mobileMenuOpen) {
      return;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setMobileMenuOpen(false);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [mobileMenuOpen]);

  const navContent = (
    <div className="flex h-full flex-col justify-between">
      <div>
        <div className="flex items-center gap-2.5 border-b border-slate-800 px-4 py-4">
          <div className="flex h-8 w-8 items-center justify-center rounded-md bg-slate-800 text-sky-400">
            <ShieldCheck className="h-5 w-5" aria-hidden="true" />
          </div>
          <div>
            <p className="text-sm font-semibold tracking-tight text-white">
              DisputeLine
            </p>
            <p className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
              Operations Console
            </p>
          </div>
        </div>

        <nav aria-label="Operations Console navigation" className="px-3 py-4">
          <ul className="space-y-1">
            {OPS_NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              return (
                <li key={item.to}>
                  <NavLink
                    to={item.to}
                    onClick={closeMenu}
                    className={({ isActive }) =>
                      `flex items-center justify-between rounded-md px-3 py-2 text-sm font-medium transition-colors focus:outline-none focus:ring-2 focus:ring-sky-500 ${
                        isActive
                          ? 'bg-slate-800 text-white'
                          : 'text-slate-300 hover:bg-slate-800/60 hover:text-white'
                      }`
                    }
                  >
                    <span className="flex items-center gap-2.5">
                      <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                      <span>{item.label}</span>
                    </span>
                    {!item.implemented ? (
                      <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wider text-slate-400">
                        Soon
                      </span>
                    ) : null}
                  </NavLink>
                </li>
              );
            })}
          </ul>
        </nav>
      </div>

      <div className="border-t border-slate-800 p-4 text-xs text-slate-400">
        <p className="font-medium text-slate-300">Read-Only Ops Boundary</p>
        <p className="mt-1 leading-relaxed">
          In-memory API key session. Reloading clears your session credential.
        </p>
      </div>
    </div>
  );

  return (
    <OpsHeaderContext.Provider value={{ registerRefresh }}>
      <div className="flex min-h-screen bg-slate-50 text-slate-900">
        {/* Desktop Sidebar */}
        <aside className="hidden w-64 shrink-0 bg-slate-950 text-slate-100 md:block">
          {navContent}
        </aside>

        {/* Mobile Drawer Sidebar */}
        {mobileMenuOpen ? (
          <div className="fixed inset-0 z-40 flex md:hidden" role="dialog" aria-modal="true" aria-label="Operations navigation drawer">
            <div
              className="fixed inset-0 bg-slate-950/60"
              onClick={closeMenu}
              aria-hidden="true"
            />
            <aside className="relative z-50 w-64 max-w-full bg-slate-950 text-slate-100 shadow-xl">
              <div className="flex justify-end px-3 pt-3">
                <button
                  type="button"
                  onClick={closeMenu}
                  aria-label="Close navigation menu"
                  className="rounded-md p-1.5 text-slate-300 hover:bg-slate-800 hover:text-white focus:outline-none focus:ring-2 focus:ring-sky-500"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>
              {navContent}
            </aside>
          </div>
        ) : null}

        {/* Main Column */}
        <div className="flex min-w-0 flex-1 flex-col">
          <header className="sticky top-0 z-20 border-b border-slate-200 bg-white">
            <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
              <div className="flex items-center gap-3">
                <button
                  type="button"
                  onClick={() => setMobileMenuOpen(true)}
                  aria-label="Open navigation menu"
                  aria-expanded={mobileMenuOpen}
                  className="inline-flex items-center justify-center rounded-md border border-slate-200 p-1.5 text-slate-700 hover:bg-slate-100 focus:outline-none focus:ring-2 focus:ring-slate-900 md:hidden"
                >
                  <Menu className="h-5 w-5" />
                </button>
                <div>
                  <div className="flex items-center gap-2 md:hidden">
                    <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                      DisputeLine Ops
                    </span>
                  </div>
                  <h1 className="text-base font-semibold text-slate-900 sm:text-lg">
                    {activeNav.title}
                  </h1>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2.5">
                <SimulationNoticeBanner compact />
                {refreshState.handler ? (
                  <button
                    type="button"
                    onClick={refreshState.handler}
                    disabled={refreshState.isRefreshing}
                    aria-label="Refresh metrics"
                    className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60 focus:outline-none focus:ring-2 focus:ring-slate-900 focus:ring-offset-1"
                  >
                    <RefreshCw
                      className={`h-3.5 w-3.5 ${
                        refreshState.isRefreshing ? 'animate-spin' : ''
                      }`}
                      aria-hidden="true"
                    />
                    <span>{refreshState.isRefreshing ? 'Refreshing' : 'Refresh'}</span>
                  </button>
                ) : null}
                <button
                  type="button"
                  onClick={() => logout()}
                  className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:border-rose-200 hover:bg-rose-50 hover:text-rose-800 focus:outline-none focus:ring-2 focus:ring-slate-900 focus:ring-offset-1"
                >
                  <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Log out</span>
                </button>
              </div>
            </div>
          </header>

          <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6">
            <Outlet />
          </main>
        </div>
      </div>
    </OpsHeaderContext.Provider>
  );
}

export function ProtectedOpsRoute({ children }: { children: ReactNode }) {
  const { isAuthenticated } = useOpsAuth();
  const location = useLocation();

  if (!isAuthenticated) {
    return (
      <NavigateToLogin from={`${location.pathname}${location.search}`} />
    );
  }
  return <>{children}</>;
}

import { Navigate } from 'react-router-dom';

function NavigateToLogin({ from }: { from: string }) {
  return <Navigate to="/ops/login" replace state={{ from }} />;
}
