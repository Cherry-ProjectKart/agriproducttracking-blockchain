import { useCallback, useEffect, useState } from 'react';
import { fetchBatches } from '../../services/batchService.js';
import BatchDescriptionForm from './BatchDescriptionForm.jsx';
import BatchDetails from './BatchDetails.jsx';
import BatchList from './BatchList.jsx';
import BatchRegistrationForm from './BatchRegistrationForm.jsx';
import WorkspaceSummary from '../WorkspaceSummary.jsx';
import { formatTimestamp } from './batchFormatters.js';
import usePeriodicRefresh from '../../hooks/usePeriodicRefresh.js';
import { summarizeFarmerBatches } from '../../utils/farmerSummary.js';
import { formatInr } from '../../utils/money.js';

const LIST_ERROR = 'Could not load your batches. Make sure the backend is running.';

/**
 * Farmer-only batch area: the registration form, the confirmation with the new batch ID and
 * QR code, and the list of the farmer's batches. Rendered only for the farmer role.
 */
/** Summary tiles for the farmer, computed from the batch and payment records (BPT-113). */
function batchSummaryItems(batches) {
  const totals = summarizeFarmerBatches(batches);
  return [
    { label: 'Registered batches', value: totals.batchCount },
    { label: 'Total batch value', value: formatInr(totals.totalBatchValuePaise) },
    { label: 'Amount received', value: formatInr(totals.amountReceivedPaise) },
    { label: 'Awaiting payment', value: formatInr(totals.awaitingPaymentPaise) },
    { label: 'Paid batches', value: totals.paidBatchCount },
    { label: 'Batches awaiting payment', value: totals.awaitingPaymentCount },
    { label: 'Batches without a price', value: totals.priceNotSetCount },
    {
      label: 'Latest registration',
      value: batches.length > 0 ? formatTimestamp(batches[0].created_at) : 'None yet',
    },
  ];
}

export default function FarmerBatchPanel({ onViewHistory = null }) {
  const [registered, setRegistered] = useState(null);
  const [selectedId, setSelectedId] = useState(null);
  const [list, setList] = useState({ status: 'loading', batches: [] });

  const loadBatches = useCallback(async (signal) => {
    setList((current) => ({ ...current, status: 'loading' }));
    try {
      const batches = await fetchBatches({ signal });
      setList({ status: 'ready', batches });
    } catch (error) {
      if (error?.name === 'AbortError') return;
      setList({ status: 'error', batches: [] });
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    loadBatches(controller.signal);
    return () => controller.abort();
  }, [loadBatches]);

  // Quiet refresh: picks up shipment and payment records without blanking the list.
  usePeriodicRefresh(() => {
    fetchBatches()
      .then((batches) => setList({ status: 'ready', batches }))
      .catch(() => {});
  }, 15000);

  // Replaces one batch in the list after a save, so the table and details show the saved description.
  function replaceBatch(updated) {
    setList((current) => ({
      ...current,
      batches: current.batches.map((batch) => (batch.id === updated.id ? updated : batch)),
    }));
  }

  function handleRegistered(batch) {
    setRegistered(batch);
    loadBatches();
  }

  const selected = list.batches.find((batch) => batch.id === selectedId) ?? null;

  return (
    <div className="farmer-batches" id="my-batches">
      <section className="workspace-card" aria-labelledby="register-batch-heading">
        <h2 id="register-batch-heading" className="dashboard__section-heading">
          Register a product batch
        </h2>
        <BatchRegistrationForm onRegistered={handleRegistered} />
      </section>

      {registered ? (
        <section className="workspace-card" aria-labelledby="registered-confirmation-heading">
          <div className="alert alert--success" role="status">
            <strong id="registered-confirmation-heading">Batch registered.</strong> Batch ID{' '}
            <code className="batch-id">{registered.batch_id}</code>. It is saved and listed below.
          </div>
          <BatchDetails batch={registered} headingId="registered-batch-heading" />
        </section>
      ) : null}

      <section className="workspace-card" aria-labelledby="batch-list-heading">
        <h2 id="batch-list-heading" className="dashboard__section-heading">
          Your registered batches
        </h2>
        {list.status === 'loading' ? <p role="status">Loading batches…</p> : null}
        {list.status === 'error' ? (
          <div className="alert alert--danger" role="alert">
            {LIST_ERROR}
          </div>
        ) : null}
        {list.status === 'ready' ? (
          <WorkspaceSummary
            label="Batch summary"
            items={batchSummaryItems(list.batches)}
          />
        ) : null}
        {list.status === 'ready' ? (
          <BatchList
            batches={list.batches}
            selectedId={selectedId}
            onSelect={(batch) => setSelectedId(batch.id === selectedId ? null : batch.id)}
            onViewHistory={onViewHistory}
          />
        ) : null}

        {selected ? (
          <div className="batch-selected">
            <BatchDetails batch={selected} headingId="selected-batch-heading" />
            <BatchDescriptionForm batch={selected} onSaved={replaceBatch} />
            <button type="button" className="btn btn--secondary" onClick={() => setSelectedId(null)}>
              Close details
            </button>
          </div>
        ) : null}
      </section>
    </div>
  );
}
