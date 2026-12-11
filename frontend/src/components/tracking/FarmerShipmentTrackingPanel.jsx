import { useCallback, useEffect, useState } from 'react';
import { fetchFarmerTracking } from '../../services/farmerTrackingService.js';
import usePeriodicRefresh from '../../hooks/usePeriodicRefresh.js';
import { formatInr } from '../../utils/money.js';
import { PaymentStatusPill } from '../payments/paymentDisplay.jsx';
import { formatQuantity, formatTimestamp } from '../batches/batchFormatters.js';

const LOAD_ERROR = 'Could not load shipment tracking. Make sure the backend is running.';
const REFRESH_MS = 15000;

const STATE_TEXT = {
  completed: 'Recorded',
  current: 'Current stage',
  blocked: 'Blocked',
  upcoming: 'Not yet — expected stage',
};

function StageTime({ stage }) {
  if (stage.state === 'completed') {
    return <span className="tracking__time">Recorded {formatTimestamp(stage.timestamp)}</span>;
  }
  return <span className="tracking__time tracking__time--future">No time yet: this has not happened</span>;
}

/**
 * Farmer shipment tracking (BPT-113 fix). Read-only: the farmer sees the same shipment events the distributor
 * records and the same receipt and payment records the retailer produces. Nothing here can change a status.
 * Completed stages show the time they were recorded. Future stages are labelled as expected, with no time.
 */
export default function FarmerShipmentTrackingPanel({ onViewHistory = null }) {
  const [state, setState] = useState({ status: 'loading', batches: [] });
  const [selectedId, setSelectedId] = useState(null);

  const load = useCallback(async (signal) => {
    try {
      const body = await fetchFarmerTracking({ signal });
      setState({ status: 'ready', batches: body.batches });
    } catch (error) {
      if (error?.name === 'AbortError') return;
      setState((current) => ({ status: 'error', batches: current.batches }));
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    return () => controller.abort();
  }, [load]);

  usePeriodicRefresh(() => load(), REFRESH_MS);

  const selected = state.batches.find((batch) => batch.batch_id === selectedId) ?? null;

  return (
    <section className="workspace-card" id="shipment-tracking" aria-labelledby="shipment-tracking-heading">
      <h2 id="shipment-tracking-heading" className="dashboard__section-heading">
        Shipment Tracking
      </h2>
      <p className="payments__notice" role="note">
        Read-only. The Distributor records shipment movements and the Retailer records receipt. This page refreshes
        automatically every 15 seconds.
      </p>

      {state.status === 'loading' ? <p role="status">Loading shipment tracking…</p> : null}
      {state.status === 'error' ? (
        <div className="alert alert--danger" role="alert">
          {LOAD_ERROR}
        </div>
      ) : null}
      {state.status === 'ready' && state.batches.length === 0 ? (
        <p>You have no registered batches to track yet.</p>
      ) : null}

      {state.status === 'ready' && state.batches.length > 0 ? (
        <div className="table-wrapper">
          <table className="batch-table">
            <caption className="visually-hidden">Your batches and where each one is in its journey</caption>
            <thead>
              <tr>
                <th scope="col">Batch ID</th>
                <th scope="col">Product</th>
                <th scope="col">Current stage</th>
                <th scope="col">Payment</th>
                <th scope="col">
                  <span className="visually-hidden">Timeline</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {state.batches.map((batch) => {
                const current = batch.stages.find((stage) => stage.key === batch.current_stage);
                return (
                  <tr key={batch.batch_id}>
                    <td>
                      <code className="batch-id">{batch.batch_id}</code>
                    </td>
                    <td>{batch.product_name}</td>
                    <td>{current ? current.label : 'All stages complete'}</td>
                    <td>
                      <PaymentStatusPill status={batch.payment.status} />
                    </td>
                    <td>
                      <button
                        type="button"
                        className="btn btn--secondary btn--small"
                        aria-label={`View shipment timeline for batch ${batch.batch_id}`}
                        aria-pressed={batch.batch_id === selectedId}
                        onClick={() => setSelectedId(batch.batch_id === selectedId ? null : batch.batch_id)}
                      >
                        Timeline
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}

      {selected ? (
        <section className="batch-details" aria-labelledby="tracking-timeline-heading">
          <h3 id="tracking-timeline-heading" className="batch-details__title">
            {selected.product_name} · <code className="batch-id">{selected.batch_id}</code>
          </h3>
          <dl className="batch-details__list">
            <div>
              <dt>Quantity</dt>
              <dd>{formatQuantity(selected.quantity, selected.unit)}</dd>
            </div>
            <div>
              <dt>Batch value</dt>
              <dd>{selected.total_value_paise == null ? 'Price Not Set' : formatInr(selected.total_value_paise)}</dd>
            </div>
            <div>
              <dt>Payment</dt>
              <dd>
                <PaymentStatusPill status={selected.payment.status} />
              </dd>
            </div>
          </dl>

          <ol className="tracking__timeline" aria-label={`Timeline for batch ${selected.batch_id}`}>
            {selected.stages.map((stage) => (
              <li
                key={stage.key}
                className={`tracking__stage tracking__stage--${stage.state}`}
                aria-current={stage.key === selected.current_stage ? 'step' : undefined}
              >
                <strong className="tracking__label">{stage.label}</strong>{' '}
                <span className="tracking__state">{STATE_TEXT[stage.state]}</span>
                <div>
                  <StageTime stage={stage} />
                </div>
                {stage.detail ? <div className="tracking__detail">{stage.detail}</div> : null}
                {stage.ledger_block_index != null ? (
                  <div className="tracking__ledger">Ledger block #{stage.ledger_block_index}</div>
                ) : null}
              </li>
            ))}
          </ol>

          {onViewHistory ? (
            <button type="button" className="btn btn--secondary" onClick={() => onViewHistory(selected)}>
              View full batch history
            </button>
          ) : null}
        </section>
      ) : null}
    </section>
  );
}
