import { ShieldCheck, ArrowRight } from 'lucide-react';
import { Link } from 'react-router-dom';
import { SimulationNoticeBanner } from '../components/ops/SimulationNoticeBanner';

export function CustomerPortalPlaceholderPage() {
  return (
    <div className="flex min-h-screen flex-col justify-between bg-slate-50 px-4 py-10 text-slate-900 sm:px-6">
      <div className="mx-auto w-full max-w-2xl">
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-md bg-slate-900 text-sky-400">
              <ShieldCheck className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <h1 className="text-base font-semibold text-slate-900">DisputeLine</h1>
              <p className="text-xs text-slate-500">
                Simulated Banking Dispute Platform
              </p>
            </div>
          </div>
          <SimulationNoticeBanner compact />
        </header>

        <main className="mt-8 space-y-6 rounded-xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
          <SimulationNoticeBanner />
          <div className="space-y-2">
            <h2 className="text-xl font-semibold text-slate-900">
              Customer Portal UI Pending Future Milestone
            </h2>
            <p className="text-sm leading-relaxed text-slate-600">
              The DisputeLine backend intake workflow (conversations, transaction
              discovery, structured drafts, and explicit confirmation) is active. The
              customer-facing voice and text portal UI will be added in its dedicated
              frontend milestone.
            </p>
          </div>

          <div className="border-t border-slate-100 pt-5">
            <Link
              to="/ops/login"
              className="inline-flex items-center gap-2 rounded-md bg-slate-900 px-4 py-2.5 text-sm font-medium text-white hover:bg-slate-800 focus:outline-none focus:ring-2 focus:ring-slate-900 focus:ring-offset-2"
            >
              <span>Open Operations Console</span>
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </Link>
          </div>
        </main>
      </div>

      <footer className="mx-auto mt-10 w-full max-w-2xl text-center text-xs text-slate-500">
        DisputeLine operates strictly on synthetic banking data.
      </footer>
    </div>
  );
}
