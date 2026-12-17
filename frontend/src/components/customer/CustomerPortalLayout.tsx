import { useState, type ReactNode } from 'react';
import { Lock, Menu, ShieldCheck, X } from 'lucide-react';
import { Link, NavLink } from 'react-router-dom';

export interface CustomerPortalLayoutProps {
  children: ReactNode;
}

const CUSTOMER_NAV_ITEMS = [
  { to: '/', label: 'Overview', end: true },
  { to: '/dispute', label: 'Dispute Workspace', end: false },
] as const;

export function CustomerPortalLayout({ children }: CustomerPortalLayoutProps) {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  return (
    <div className="flex min-h-screen flex-col bg-slate-50 text-slate-900">
      {/* Customer Portal Header */}
      <header className="sticky top-0 z-20 border-b border-slate-200 bg-white">
        <div className="mx-auto flex w-full max-w-5xl items-center justify-between gap-4 px-4 py-3.5 sm:px-6">
          <div className="flex items-center gap-3">
            <Link
              to="/"
              className="flex items-center gap-2.5 rounded-md focus:outline-none focus:ring-2 focus:ring-slate-900 focus:ring-offset-2"
            >
              <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-slate-900 text-sky-400">
                <ShieldCheck className="h-5 w-5" aria-hidden="true" />
              </span>
              <span>
                <span className="block text-sm font-semibold tracking-tight text-slate-900">
                  DisputeLine
                </span>
                <span className="block text-[11px] text-slate-500">
                  Payment Dispute Intake
                </span>
              </span>
            </Link>
            <span className="hidden rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-[11px] font-medium text-amber-900 sm:inline-flex">
              Simulation Demo
            </span>
          </div>

          {/* Desktop Navigation */}
          <nav
            aria-label="Customer portal navigation"
            className="hidden items-center gap-1 md:flex"
          >
            {CUSTOMER_NAV_ITEMS.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  `rounded-md px-3 py-1.5 text-xs font-medium transition-colors focus:outline-none focus:ring-2 focus:ring-slate-900 focus:ring-offset-1 ${
                    isActive
                      ? 'bg-slate-900 text-white'
                      : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                  }`
                }
              >
                {item.label}
              </NavLink>
            ))}
            <span className="mx-1.5 h-4 w-px bg-slate-200" aria-hidden="true" />
            <Link
              to="/ops/login"
              className="rounded-md px-2.5 py-1.5 text-xs font-medium text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-900 focus:ring-offset-1"
            >
              Operations Console
            </Link>
          </nav>

          {/* Mobile Menu Toggle */}
          <button
            type="button"
            onClick={() => setMobileMenuOpen((prev) => !prev)}
            aria-expanded={mobileMenuOpen}
            aria-label={mobileMenuOpen ? 'Close navigation menu' : 'Open navigation menu'}
            className="inline-flex items-center justify-center rounded-md border border-slate-200 bg-white p-2 text-slate-700 hover:bg-slate-50 focus:outline-none focus:ring-2 focus:ring-slate-900 md:hidden"
          >
            {mobileMenuOpen ? (
              <X className="h-4 w-4" aria-hidden="true" />
            ) : (
              <Menu className="h-4 w-4" aria-hidden="true" />
            )}
          </button>
        </div>

        {/* Mobile Navigation Drawer */}
        {mobileMenuOpen ? (
          <nav
            aria-label="Mobile customer navigation"
            className="border-t border-slate-200 bg-white px-4 py-3 md:hidden"
          >
            <div className="flex flex-col gap-1">
              {CUSTOMER_NAV_ITEMS.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  onClick={() => setMobileMenuOpen(false)}
                  className={({ isActive }) =>
                    `rounded-md px-3 py-2 text-sm font-medium ${
                      isActive
                        ? 'bg-slate-900 text-white'
                        : 'text-slate-700 hover:bg-slate-100'
                    }`
                  }
                >
                  {item.label}
                </NavLink>
              ))}
              <Link
                to="/ops/login"
                onClick={() => setMobileMenuOpen(false)}
                className="mt-1 rounded-md border border-slate-200 px-3 py-2 text-sm font-medium text-slate-600 hover:bg-slate-50"
              >
                Operations Console
              </Link>
            </div>
          </nav>
        ) : null}

        {/* Privacy & Simulation Reassurance Bar */}
        <div className="border-t border-slate-100 bg-slate-50/90 px-4 py-1.5 sm:px-6">
          <div className="mx-auto flex w-full max-w-5xl flex-wrap items-center justify-between gap-2 text-[11px] text-slate-600">
            <span className="inline-flex items-center gap-1.5">
              <Lock className="h-3 w-3 shrink-0 text-slate-500" aria-hidden="true" />
              Synthetic demo data only · Never share OTPs, UPI/ATM PINs, CVVs, passwords, or
              full card numbers.
            </span>
            <span className="font-medium text-slate-500">
              No real bank connection
            </span>
          </div>
        </div>
      </header>

      {/* Main Content */}
      <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-7 sm:px-6 sm:py-9">
        {children}
      </main>

      {/* Restrained Footer */}
      <footer className="border-t border-slate-200 bg-white py-5">
        <div className="mx-auto flex w-full max-w-5xl flex-col gap-2 px-4 text-xs text-slate-500 sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <p>
            DisputeLine is a demonstration dispute intake platform using synthetic banking
            records. Cases created here are simulated.
          </p>
          <p className="font-medium text-slate-600">
            No real financial transactions executed
          </p>
        </div>
      </footer>
    </div>
  );
}
