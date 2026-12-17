import type { DecimalString } from '../api/opsTypes';

export function formatCurrencyAmount(
  amount: DecimalString | null | undefined,
  currency: string | null | undefined,
): string {
  if (amount === null || amount === undefined || amount === '') {
    return '—';
  }
  const numeric = typeof amount === 'number' ? amount : Number(amount);
  if (!Number.isFinite(numeric)) {
    return currency ? `${currency} ${String(amount)}` : String(amount);
  }
  const resolvedCurrency = (currency || 'INR').toUpperCase();
  const locale = resolvedCurrency === 'INR' ? 'en-IN' : 'en-US';
  try {
    return new Intl.NumberFormat(locale, {
      style: 'currency',
      currency: resolvedCurrency,
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(numeric);
  } catch {
    return `${resolvedCurrency} ${numeric.toFixed(2)}`;
  }
}

export function formatTimestamp(isoString: string | null | undefined): string {
  if (!isoString) {
    return '—';
  }
  const parsed = new Date(isoString);
  if (Number.isNaN(parsed.getTime())) {
    return isoString;
  }
  return new Intl.DateTimeFormat('en-US', {
    year: 'numeric',
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    timeZone: 'UTC',
    timeZoneName: 'short',
  }).format(parsed);
}

export function formatEnumLabel(rawValue: string | null | undefined): string {
  if (!rawValue) {
    return '—';
  }
  return rawValue
    .split('_')
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1).toLowerCase())
    .join(' ');
}

export function truncateReference(
  value: string | null | undefined,
  visibleChars = 14,
): string {
  if (!value) {
    return '—';
  }
  if (value.length <= visibleChars) {
    return value;
  }
  return `${value.slice(0, visibleChars)}…`;
}
