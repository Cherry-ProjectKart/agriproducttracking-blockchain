import { PAYMENT_STATUS_LABELS } from '../../utils/paymentStatuses.js';

/** Shared display pieces for payments. The wording matches the backend's SIMULATED_NOTICE exactly. */

export const SIMULATED_NOTICE = 'SIMULATED PAYMENT — NO REAL MONEY TRANSFERRED';

// Payment-record statuses (PAID, FAILED, PENDING) and batch payment statuses share one pill component.
const LABELS = {
  PAID: 'Paid',
  FAILED: 'Failed',
  PENDING: 'Pending',
  UNAVAILABLE: 'Payment unavailable',
  ...PAYMENT_STATUS_LABELS,
};

/** A status badge whose meaning is carried by its text, not by colour alone. */
export function PaymentStatusPill({ status }) {
  const label = LABELS[status] ?? status;
  return <span className={`payment-status payment-status--${String(status).toLowerCase()}`}>{label}</span>;
}
