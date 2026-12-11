import { formatQuantity, formatTimestamp } from './batchFormatters.js';
import BatchQrCode from './BatchQrCode.jsx';
import { formatInr } from '../../utils/money.js';
import { PaymentStatusPill } from '../payments/paymentDisplay.jsx';

/** Summary of one registered batch: its ID, product details, and QR code. */
export default function BatchDetails({ batch, headingId = 'batch-details-heading' }) {
  return (
    <section className="batch-details" aria-labelledby={headingId}>
      <h3 id={headingId} className="batch-details__title">
        {batch.product_name}
      </h3>
      <dl className="batch-details__list">
        <div>
          <dt>Batch ID</dt>
          <dd>
            <code className="batch-id">{batch.batch_id}</code>
          </dd>
        </div>
        <div>
          <dt>Description</dt>
          <dd>{batch.description || 'Not provided'}</dd>
        </div>
        <div>
          <dt>Quantity</dt>
          <dd>{formatQuantity(batch.quantity, batch.unit)}</dd>
        </div>
        <div>
          <dt>Price per unit</dt>
          <dd>
            {batch.unit_price_paise == null ? 'Price not set' : `${formatInr(batch.unit_price_paise)} per ${batch.unit}`}
          </dd>
        </div>
        <div>
          <dt>Batch value</dt>
          <dd>{batch.total_value_paise == null ? 'Price not set' : formatInr(batch.total_value_paise)}</dd>
        </div>
        <div>
          <dt>Origin or farm location</dt>
          <dd>{batch.origin}</dd>
        </div>
        <div>
          <dt>Harvest or registration date</dt>
          <dd>{batch.harvest_date}</dd>
        </div>
        <div>
          <dt>Current status</dt>
          <dd>{batch.current_status}</dd>
        </div>
        <div>
          <dt>Registered on</dt>
          <dd>{formatTimestamp(batch.created_at)}</dd>
        </div>
      </dl>
      {batch.payment ? (
        <dl className="batch-details__list" aria-label="Payment status (read-only)">
          <div>
            <dt>Payment status</dt>
            <dd>
              <PaymentStatusPill status={batch.payment.status} />
            </dd>
          </div>
          {batch.payment.amount_due_paise != null ? (
            <div>
              <dt>Amount awaiting payment</dt>
              <dd>{formatInr(batch.payment.amount_due_paise)}</dd>
            </div>
          ) : null}
          {batch.payment.amount_received_paise != null ? (
            <div>
              <dt>Amount received</dt>
              <dd>{formatInr(batch.payment.amount_received_paise)}</dd>
            </div>
          ) : null}
          {batch.payment.simulated_reference ? (
            <div>
              <dt>Simulated transaction reference</dt>
              <dd>
                <code>{batch.payment.simulated_reference}</code>
              </dd>
            </div>
          ) : null}
          {batch.payment.completed_at ? (
            <div>
              <dt>Payment completed</dt>
              <dd>{formatTimestamp(batch.payment.completed_at)}</dd>
            </div>
          ) : null}
          {batch.payment.retailer_name ? (
            <div>
              <dt>Retailer payer</dt>
              <dd>{batch.payment.retailer_name}</dd>
            </div>
          ) : null}
        </dl>
      ) : null}
      <BatchQrCode batch={batch} />
    </section>
  );
}
