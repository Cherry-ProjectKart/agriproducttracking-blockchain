/** Shared display pieces for payments. The wording matches the backend's SIMULATED_NOTICE exactly. */

export const SIMULATED_NOTICE = 'SIMULATED PAYMENT — NO REAL MONEY TRANSFERRED';

const STATUS_LABELS = {
  PAID: 'Paid (simulated)',
  FAILED: 'Failed',
  PENDING: 'Pending',
  DUE: 'Payment due',
  UNAVAILABLE: 'Payment unavailable',
};

/** A status badge whose meaning is carried by its text, not by colour alone. */
export function PaymentStatusPill({ status }) {
  const label = STATUS_LABELS[status] ?? status;
  return <span className={`payment-status payment-status--${String(status).toLowerCase()}`}>{label}</span>;
}
