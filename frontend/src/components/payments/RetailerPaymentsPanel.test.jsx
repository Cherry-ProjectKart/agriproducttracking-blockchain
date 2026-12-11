// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ApiError } from '../../services/apiClient.js';
import { fetchDuePayments, fetchSentPayments, payBatch } from '../../services/paymentService.js';
import RetailerPaymentsPanel from './RetailerPaymentsPanel.jsx';

vi.mock('../../services/paymentService.js', () => ({
  fetchDuePayments: vi.fn(),
  fetchSentPayments: vi.fn(),
  payBatch: vi.fn(),
  fetchReceivedPayments: vi.fn(),
  fetchPaymentDetail: vi.fn(),
}));

const DUE = {
  batch_id: 'PB-7K2M-9QXD',
  product_name: 'Tomatoes',
  farmer_name: 'Asha Farmer',
  quantity: 100,
  unit: 'kg',
  unit_price_paise: 2500,
  total_paise: 250000,
  received_at: '2026-11-27T10:00:00.000Z',
  paid_payment_id: null,
  payment_state: 'DUE',
  can_pay: true,
  unavailable_reason: null,
};

const NO_PRICE = {
  batch_id: 'PB-AAAA-BBBB',
  product_name: 'Legacy Rice',
  farmer_name: 'Ravi Farmer',
  quantity: 40,
  unit: 'kg',
  unit_price_paise: null,
  total_paise: null,
  received_at: '2026-11-20T10:00:00.000Z',
  paid_payment_id: null,
  payment_state: 'PRICE_NOT_SET',
  can_pay: false,
  unavailable_reason: 'Payment unavailable — price not set',
};

const PAID = {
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

function declined() {
  return new ApiError('Request to /api/payments failed with status 402.', {
    status: 402,
    body: {
      error: { code: 402, name: 'Payment Required', message: 'The simulated payment was declined. Nothing was recorded as paid; you can try again.' },
      payment: { ...PAID, status: 'FAILED', simulated_reference: null, completed_at: null, failure_reason: 'Declined by the simulated gateway (test).' },
    },
  });
}

async function openConfirmation() {
  fireEvent.click(await screen.findByRole('button', { name: 'Pay Farmer for batch PB-7K2M-9QXD' }));
  return screen.getByTestId('payment-confirmation');
}

describe('RetailerPaymentsPanel', () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('shows a loading state, then the payments due and the empty history', async () => {
    fetchDuePayments.mockReturnValue(new Promise(() => {}));
    fetchSentPayments.mockResolvedValue([]);
    render(<RetailerPaymentsPanel />);
    expect(screen.getByText('Loading payments…')).toBeTruthy();
    cleanup();

    fetchDuePayments.mockResolvedValue([DUE]);
    render(<RetailerPaymentsPanel />);
    expect(await screen.findByText('Tomatoes')).toBeTruthy();
    expect(await screen.findByText('No payments have been made yet.')).toBeTruthy();
  });

  it('states the simulated nature of payments on the panel', async () => {
    fetchDuePayments.mockResolvedValue([]);
    fetchSentPayments.mockResolvedValue([]);
    render(<RetailerPaymentsPanel />);
    expect(await screen.findByText('SIMULATED PAYMENT — NO REAL MONEY TRANSFERRED', { selector: 'p' })).toBeTruthy();
  });

  it('shows an empty state when nothing is due', async () => {
    fetchDuePayments.mockResolvedValue([]);
    fetchSentPayments.mockResolvedValue([]);
    render(<RetailerPaymentsPanel />);
    expect(await screen.findByText(/No payments are due/)).toBeTruthy();
  });

  it('shows a batch without a price as unavailable and offers no payment action', async () => {
    fetchDuePayments.mockResolvedValue([NO_PRICE]);
    fetchSentPayments.mockResolvedValue([]);
    render(<RetailerPaymentsPanel />);
    const row = (await screen.findByText('Legacy Rice')).closest('tr');
    expect(within(row).getAllByText('Payment unavailable — price not set').length).toBeGreaterThan(0);
    expect(within(row).queryByRole('button')).toBeNull();
  });

  it('requires a second explicit confirmation with the server amount before paying', async () => {
    fetchDuePayments.mockResolvedValue([DUE]);
    fetchSentPayments.mockResolvedValue([]);
    payBatch.mockResolvedValue(PAID);
    render(<RetailerPaymentsPanel />);

    const confirmation = await openConfirmation();
    expect(within(confirmation).getByText('Asha Farmer')).toBeTruthy();
    expect(within(confirmation).getByText('Tomatoes')).toBeTruthy();
    expect(within(confirmation).getByText('PB-7K2M-9QXD')).toBeTruthy();
    expect(within(confirmation).getByText('₹25.00 per kg')).toBeTruthy();
    expect(within(confirmation).getAllByText('₹2,500.00').length).toBeGreaterThan(0);
    expect(payBatch).not.toHaveBeenCalled();

    fireEvent.click(within(confirmation).getByRole('button', { name: 'Confirm simulated payment of ₹2,500.00' }));
    await waitFor(() => expect(payBatch).toHaveBeenCalledTimes(1));
  });

  it('shows the backend-confirmed success with the simulated reference, time and amount', async () => {
    fetchDuePayments.mockResolvedValueOnce([DUE]).mockResolvedValue([]);
    fetchSentPayments.mockResolvedValueOnce([]).mockResolvedValue([PAID]);
    payBatch.mockResolvedValue(PAID);
    render(<RetailerPaymentsPanel />);

    const confirmation = await openConfirmation();
    fireEvent.click(within(confirmation).getByRole('button', { name: /Confirm simulated payment/ }));

    const success = await screen.findByTestId('payment-success');
    expect(within(success).getByText('SIM-ABCDEF0123456789')).toBeTruthy();
    expect(within(success).getByText('₹2,500.00')).toBeTruthy();
    expect(within(success).getByText('Paid (simulated)')).toBeTruthy();
    expect(await screen.findByText('No payments are due. Batches appear here once you have received them.')).toBeTruthy();
  });

  it('reports a declined payment as failed, never as paid, and offers a retry', async () => {
    fetchDuePayments.mockResolvedValue([DUE]);
    fetchSentPayments.mockResolvedValue([]);
    payBatch.mockRejectedValue(declined());
    render(<RetailerPaymentsPanel />);

    const confirmation = await openConfirmation();
    fireEvent.click(within(confirmation).getByRole('button', { name: /Confirm simulated payment/ }));

    const failure = await screen.findByTestId('payment-failure');
    expect(within(failure).getByText(/Payment failed \(simulated\)\./)).toBeTruthy();
    expect(screen.queryByTestId('payment-success')).toBeNull();
    expect(within(failure).getByRole('button', { name: 'Try again' })).toBeTruthy();
  });

  it('lets the retailer retry after a failure, reopening the confirmation', async () => {
    fetchDuePayments.mockResolvedValue([DUE]);
    fetchSentPayments.mockResolvedValue([]);
    payBatch.mockRejectedValueOnce(declined()).mockResolvedValueOnce(PAID);
    render(<RetailerPaymentsPanel />);

    const confirmation = await openConfirmation();
    fireEvent.click(within(confirmation).getByRole('button', { name: /Confirm simulated payment/ }));
    fireEvent.click(await screen.findByRole('button', { name: 'Try again' }));

    const retryConfirmation = screen.getByTestId('payment-confirmation');
    fireEvent.click(within(retryConfirmation).getByRole('button', { name: /Confirm simulated payment/ }));
    expect(await screen.findByTestId('payment-success')).toBeTruthy();
    expect(payBatch).toHaveBeenCalledTimes(2);
    // Each attempt uses its own key, so a retry cannot be mistaken for a duplicate of the declined attempt.
    expect(payBatch.mock.calls[0][1]).not.toBe(payBatch.mock.calls[1][1]);
  });

  it('prevents a duplicate submission while the payment is in progress', async () => {
    fetchDuePayments.mockResolvedValue([DUE]);
    fetchSentPayments.mockResolvedValue([]);
    payBatch.mockReturnValue(new Promise(() => {}));
    render(<RetailerPaymentsPanel />);

    const confirmation = await openConfirmation();
    const confirm = within(confirmation).getByRole('button', { name: /Confirm simulated payment/ });
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    expect(await screen.findByText('Recording the simulated payment…')).toBeTruthy();
    expect(payBatch).toHaveBeenCalledTimes(1);
  });

  it('shows a network-specific message and does not claim the payment succeeded', async () => {
    fetchDuePayments.mockResolvedValue([DUE]);
    fetchSentPayments.mockResolvedValue([]);
    payBatch.mockRejectedValue(new ApiError('Network error while contacting the API.'));
    render(<RetailerPaymentsPanel />);

    const confirmation = await openConfirmation();
    fireEvent.click(within(confirmation).getByRole('button', { name: /Confirm simulated payment/ }));
    expect(await screen.findByText(/nothing was recorded as paid/i)).toBeTruthy();
    expect(screen.queryByTestId('payment-success')).toBeNull();
  });

  it('shows the server message when the batch is no longer payable', async () => {
    fetchDuePayments.mockResolvedValue([DUE]);
    fetchSentPayments.mockResolvedValue([]);
    payBatch.mockRejectedValue(
      new ApiError('Request failed with status 409.', {
        status: 409,
        body: { error: { code: 409, name: 'Conflict', message: 'This batch has already been paid.' } },
      }),
    );
    render(<RetailerPaymentsPanel />);

    const confirmation = await openConfirmation();
    fireEvent.click(within(confirmation).getByRole('button', { name: /Confirm simulated payment/ }));
    expect(await screen.findByText('This batch has already been paid.')).toBeTruthy();
    expect(screen.queryByTestId('payment-success')).toBeNull();
  });

  it('shows a load error when the payments cannot be fetched', async () => {
    fetchDuePayments.mockRejectedValue(new ApiError('Request failed', { status: 500 }));
    fetchSentPayments.mockResolvedValue([]);
    render(<RetailerPaymentsPanel />);
    expect(await screen.findByText('Could not load payments. Make sure the backend is running.')).toBeTruthy();
  });

  it('names each pay action by its batch while showing the visible label', async () => {
    fetchDuePayments.mockResolvedValue([DUE]);
    fetchSentPayments.mockResolvedValue([]);
    render(<RetailerPaymentsPanel />);
    const action = await screen.findByRole('button', { name: 'Pay Farmer for batch PB-7K2M-9QXD' });
    expect(action.textContent).toBe('Pay Farmer');
  });
});
