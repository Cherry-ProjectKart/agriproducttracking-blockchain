// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { fetchFarmerTracking } from '../../services/farmerTrackingService.js';
import FarmerShipmentTrackingPanel from './FarmerShipmentTrackingPanel.jsx';

vi.mock('../../services/farmerTrackingService.js', () => ({ fetchFarmerTracking: vi.fn() }));

function stage(key, label, state, timestamp = null, detail = null, ledger = null) {
  return { key, label, state, recorded: state === 'completed', timestamp, detail, ledger_block_index: ledger };
}

const PAID_BATCH = {
  batch_id: 'PB-STJA-Q8KT',
  product_name: 'Sample Basmati Rice',
  quantity: 250,
  unit: 'kg',
  total_value_paise: 1056250,
  current_stage: null,
  payment: { status: 'PAID', label: 'Paid' },
  stages: [
    stage('registered', 'Registered', 'completed', '2026-11-26T10:00:00.000Z', 'Registered', 1),
    stage('shipped', 'Shipped', 'completed', '2026-11-26T11:00:00.000Z', 'Shipped', 2),
    stage('in_transit', 'In Transit', 'completed', '2026-11-26T12:00:00.000Z', null, 3),
    stage('delivered', 'Delivered to Retailer', 'completed', '2026-11-26T13:00:00.000Z', null, 4),
    stage('receipt', 'Retailer Receipt Confirmed', 'completed', '2026-11-26T14:00:00.000Z', null, 5),
    stage('payment_due', 'Payment Due', 'completed', '2026-11-26T14:00:00.000Z', 'Due from the time of receipt', 5),
    stage('payment_completed', 'Payment Completed', 'completed', '2026-11-26T15:00:00.000Z', 'Simulated transaction SIM-ABC', 6),
  ],
  events: [],
};

const IN_TRANSIT_BATCH = {
  batch_id: 'PB-BBCX-04KS',
  product_name: 'Sample Tomatoes',
  quantity: 100,
  unit: 'kg',
  total_value_paise: 250000,
  current_stage: 'delivered',
  payment: { status: 'PAYMENT_NOT_DUE', label: 'Payment Not Due' },
  stages: [
    stage('registered', 'Registered', 'completed', '2026-11-27T10:00:00.000Z', 'Registered', 7),
    stage('shipped', 'Shipped', 'completed', '2026-11-27T11:00:00.000Z', 'Shipped', 8),
    stage('in_transit', 'In Transit', 'completed', '2026-11-27T12:00:00.000Z', null, 9),
    stage('delivered', 'Delivered to Retailer', 'current', null, 'Not recorded yet'),
    stage('receipt', 'Retailer Receipt Confirmed', 'upcoming', null, null),
    stage('payment_due', 'Payment Due', 'upcoming', null, 'Available after the retailer confirms receipt'),
    stage('payment_completed', 'Payment Completed', 'upcoming', null, 'Not completed yet'),
  ],
  events: [],
};

describe('FarmerShipmentTrackingPanel', () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('lists the farmer batches with their current stage and payment status', async () => {
    fetchFarmerTracking.mockResolvedValue({ batches: [PAID_BATCH, IN_TRANSIT_BATCH], summary: {} });
    render(<FarmerShipmentTrackingPanel />);

    const row = (await screen.findByText('Sample Tomatoes')).closest('tr');
    expect(within(row).getByText('Delivered to Retailer')).toBeTruthy();
    expect(within(row).getByText('Payment Not Due')).toBeTruthy();
    const paidRow = screen.getByText('Sample Basmati Rice').closest('tr');
    expect(within(paidRow).getByText('All stages complete')).toBeTruthy();
    expect(within(paidRow).getByText('Paid')).toBeTruthy();
  });

  it('shows the time only for recorded stages and marks future stages as not yet happened', async () => {
    fetchFarmerTracking.mockResolvedValue({ batches: [IN_TRANSIT_BATCH], summary: {} });
    render(<FarmerShipmentTrackingPanel />);

    fireEvent.click(await screen.findByRole('button', { name: 'View shipment timeline for batch PB-BBCX-04KS' }));
    const timeline = screen.getByRole('list', { name: 'Timeline for batch PB-BBCX-04KS' });
    const items = within(timeline).getAllByRole('listitem');
    expect(items).toHaveLength(7);

    const inTransit = items[2];
    expect(within(inTransit).getByText(/^Recorded\s+\d/)).toBeTruthy();
    expect(within(inTransit).getByText('Ledger block #9')).toBeTruthy();

    const delivered = items[3];
    expect(delivered.getAttribute('aria-current')).toBe('step');
    expect(within(delivered).getByText('Current stage')).toBeTruthy();
    expect(within(delivered).getByText('No time yet: this has not happened')).toBeTruthy();

    const completed = items[6];
    expect(within(completed).getByText('Not yet — expected stage')).toBeTruthy();
    expect(within(completed).queryByText(/^Recorded\s+\d/)).toBeNull();
  });

  it('shows payment as a later stage with its recorded time and simulated reference', async () => {
    fetchFarmerTracking.mockResolvedValue({ batches: [PAID_BATCH], summary: {} });
    render(<FarmerShipmentTrackingPanel />);

    fireEvent.click(await screen.findByRole('button', { name: 'View shipment timeline for batch PB-STJA-Q8KT' }));
    const timeline = screen.getByRole('list', { name: 'Timeline for batch PB-STJA-Q8KT' });
    const completed = within(timeline).getAllByRole('listitem')[6];
    expect(within(completed).getByText('Simulated transaction SIM-ABC')).toBeTruthy();
    expect(within(completed).getByText(/^Recorded\s+\d/)).toBeTruthy();
  });

  it('is read-only: its only controls open timelines or history', async () => {
    fetchFarmerTracking.mockResolvedValue({ batches: [IN_TRANSIT_BATCH], summary: {} });
    const onViewHistory = vi.fn();
    render(<FarmerShipmentTrackingPanel onViewHistory={onViewHistory} />);

    await screen.findByText('Sample Tomatoes');
    const names = screen.getAllByRole('button').map((button) => button.textContent);
    expect(names.every((name) => name === 'Timeline')).toBe(true);
    expect(screen.queryByRole('textbox')).toBeNull();
    expect(screen.queryByRole('combobox')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'View shipment timeline for batch PB-BBCX-04KS' }));
    fireEvent.click(screen.getByRole('button', { name: 'View full batch history' }));
    expect(onViewHistory).toHaveBeenCalledWith(expect.objectContaining({ batch_id: 'PB-BBCX-04KS' }));
  });

  it('shows an empty state when the farmer has no batches', async () => {
    fetchFarmerTracking.mockResolvedValue({ batches: [], summary: {} });
    render(<FarmerShipmentTrackingPanel />);
    expect(await screen.findByText('You have no registered batches to track yet.')).toBeTruthy();
  });

  it('shows a clear error when tracking cannot be loaded', async () => {
    fetchFarmerTracking.mockRejectedValue(new Error('boom'));
    render(<FarmerShipmentTrackingPanel />);
    expect(await screen.findByText('Could not load shipment tracking. Make sure the backend is running.')).toBeTruthy();
  });
});
