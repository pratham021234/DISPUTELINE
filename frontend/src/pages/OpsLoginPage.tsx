import { useState, type FormEvent } from 'react';
import { AlertTriangle, ArrowLeft, LockKeyhole, ShieldCheck } from 'lucide-react';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { OpsApiError } from '../api/opsClient';
import { useOpsAuth } from '../auth/OpsAuthContext';
import { SimulationNoticeBanner } from '../components/ops/SimulationNoticeBanner';

export function OpsLoginPage() {
  const { isAuthenticated, authNotice, login, clearAuthNotice } = useOpsAuth();
  const navigate = useNavigate();
  const location = useLocation();

  const [apiKeyInput, setApiKeyInput] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [errorKind, setErrorKind] = useState<'unauthorized' | 'not_configured' | 'other' | null>(
    null,
  );

  if (isAuthenticated) {
    const target =
      typeof (location.state as { from?: string } | null)?.from === 'string' &&
      (location.state as { from?: string }).from?.startsWith('/ops/')
        ? (location.state as { from: string }).from
        : '/ops/overview';
    return <Navigate to={target} replace />;
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (submitting) {
      return;
    }

    const candidateKey = apiKeyInput;
    // Immediately clear input value on submit so the credential is never retained/displayed in DOM.
    setApiKeyInput('');
    clearAuthNotice();
    setErrorMessage(null);
    setErrorKind(null);

    if (!candidateKey.trim()) {
      setErrorKind('other');
      setErrorMessage('Enter an Operations API key to authenticate.');
      return;
    }

    setSubmitting(true);
    try {
      await login(candidateKey);
      const target =
        typeof (location.state as { from?: string } | null)?.from === 'string' &&
        (location.state as { from?: string }).from?.startsWith('/ops/')
          ? (location.state as { from: string }).from
          : '/ops/overview';
      navigate(target, { replace: true });
    } catch (err) {
      if (err instanceof OpsApiError) {
        if (err.kind === 'unauthorized') {
          setErrorKind('unauthorized');
          setErrorMessage(
            'Access denied (401). The provided Operations API key was rejected by the backend.',
          );
        } else if (err.kind === 'not_configured') {
          setErrorKind('not_configured');
          setErrorMessage(
            'Operations access is not configured on the backend (OPS_API_KEY is unset).',
          );
        } else {
          setErrorKind('other');
          setErrorMessage(err.message);
        }
      } else {
        setErrorKind('other');
        setErrorMessage('Unable to verify Operations API key. Please try again.');
      }
    } finally {
      setSubmitting(false);
    }
  };

  const displayedError = errorMessage ?? authNotice;

  return (
    <div className="flex min-h-screen flex-col justify-between bg-slate-950 px-4 py-8 text-slate-100 sm:px-6">
      <div className="mx-auto flex w-full max-w-md items-center justify-between text-xs text-slate-400">
        <Link
          to="/"
          className="inline-flex items-center gap-1.5 rounded px-2 py-1 hover:bg-slate-900 hover:text-white focus:outline-none focus:ring-2 focus:ring-sky-500"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
          Customer Portal Home
        </Link>
        <SimulationNoticeBanner compact />
      </div>

      <main className="mx-auto my-8 w-full max-w-md rounded-xl border border-slate-800 bg-white p-6 text-slate-900 shadow-xl sm:p-8">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-slate-900 text-sky-400">
            <ShieldCheck className="h-5 w-5" aria-hidden="true" />
          </div>
          <div>
            <h1 className="text-lg font-semibold text-slate-900">
              DisputeLine Operations
            </h1>
            <p className="text-xs text-slate-500">
              Read-only internal observability console
            </p>
          </div>
        </div>

        <div className="mt-5">
          <SimulationNoticeBanner />
        </div>

        {displayedError ? (
          <div
            role="alert"
            className={`mt-4 flex items-start gap-2.5 rounded-lg border px-3.5 py-3 text-xs leading-relaxed ${
              errorKind === 'not_configured'
                ? 'border-amber-200 bg-amber-50 text-amber-950'
                : 'border-rose-200 bg-rose-50 text-rose-950'
            }`}
          >
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{displayedError}</span>
          </div>
        ) : null}

        <form onSubmit={handleSubmit} className="mt-5 space-y-4" noValidate>
          <div>
            <label
              htmlFor="ops-api-key"
              className="block text-xs font-semibold uppercase tracking-wide text-slate-700"
            >
              Operations API Key
            </label>
            <div className="relative mt-1.5">
              <input
                id="ops-api-key"
                name="opsApiKey"
                type="password"
                autoComplete="off"
                spellCheck={false}
                required
                disabled={submitting}
                value={apiKeyInput}
                onChange={(e) => setApiKeyInput(e.target.value)}
                placeholder="Enter backend OPS_API_KEY"
                className="block w-full rounded-md border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-900/20 disabled:bg-slate-100"
              />
            </div>
            <p className="mt-1.5 text-xs text-slate-500">
              Validated live against the backend via{' '}
              <code className="rounded bg-slate-100 px-1 py-0.5 font-mono text-[11px] text-slate-700">
                Authorization: Bearer
              </code>
              . Kept in in-memory state only and cleared on page reload or sign-out.
            </p>
          </div>

          <button
            type="submit"
            disabled={submitting}
            className="flex w-full items-center justify-center gap-2 rounded-md bg-slate-900 px-4 py-2.5 text-sm font-medium text-white hover:bg-slate-800 focus:outline-none focus:ring-2 focus:ring-slate-900 focus:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60"
          >
            <LockKeyhole className="h-4 w-4" aria-hidden="true" />
            <span>{submitting ? 'Verifying credential...' : 'Sign in to Operations'}</span>
          </button>
        </form>

        <p className="mt-5 border-t border-slate-100 pt-4 text-[11px] leading-relaxed text-slate-500">
          Development-stage access boundary: shared backend API-key check via HTTPS/localhost,
          not enterprise SSO or role-based IAM.
        </p>
      </main>

      <footer className="mx-auto w-full max-w-md text-center text-xs text-slate-500">
        DisputeLine Synthetic Banking Simulation
      </footer>
    </div>
  );
}
