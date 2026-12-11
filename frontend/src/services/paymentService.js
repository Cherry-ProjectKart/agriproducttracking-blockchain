import { getJson, sendJson } from './apiClient.js';

/** Resolves with the retailer's received batches and their payment state. */
export async function fetchDuePayments({ signal } = {}) {
  const body = await getJson('/api/payments/due', { signal });
  return body.batches;
}

/** Resolves with the payments this retailer initiated, newest first. */
export async function fetchSentPayments({ signal } = {}) {
  const body = await getJson('/api/payments/sent', { signal });
  return body.payments;
}

/** Resolves with the farmer's incoming payments: { summary, payments }. */
export async function fetchReceivedPayments({ signal } = {}) {
  return getJson('/api/payments/received', { signal });
}

/** Resolves with one payment the signed-in user is allowed to see. */
export async function fetchPaymentDetail(paymentId, { signal } = {}) {
  const body = await getJson(`/api/payments/${paymentId}`, { signal });
  return body.payment;
}

/**
 * Pay the farmer for one received batch. The server computes the amount and recipient; the request names only
 * the batch. The Idempotency-Key lets a repeated request return the same attempt instead of paying twice.
 *
 * Resolves with the payment when it is PAID. A declined attempt rejects with an ApiError whose body carries
 * { error, payment } and status 402, so the caller can show the failure and offer a retry with a new key.
 */
export async function payBatch(batchId, idempotencyKey, { signal } = {}) {
  const body = await sendJson('POST', '/api/payments', {
    body: { batch_id: batchId },
    headers: { 'Idempotency-Key': idempotencyKey },
    signal,
  });
  return body.payment;
}
