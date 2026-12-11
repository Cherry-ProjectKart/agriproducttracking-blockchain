import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '../../services/apiClient.js';
import { createSubmissionKey } from '../../services/batchService.js';
import { fetchDuePayments, fetchSentPayments, payBatch } from '../../services/paymentService.js';
import { formatInr } from '../../utils/money.js';
import { formatQuantity, formatTimestamp } from '../batches/batchFormatters.js';
import { PaymentStatusPill, SIMULATED_NOTICE } from './paymentDisplay.jsx';
import './payments.css';

const LIST_ERROR = 'Could not load payments. Make sure the backend is running.';
const NETWORK_ERROR = 'Could not reach the server. The payment was not confirmed, so nothing was recorded as paid. Try again.';
const UNAVAILABLE = 'Payment unavailable — price not set';

function describeError(error) {
  if (error instanceof ApiError && error.status === undefined) return NETWORK_ERROR;
  if (error instanceof ApiError && error.body?.error?.message) return error.body.error.message;
  return 'The payment could not be completed. Nothing was recorded as paid.';
}

/**
 * Retailer payments (BPT-113). A payment is never automatic: the retailer chooses a batch, reads the summary,
 * and confirms twice. The backend decides eligibility and the amount; this panel only displays what it returns.
 * A batch is shown as paid only after the backend confirms it.
 */
export default function RetailerPaymentsPanel() {
  const [due, setDue] = useState({ status: 'loading', batches: [] });
  const [sent, setSent] = useState({ status: 'loading', payments: [] });
  const [selectedId, setSelectedId] = useState(null);
  const [phase, setPhase] = useState('idle'); // idle | confirm | submitting | paid | failed
  const [message, setMessage] = useState(null);
  const [result, setResult] = useState(null);
  const submittingRef = useRef(false);
  const attemptKeyRef = useRef(null);

  const loadDue = useCallback(async (signal) => {
    setDue((current) => ({ ...current, status: 'loading' }));
    try {
      setDue({ status: 'ready', batches: await fetchDuePayments({ signal }) });
    } catch (error) {
      if (error?.name !== 'AbortError') setDue({ status: 'error', batches: [] });
    }
  }, []);

  const loadSent = useCallback(async (signal) => {
    setSent((current) => ({ ...current, status: 'loading' }));
    try {
      setSent({ status: 'ready', payments: await fetchSentPayments({ signal }) });
    } catch (error) {
      if (error?.name !== 'AbortError') setSent({ status: 'error', payments: [] });
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    loadDue(controller.signal);
    loadSent(controller.signal);
    return () => controller.abort();
  }, [loadDue, loadSent]);

  const selected = due.batches.find((batch) => batch.batch_id === selectedId) ?? null;

  function openConfirmation(batch) {
    setSelectedId(batch.batch_id);
    setMessage(null);
    setResult(null);
    // A new attempt gets a new key. A retry after a network error reuses the key (see submit).
    attemptKeyRef.current = createSubmissionKey();
    setPhase('confirm');
  }

  function cancel() {
    setPhase('idle');
    setSelectedId(null);
    setMessage(null);
  }

  async function submit() {
    if (submittingRef.current || !selected) return;
    submittingRef.current = true;
    setPhase('submitting');
    setMessage(null);
    try {
      const payment = await payBatch(selected.batch_id, attemptKeyRef.current);
      setResult(payment);
      setPhase('paid');
      setSelectedId(null);
      await Promise.all([loadDue(), loadSent()]);
    } catch (error) {
      if (error instanceof ApiError && error.status === 402 && error.body?.payment) {
        // Declined: recorded as FAILED. The next attempt needs a new key.
        attemptKeyRef.current = createSubmissionKey();
        setResult(error.body.payment);
        setPhase('failed');
        setMessage(error.body.error.message);
        await loadSent();
      } else {
        if (error instanceof ApiError && error.status === 409) {
          // Not payable any more (for example already paid elsewhere): refresh so the list is correct.
          await Promise.all([loadDue(), loadSent()]);
          setSelectedId(null);
          setPhase('idle');
        } else {
          setPhase('confirm');
        }
        setMessage(describeError(error));
      }
    } finally {
      submittingRef.current = false;
    }
  }

  const dueBatches = due.batches.filter((batch) => batch.payment_state !== 'PAID');

  return (
    <section className="payments" id="payments" aria-labelledby="retailer-payments-heading">
      <h2 id="retailer-payments-heading" className="dashboard__section-heading">Payments</h2>
      <p className="payments__notice" role="note">{SIMULATED_NOTICE}</p>

      {message && phase !== 'confirm' && phase !== 'failed' ? (
        <div className="alert alert--danger" role="alert">
          {message}
        </div>
      ) : null}

      {phase === 'paid' && result ? (
        <div className="alert alert--success payments__result" role="status" data-testid="payment-success">
          <strong>Payment recorded (simulated).</strong>
          <dl className="payments__facts">
            <div><dt>Status</dt><dd><PaymentStatusPill status="PAID" /></dd></div>
            <div><dt>Amount paid</dt><dd>{formatInr(result.total_paise)}</dd></div>
            <div><dt>Simulated transaction reference</dt><dd><code>{result.simulated_reference}</code></dd></div>
            <div><dt>Completed</dt><dd>{formatTimestamp(result.completed_at)}</dd></div>
          </dl>
        </div>
      ) : null}

      {phase === 'failed' && result ? (
        <div className="alert alert--danger payments__result" role="alert" data-testid="payment-failure">
          <strong>Payment failed (simulated).</strong> {message} This attempt was recorded as failed, not paid.
          <div className="form-actions">
            <button type="button" className="btn btn--primary" onClick={() => setPhase('confirm')}>
              Try again
            </button>
          </div>
        </div>
      ) : null}

      {phase === 'confirm' && selected ? (
        <div className="payments__confirm" role="region" aria-labelledby="payment-confirm-heading" data-testid="payment-confirmation">
          <h3 id="payment-confirm-heading">Confirm simulated payment</h3>
          <p className="payments__warning">{SIMULATED_NOTICE}. No bank, UPI or card is used.</p>
          <dl className="payments__facts">
            <div><dt>Farmer recipient</dt><dd>{selected.farmer_name}</dd></div>
            <div><dt>Product</dt><dd>{selected.product_name}</dd></div>
            <div><dt>Batch ID</dt><dd><code>{selected.batch_id}</code></dd></div>
            <div><dt>Quantity</dt><dd>{formatQuantity(selected.quantity, selected.unit)}</dd></div>
            <div><dt>Unit price</dt><dd>{formatInr(selected.unit_price_paise)} per {selected.unit}</dd></div>
            <div><dt>Total amount</dt><dd>{formatInr(selected.total_paise)}</dd></div>
          </dl>
          {message ? <p className="field-error" role="alert">{message}</p> : null}
          <div className="form-actions">
            <button type="button" className="btn btn--primary" onClick={submit}>
              Confirm simulated payment of {formatInr(selected.total_paise)}
            </button>
            <button type="button" className="btn btn--secondary" onClick={cancel}>
              Cancel
            </button>
          </div>
        </div>
      ) : null}

      {phase === 'submitting' ? (
        <p role="status" className="form-status">Recording the simulated payment…</p>
      ) : null}

      <h3 className="dashboard__section-heading">Payments due</h3>
      {due.status === 'loading' ? <p role="status">Loading payments…</p> : null}
      {due.status === 'error' ? <div className="alert alert--danger" role="alert">{LIST_ERROR}</div> : null}
      {due.status === 'ready' && dueBatches.length === 0 ? (
        <p>No payments are due. Batches appear here once you have received them.</p>
      ) : null}
      {due.status === 'ready' && dueBatches.length > 0 ? (
        <div className="table-wrapper">
          <table className="data-table">
            <caption className="visually-hidden">Received batches and their payment state</caption>
            <thead>
              <tr>
                <th scope="col">Product</th>
                <th scope="col">Batch ID</th>
                <th scope="col">Farmer recipient</th>
                <th scope="col">Quantity</th>
                <th scope="col">Unit price</th>
                <th scope="col">Total</th>
                <th scope="col">Received</th>
                <th scope="col">Status</th>
                <th scope="col"><span className="visually-hidden">Action</span></th>
              </tr>
            </thead>
            <tbody>
              {dueBatches.map((batch) => (
                <tr key={batch.batch_id}>
                  <td>{batch.product_name}</td>
                  <td><code>{batch.batch_id}</code></td>
                  <td>{batch.farmer_name}</td>
                  <td>{formatQuantity(batch.quantity, batch.unit)}</td>
                  <td>{batch.unit_price_paise == null ? UNAVAILABLE : `${formatInr(batch.unit_price_paise)} per ${batch.unit}`}</td>
                  <td>{batch.total_paise == null ? '—' : formatInr(batch.total_paise)}</td>
                  <td>{batch.received_at ? formatTimestamp(batch.received_at) : '—'}</td>
                  <td>
                    {batch.can_pay ? <PaymentStatusPill status="DUE" /> : <PaymentStatusPill status="UNAVAILABLE" />}
                    {batch.unavailable_reason ? <span className="payments__reason">{batch.unavailable_reason}</span> : null}
                  </td>
                  <td>
                    {batch.can_pay ? (
                      <button
                        type="button"
                        className="btn btn--primary"
                        onClick={() => openConfirmation(batch)}
                        disabled={phase === 'submitting'}
                        aria-label={`Pay Farmer for batch ${batch.batch_id}`}
                      >
                        Pay Farmer
                      </button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      <h3 className="dashboard__section-heading">Payment history</h3>
      {sent.status === 'loading' ? <p role="status">Loading history…</p> : null}
      {sent.status === 'error' ? <div className="alert alert--danger" role="alert">{LIST_ERROR}</div> : null}
      {sent.status === 'ready' && sent.payments.length === 0 ? <p>No payments have been made yet.</p> : null}
      {sent.status === 'ready' && sent.payments.length > 0 ? (
        <div className="table-wrapper">
          <table className="data-table">
            <caption className="visually-hidden">Payments you initiated</caption>
            <thead>
              <tr>
                <th scope="col">Product</th>
                <th scope="col">Batch ID</th>
                <th scope="col">Farmer recipient</th>
                <th scope="col">Amount</th>
                <th scope="col">Status</th>
                <th scope="col">Reference</th>
                <th scope="col">Time</th>
              </tr>
            </thead>
            <tbody>
              {sent.payments.map((payment) => (
                <tr key={payment.payment_id}>
                  <td>{payment.product_name}</td>
                  <td><code>{payment.batch_id}</code></td>
                  <td>{payment.farmer_name}</td>
                  <td>{formatInr(payment.total_paise)}</td>
                  <td><PaymentStatusPill status={payment.status} /></td>
                  <td>{payment.simulated_reference ? <code>{payment.simulated_reference}</code> : '—'}</td>
                  <td>{formatTimestamp(payment.completed_at ?? payment.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}
