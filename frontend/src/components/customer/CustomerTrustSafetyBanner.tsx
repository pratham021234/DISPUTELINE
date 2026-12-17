import { AlertTriangle, CheckCircle2, Info, ShieldAlert } from 'lucide-react';

export interface CustomerTrustSafetyBannerProps {
  compact?: boolean;
}

export function CustomerTrustSafetyBanner({
  compact = false,
}: CustomerTrustSafetyBannerProps) {
  if (compact) {
    return (
      <section
        aria-label="Trust and safety notice"
        role="note"
        className="flex items-start gap-2.5 rounded-lg border border-amber-200 bg-amber-50/90 px-4 py-3 text-xs text-amber-950"
      >
        <Info className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" aria-hidden="true" />
        <p className="leading-relaxed">
          <strong>Demo &amp; Safety Notice:</strong> DisputeLine uses synthetic demo data only
          and does not connect to any real bank. Never enter OTPs, UPI/ATM PINs, CVVs,
          passwords, or full card numbers. Any dispute case created is simulated.
        </p>
      </section>
    );
  }

  return (
    <section
      aria-label="Trust and safety information"
      role="note"
      className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6"
    >
      <div className="flex items-center gap-2 border-b border-slate-100 pb-3">
        <ShieldAlert className="h-4 w-4 text-amber-700" aria-hidden="true" />
        <h2 className="text-sm font-semibold text-slate-900">
          Trust, Privacy &amp; Simulation Boundaries
        </h2>
      </div>

      <div className="mt-4 grid grid-cols-1 gap-4 text-xs sm:grid-cols-3">
        <div className="rounded-lg border border-amber-200 bg-amber-50/60 p-3.5">
          <div className="flex items-center gap-1.5 font-semibold text-amber-950">
            <Info className="h-3.5 w-3.5 text-amber-700" aria-hidden="true" />
            Synthetic Demo Data Only
          </div>
          <p className="mt-1.5 leading-relaxed text-amber-900">
            DisputeLine is a demonstration platform. It never connects to external banks, card
            networks, or payment rails, and never executes real financial transfers.
          </p>
        </div>

        <div className="rounded-lg border border-rose-200 bg-rose-50/50 p-3.5">
          <div className="flex items-center gap-1.5 font-semibold text-rose-950">
            <AlertTriangle className="h-3.5 w-3.5 text-rose-700" aria-hidden="true" />
            Never Share Sensitive Secrets
          </div>
          <p className="mt-1.5 leading-relaxed text-rose-900">
            Never enter or speak OTPs, UPI PINs, ATM PINs, CVVs, account passwords, or
            complete payment card details in this workspace.
          </p>
        </div>

        <div className="rounded-lg border border-emerald-200 bg-emerald-50/50 p-3.5">
          <div className="flex items-center gap-1.5 font-semibold text-emerald-950">
            <CheckCircle2 className="h-3.5 w-3.5 text-emerald-700" aria-hidden="true" />
            Simulated Case Confirmation
          </div>
          <p className="mt-1.5 leading-relaxed text-emerald-900">
            You will always review the selected transaction and structured draft details before
            explicitly confirming a simulated dispute case.
          </p>
        </div>
      </div>
    </section>
  );
}
