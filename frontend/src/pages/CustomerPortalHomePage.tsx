import { useState } from 'react';
import {
  AlertCircle,
  ArrowRight,
  CheckSquare,
  FileText,
  HelpCircle,
  Loader2,
  MessageSquare,
  Search,
} from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { CustomerApiError, customerApiClient } from '../api/customerClient';
import type { CustomerConversationResponse } from '../api/customerTypes';
import { CustomerPortalLayout } from '../components/customer/CustomerPortalLayout';
import { CustomerTrustSafetyBanner } from '../components/customer/CustomerTrustSafetyBanner';

const PROCESS_STEPS = [
  {
    step: '01',
    title: 'Explain the payment issue',
    description:
      'Describe what happened in plain language via push-to-talk voice or text. DisputeLine asks short follow-up questions when details are unclear.',
    icon: MessageSquare,
  },
  {
    step: '02',
    title: 'Verify the exact transaction',
    description:
      'Review real matching records from the authorized synthetic account and explicitly choose the transaction you want to dispute.',
    icon: Search,
  },
  {
    step: '03',
    title: 'Review your structured draft',
    description:
      'Inspect the organized dispute explanation and transaction details side by side, and make corrections before moving forward.',
    icon: FileText,
  },
  {
    step: '04',
    title: 'Explicitly confirm simulated case',
    description:
      'No dispute case is ever created automatically. A simulated case record is saved only after your explicit final confirmation.',
    icon: CheckSquare,
  },
] as const;

export interface CustomerPortalHomePageProps {
  createConversation?: () => Promise<CustomerConversationResponse>;
}

export function CustomerPortalHomePage({
  createConversation = () => customerApiClient.createConversation(),
}: CustomerPortalHomePageProps) {
  const navigate = useNavigate();
  const [showProcessDetails, setShowProcessDetails] = useState(true);
  const [startingConversation, setStartingConversation] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);

  const handleStartConversation = async () => {
    if (startingConversation) {
      return;
    }
    setStartingConversation(true);
    setStartError(null);

    try {
      const created = await createConversation();
      navigate('/dispute', {
        state: {
          sessionReference: created.session_reference,
          initialConversation: created,
        },
      });
    } catch (err) {
      const message =
        err instanceof CustomerApiError
          ? err.message
          : 'Unable to start a dispute conversation right now. Please try again.';
      setStartError(message);
    } finally {
      setStartingConversation(false);
    }
  };

  return (
    <CustomerPortalLayout>
      <div className="space-y-6">
        {/* Welcome / Entry Card */}
        <section
          aria-label="Customer portal introduction"
          className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8"
        >
          <div className="max-w-3xl space-y-4">
            <span className="inline-flex items-center rounded-full border border-slate-200 bg-slate-100 px-3 py-1 text-xs font-medium text-slate-700">
              Voice-First &amp; Text-Accessible Dispute Intake
            </span>

            <h1 className="text-2xl font-semibold tracking-tight text-slate-900 sm:text-3xl">
              Report and review a payment dispute clearly
            </h1>

            <p className="text-sm leading-relaxed text-slate-600 sm:text-base">
              DisputeLine helps you organize details about a payment problem, answer targeted
              clarifying questions, match the right synthetic transaction, and review a
              structured summary before explicitly confirming a simulated dispute case.
            </p>

            <ul className="grid grid-cols-1 gap-2.5 pt-1 text-xs text-slate-700 sm:grid-cols-2">
              <li className="rounded-md border border-slate-100 bg-slate-50 px-3 py-2">
                Supports failed debits, duplicate charges, wrong amounts, missing refunds, and
                unrecognized charges.
              </li>
              <li className="rounded-md border border-slate-100 bg-slate-50 px-3 py-2">
                Designed for push-to-talk voice with full written text input available at all
                times.
              </li>
            </ul>

            {startError ? (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-900"
              >
                <AlertCircle
                  className="mt-0.5 h-4 w-4 shrink-0 text-rose-700"
                  aria-hidden="true"
                />
                <span>{startError}</span>
              </div>
            ) : null}

            <div className="flex flex-wrap items-center gap-3 pt-2">
              <button
                type="button"
                disabled={startingConversation}
                onClick={() => void handleStartConversation()}
                className="inline-flex items-center gap-2 rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-medium text-white shadow-sm transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60 focus:outline-none focus:ring-2 focus:ring-slate-900 focus:ring-offset-2"
              >
                {startingConversation ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                    <span>Starting Conversation...</span>
                  </>
                ) : (
                  <>
                    <span>Start Dispute Conversation</span>
                    <ArrowRight className="h-4 w-4" aria-hidden="true" />
                  </>
                )}
              </button>

              <button
                type="button"
                aria-expanded={showProcessDetails}
                aria-controls="how-it-works-section"
                onClick={() => setShowProcessDetails((prev) => !prev)}
                className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 transition hover:bg-slate-50 focus:outline-none focus:ring-2 focus:ring-slate-900 focus:ring-offset-2"
              >
                <HelpCircle className="h-4 w-4 text-slate-500" aria-hidden="true" />
                <span>
                  {showProcessDetails ? 'Hide How It Works' : 'See How It Works'}
                </span>
              </button>
            </div>
          </div>
        </section>

        {/* Prominent Trust & Safety Notice */}
        <CustomerTrustSafetyBanner />

        {/* How It Works Section */}
        {showProcessDetails ? (
          <section
            id="how-it-works-section"
            aria-label="How DisputeLine works"
            className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm sm:p-7"
          >
            <div className="border-b border-slate-100 pb-3.5">
              <h2 className="text-base font-semibold text-slate-900">
                How the dispute intake process works
              </h2>
              <p className="mt-1 text-xs text-slate-600">
                Every workflow step, transaction selection, and final confirmation remains under
                your explicit control.
              </p>
            </div>

            <div className="mt-5 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
              {PROCESS_STEPS.map((item) => {
                const Icon = item.icon;
                return (
                  <article
                    key={item.step}
                    className="flex flex-col rounded-lg border border-slate-200 bg-slate-50/60 p-4"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-mono text-xs font-semibold text-slate-500">
                        Step {item.step}
                      </span>
                      <span
                        className="inline-flex h-7 w-7 items-center justify-center rounded-md bg-white text-slate-700 shadow-sm"
                        aria-hidden="true"
                      >
                        <Icon className="h-4 w-4" />
                      </span>
                    </div>
                    <h3 className="mt-3 text-sm font-semibold text-slate-900">
                      {item.title}
                    </h3>
                    <p className="mt-1.5 text-xs leading-relaxed text-slate-600">
                      {item.description}
                    </p>
                  </article>
                );
              })}
            </div>
          </section>
        ) : null}
      </div>
    </CustomerPortalLayout>
  );
}
