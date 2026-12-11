import { PAID_STATUS, AWAITING_STATUSES } from './paymentStatuses.js';

/**
 * Totals for the farmer's batch list, summed from the batch records the server returns (BPT-113).
 * Every amount is integer paise, so the sums are exact. Batches without a price contribute nothing.
 */
export function summarizeFarmerBatches(batches) {
  const totals = {
    batchCount: batches.length,
    totalBatchValuePaise: 0,
    amountReceivedPaise: 0,
    awaitingPaymentPaise: 0,
    paidBatchCount: 0,
    awaitingPaymentCount: 0,
    priceNotSetCount: 0,
  };
  for (const batch of batches) {
    if (Number.isInteger(batch.total_value_paise)) totals.totalBatchValuePaise += batch.total_value_paise;
    const status = batch.payment?.status;
    if (status === PAID_STATUS) {
      totals.paidBatchCount += 1;
      totals.amountReceivedPaise += batch.payment.amount_received_paise ?? 0;
    } else if (AWAITING_STATUSES.includes(status)) {
      totals.awaitingPaymentCount += 1;
      totals.awaitingPaymentPaise += batch.payment.amount_due_paise ?? 0;
    } else if (status === 'PRICE_NOT_SET') {
      totals.priceNotSetCount += 1;
    }
  }
  return totals;
}
