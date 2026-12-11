import { useEffect, useState } from 'react';
import usePeriodicRefresh from '../../hooks/usePeriodicRefresh.js';
import { fetchPaymentDetail, fetchReceivedPayments } from '../../services/paymentService.js';
import { formatInr } from '../../utils/money.js';
import { formatQuantity, formatTimestamp } from '../batches/batchFormatters.js';
import { PaymentStatusPill, SIMULATED_NOTICE } from './paymentDisplay.jsx';
import './payments.css';

const LIST_ERROR = 'Could not load incoming payments. Make sure the backend is running.';
const DETAIL_ERROR = 'Could not load this payment. Try again.';

/**
 * Farmer incoming payments (BPT-113). Read-only: the farmer cannot change an amount or mark a payment as paid.
 * The list and totals include only payments for batches this farmer registered; the backend enforces that.
 */
export default function FarmerPaymentsPanel() {
  const [state, setState] = useState({ status: 'loading', data: null });
  const [detail, setDetail] = useState({ status: 'idle', payment: null });

  useEffect(() => {
    const controller = new AbortController();
    fetchReceivedPayments({ signal: controller.signal })
      .then((data) => setState({ status: 'ready', data }))
      .catch((error) => {
        if (error?.name !== 'AbortError') setState({ status: 'error', data: null });
      });
    return () => controller.abort();
  }, []);

  // Quiet refresh: new payments appear without blanking the panel (BPT-113 defect fix).
  usePeriodicRefresh(() => {
    fetchReceivedPayments()
      .then((data) => setState({ status: 'ready', data }))
      .catch(() => {});
  }, 15000);

  async function viewDetail(payment) {
    setDetail({ status: 'loading', payment: null });
    try {
      const loaded = await fetchPaymentDetail(payment.payment_id);
      setDetail({ status: 'ready', payment: loaded });
    } catch {
      setDetail({ status: 'error', payment: null });
    }
  }

  // The section stays mounted in every state, so the #payments navigation link always has a target.
  return (
    <section className="payments" id="payments" aria-labelledby="farmer-payments-heading">
      <h2 id="farmer-payments-heading" className="dashboard__section-heading">
        Incoming payments
      </h2>
      <p className="payments__notice" role="note">
        {SIMULATED_NOTICE}
      </p>

      {state.status === 'loading' ? <p role="status">Loading incoming payments…</p> : null}
      {state.status === 'error' ? <div className="alert alert--danger" role="alert">{LIST_ERROR}</div> : null}
      {state.status === 'ready' ? (
        <IncomingPayments data={state.data} onViewDetail={viewDetail} />
      ) : null}

      {detail.status === 'loading' ? <p role="status">Loading payment details…</p> : null}
      {detail.status === 'error' ? <div className="alert alert--danger" role="alert">{DETAIL_ERROR}</div> : null}
      {detail.status === 'ready' && detail.payment ? <PaymentDetail payment={detail.payment} /> : null}
    </section>
  );
}

function IncomingPayments({ data, onViewDetail }) {
  const { summary, payments, batch_summary: batchSummary } = data;
  return (
    <>
      {batchSummary ? (
        <dl className="payments__facts payments__summary" aria-label="Batch totals">
          <div>
            <dt>Total batch value</dt>
            <dd data-testid="batch-total-value">{formatInr(batchSummary.total_batch_value_paise)}</dd>
          </div>
          <div>
            <dt>Total amount successfully received</dt>
            <dd data-testid="batch-amount-received">{formatInr(batchSummary.amount_received_paise)}</dd>
          </div>
          <div>
            <dt>Total amount awaiting payment</dt>
            <dd data-testid="batch-amount-awaiting">{formatInr(batchSummary.awaiting_payment_paise)}</dd>
          </div>
          <div>
            <dt>Paid batches</dt>
            <dd data-testid="batch-paid-count">{batchSummary.paid_batch_count}</dd>
          </div>
          <div>
            <dt>Batches awaiting payment</dt>
            <dd data-testid="batch-awaiting-count">{batchSummary.awaiting_payment_count}</dd>
          </div>
        </dl>
      ) : null}
      <dl className="payments__facts" aria-label="Payment totals">
        <div>
          <dt>Total simulated amount received</dt>
          <dd data-testid="total-received">{formatInr(summary.total_received_paise)}</dd>
        </div>
        <div>
          <dt>Successful payments</dt>
          <dd data-testid="paid-count">{summary.paid_count}</dd>
        </div>
        <div>
          <dt>Pending payments</dt>
          <dd>{summary.pending_count}</dd>
        </div>
        <div>
          <dt>Failed attempts</dt>
          <dd>{summary.failed_count}</dd>
        </div>
      </dl>

      {payments.length === 0 ? (
        <p>No payments have been made for your batches yet.</p>
      ) : (
        <div className="table-wrapper">
          <table className="data-table">
            <caption className="visually-hidden">Payments for batches you registered</caption>
            <thead>
              <tr>
                <th scope="col">Product</th>
                <th scope="col">Batch ID</th>
                <th scope="col">Retailer payer</th>
                <th scope="col">Quantity</th>
                <th scope="col">Agreed unit price</th>
                <th scope="col">Amount received</th>
                <th scope="col">Payment time</th>
                <th scope="col">Simulated reference</th>
                <th scope="col">Status</th>
                <th scope="col">
                  <span className="visually-hidden">Details</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {payments.map((payment) => (
                <tr key={payment.payment_id}>
                  <td>{payment.product_name}</td>
                  <td>
                    <code>{payment.batch_id}</code>
                  </td>
                  <td>{payment.retailer_name}</td>
                  <td>{formatQuantity(payment.quantity, payment.unit)}</td>
                  <td>
                    {formatInr(payment.unit_price_paise)} per {payment.unit}
                  </td>
                  <td>{formatInr(payment.total_paise)}</td>
                  <td>{formatTimestamp(payment.completed_at ?? payment.created_at)}</td>
                  <td>{payment.simulated_reference ? <code>{payment.simulated_reference}</code> : '—'}</td>
                  <td>
                    <PaymentStatusPill status={payment.status} />
                  </td>
                  <td>
                    <button
                      type="button"
                      className="btn btn--secondary"
                      onClick={() => onViewDetail(payment)}
                      aria-label={`View payment details for batch ${payment.batch_id}`}
                    >
                      Details
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

function PaymentDetail({ payment }) {
  return (
    <section className="payments__confirm" aria-labelledby="payment-detail-heading" data-testid="payment-detail">
      <h3 id="payment-detail-heading">Payment details (simulated)</h3>
      <dl className="payments__facts">
        <div>
          <dt>Product</dt>
          <dd>{payment.product_name}</dd>
        </div>
        <div>
          <dt>Batch ID</dt>
          <dd>
            <code>{payment.batch_id}</code>
          </dd>
        </div>
        <div>
          <dt>Retailer payer</dt>
          <dd>{payment.retailer_name}</dd>
        </div>
        <div>
          <dt>Quantity</dt>
          <dd>{formatQuantity(payment.quantity, payment.unit)}</dd>
        </div>
        <div>
          <dt>Agreed unit price</dt>
          <dd>
            {formatInr(payment.unit_price_paise)} per {payment.unit}
          </dd>
        </div>
        <div>
          <dt>Amount received</dt>
          <dd>{formatInr(payment.total_paise)}</dd>
        </div>
        <div>
          <dt>Payment time</dt>
          <dd>{formatTimestamp(payment.completed_at ?? payment.created_at)}</dd>
        </div>
        <div>
          <dt>Simulated transaction reference</dt>
          <dd>{payment.simulated_reference ?? 'None (not paid)'}</dd>
        </div>
        <div>
          <dt>Status</dt>
          <dd>
            <PaymentStatusPill status={payment.status} />
          </dd>
        </div>
      </dl>
      <p className="payments__notice">{payment.notice}</p>
    </section>
  );
}
