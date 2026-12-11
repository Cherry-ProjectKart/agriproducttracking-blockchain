/** Batch payment statuses from the server (backend/app/services/payment_status.py). Keep these in step. */
export const PRICE_NOT_SET_STATUS = 'PRICE_NOT_SET';
export const PAYMENT_NOT_DUE_STATUS = 'PAYMENT_NOT_DUE';
export const PAYMENT_DUE_STATUS = 'PAYMENT_DUE';
export const PAYMENT_FAILED_STATUS = 'PAYMENT_FAILED';
export const PAID_STATUS = 'PAID';
export const AWAITING_STATUSES = [PAYMENT_DUE_STATUS, PAYMENT_FAILED_STATUS];

export const PAYMENT_STATUS_LABELS = Object.freeze({
  [PRICE_NOT_SET_STATUS]: 'Price Not Set',
  [PAYMENT_NOT_DUE_STATUS]: 'Payment Not Due',
  [PAYMENT_DUE_STATUS]: 'Payment Due',
  [PAYMENT_FAILED_STATUS]: 'Payment Failed',
  [PAID_STATUS]: 'Paid',
});
