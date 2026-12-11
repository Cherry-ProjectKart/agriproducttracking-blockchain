import { describe, expect, it } from 'vitest';
import { summarizeFarmerBatches } from './farmerSummary.js';

const base = { total_value_paise: 250000 };
const BATCHES = [
  { ...base, payment: { status: 'PAID', amount_received_paise: 250000, amount_due_paise: null } },
  { total_value_paise: 1056250, payment: { status: 'PAYMENT_DUE', amount_due_paise: 1056250 } },
  { total_value_paise: 100000, payment: { status: 'PAYMENT_FAILED', amount_due_paise: 100000 } },
  { total_value_paise: 5000, payment: { status: 'PAYMENT_NOT_DUE', amount_due_paise: null } },
  { total_value_paise: null, payment: { status: 'PRICE_NOT_SET', amount_due_paise: null } },
];

describe('summarizeFarmerBatches', () => {
  it('sums exact integer paise from the batch and payment records', () => {
    const totals = summarizeFarmerBatches(BATCHES);
    expect(totals.batchCount).toBe(5);
    expect(totals.totalBatchValuePaise).toBe(250000 + 1056250 + 100000 + 5000);
    expect(totals.amountReceivedPaise).toBe(250000);
    expect(totals.awaitingPaymentPaise).toBe(1056250 + 100000);
    expect(totals.paidBatchCount).toBe(1);
    expect(totals.awaitingPaymentCount).toBe(2);
    expect(totals.priceNotSetCount).toBe(1);
  });

  it('counts a failed attempt as still awaiting payment, never as received', () => {
    const totals = summarizeFarmerBatches([{ total_value_paise: 42, payment: { status: 'PAYMENT_FAILED', amount_due_paise: 42 } }]);
    expect(totals.amountReceivedPaise).toBe(0);
    expect(totals.awaitingPaymentPaise).toBe(42);
  });

  it('returns zeros for an empty list', () => {
    expect(summarizeFarmerBatches([])).toMatchObject({ batchCount: 0, totalBatchValuePaise: 0, amountReceivedPaise: 0 });
  });
});
