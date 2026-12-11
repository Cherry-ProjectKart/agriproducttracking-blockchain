// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { fetchPaymentDetail, fetchReceivedPayments } from '../../services/paymentService.js';
import FarmerPaymentsPanel from './FarmerPaymentsPanel.jsx';

vi.mock('../../services/paymentService.js', () => ({
  fetchReceivedPayments: vi.fn(),
  fetchPaymentDetail: vi.fn(),
  fetchDuePayments: vi.fn(),
  fetchSentPayments: vi.fn(),
  payBatch: vi.fn(),
}));

const PAYMENT = {
  payment_id: 7,
  batch_id: 'PB-7K2M-9QXD',
  product_name: 'Tomatoes',
  farmer_name: 'Asha Farmer',
  retailer_name: 'Ravi Retailer',
  quantity: 100,
  unit: 'kg',
  unit_price_paise: 2500,
  total_paise: 250000,
  currency: 'INR',
  status: 'PAID',
  simulated_reference: 'SIM-ABCDEF0123456789',
  failure_reason: null,
  created_at: '2026-11-28T10:00:00.000Z',
  completed_at: '2026-11-28T10:00:01.000Z',
  simulated: true,
  notice: 'SIMULATED PAYMENT — NO REAL MONEY TRANSFERRED',
};

const SUMMARY = {
  total_received_paise: 250000,
  paid_count: 1,
  pending_count: 0,
  failed_count: 0,
  currency: 'INR',
  simulated: true,
  notice: 'SIMULATED PAYMENT — NO REAL MONEY TRANSFERRED',
};

describe('FarmerPaymentsPanel', () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('shows a loading state while the payments are fetched', () => {
    fetchReceivedPayments.mockReturnValue(new Promise(() => {}));
    render(<FarmerPaymentsPanel />);
    expect(screen.getByText('Loading incoming payments…')).toBeTruthy();
  });

  it('shows the total, counts and the simulated notice', async () => {
    fetchReceivedPayments.mockResolvedValue({ summary: SUMMARY, payments: [PAYMENT] });
    render(<FarmerPaymentsPanel />);

    expect((await screen.findByTestId('total-received')).textContent).toBe('₹2,500.00');
    expect(screen.getByTestId('paid-count').textContent).toBe('1');
    expect(screen.getAllByText('SIMULATED PAYMENT — NO REAL MONEY TRANSFERRED').length).toBeGreaterThan(0);
  });

  it('lists each payment with payer, quantity, unit price, amount, time and reference', async () => {
    fetchReceivedPayments.mockResolvedValue({ summary: SUMMARY, payments: [PAYMENT] });
    render(<FarmerPaymentsPanel />);

    const row = (await screen.findByText('Tomatoes')).closest('tr');
    expect(within(row).getByText('Ravi Retailer')).toBeTruthy();
    expect(within(row).getByText('100 kg')).toBeTruthy();
    expect(within(row).getByText('₹25.00 per kg')).toBeTruthy();
    expect(within(row).getByText('₹2,500.00')).toBeTruthy();
    expect(within(row).getByText('SIM-ABCDEF0123456789')).toBeTruthy();
    expect(within(row).getByText('Paid')).toBeTruthy();
  });

  it('shows an empty state when no payments have been received', async () => {
    fetchReceivedPayments.mockResolvedValue({ summary: { ...SUMMARY, total_received_paise: 0, paid_count: 0 }, payments: [] });
    render(<FarmerPaymentsPanel />);
    expect(await screen.findByText('No payments have been made for your batches yet.')).toBeTruthy();
  });

  it('opens a payment details view from the backend detail endpoint', async () => {
    fetchReceivedPayments.mockResolvedValue({ summary: SUMMARY, payments: [PAYMENT] });
    fetchPaymentDetail.mockResolvedValue(PAYMENT);
    render(<FarmerPaymentsPanel />);

    fireEvent.click(await screen.findByRole('button', { name: 'View payment details for batch PB-7K2M-9QXD' }));
    const detail = await screen.findByTestId('payment-detail');
    expect(fetchPaymentDetail).toHaveBeenCalledWith(7);
    expect(within(detail).getByText('SIM-ABCDEF0123456789')).toBeTruthy();
    expect(within(detail).getByText('Ravi Retailer')).toBeTruthy();
  });

  it('offers no control that changes an amount or marks a payment as paid', async () => {
    fetchReceivedPayments.mockResolvedValue({ summary: SUMMARY, payments: [PAYMENT] });
    render(<FarmerPaymentsPanel />);
    await screen.findByText('Tomatoes');
    const buttons = screen.getAllByRole('button').map((button) => button.textContent);
    expect(buttons.every((label) => label === 'Details')).toBe(true);
    expect(screen.queryByRole('textbox')).toBeNull();
  });

  it('shows a load error without inventing totals', async () => {
    fetchReceivedPayments.mockRejectedValue(new Error('boom'));
    render(<FarmerPaymentsPanel />);
    expect(await screen.findByText('Could not load incoming payments. Make sure the backend is running.')).toBeTruthy();
    expect(screen.queryByTestId('total-received')).toBeNull();
  });
});

describe('FarmerPaymentsPanel batch totals', () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('shows total batch value, amount received and amount awaiting payment from the server summary', async () => {
    fetchReceivedPayments.mockResolvedValue({
      summary: SUMMARY,
      payments: [PAYMENT],
      batch_summary: {
        total_batch_value_paise: 1306250,
        amount_received_paise: 250000,
        awaiting_payment_paise: 1056250,
        paid_batch_count: 1,
        awaiting_payment_count: 1,
      },
    });
    render(<FarmerPaymentsPanel />);

    expect((await screen.findByTestId('batch-total-value')).textContent).toBe('₹13,062.50');
    expect(screen.getByTestId('batch-amount-received').textContent).toBe('₹2,500.00');
    expect(screen.getByTestId('batch-amount-awaiting').textContent).toBe('₹10,562.50');
    expect(screen.getByTestId('batch-paid-count').textContent).toBe('1');
    expect(screen.getByTestId('batch-awaiting-count').textContent).toBe('1');
  });
});
