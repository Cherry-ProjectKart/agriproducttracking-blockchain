# Payment demo guide (BPT-113): simulated farmer–retailer settlement

> **All payment transactions in this project are simulated for academic demonstration. No actual funds are transferred.**

This guide explains the simulated payment feature and how to demonstrate it. Every name and command below comes from the repository. The sample product is fictional, and no real financial information is used anywhere in the project.

## Business scenario

1. A **farmer** registers a product batch and records the agreed selling price per unit.
2. A **distributor** moves the batch through the shipment lifecycle until it is delivered to the retailer.
3. A **retailer** confirms receipt. The batch is then shown as **Payment Due**. Receipt does not pay anything automatically.
4. The **retailer** chooses to pay the farmer, confirms the amount twice, and the system records a simulated payment.
5. The **farmer** sees the incoming payment, its totals and its simulated reference.

## Farmer pricing

- The batch form has a required **Price per unit (₹)** field, for example `25` or `25.50`.
- Rules: the price must be positive, at most two decimal places (paise), and at most ₹10,00,000 per unit. Malformed, zero, negative and excessive values are rejected on the frontend and on the backend.
- The **batch value** (quantity × price per unit) is shown before registration. A total that is not a whole number of paise is refused, because it could not be settled exactly.
- Prices are stored as integer paise. No floating-point arithmetic is used for money. The frontend and backend use the same rules (`frontend/src/utils/money.js` and `backend/app/services/money.py`).
- The agreed price is written into the registration ledger event (`unit_price_paise`, `currency: "INR"`). It cannot be changed afterwards.
- **Existing batches** registered before this feature have no price. They show **Price not set** and cannot be paid. They are never given an invented price, and their historical blocks are not rewritten.

## Retailer receipt and payment workflow

| Stage | Batch status | Payment state shown to the retailer |
|---|---|---|
| Delivered to Retailer, not yet received | Delivered to Retailer | Not listed as payable (awaiting receipt) |
| Receipt confirmed | Received by Retailer | **Payment Due** (or **Payment unavailable — price not set**) |
| Successful payment | Received by Retailer | **Paid (simulated)**, moved to Payment history |

Eligibility is enforced on the backend. A batch is payable only when all of these hold:

- it has been received by a retailer,
- it has an agreed unit price, and
- no successful payment already exists for it.

## Payment calculation

```
Total payment (paise) = registered quantity × agreed unit price (paise)
```

Example: 100 kg at ₹25.00 per kg is ₹2,500.00, which is 250000 paise. The server computes this from the stored batch. The request names only the batch, so a client cannot submit a different amount, recipient or payer.

## Simulated payment architecture

- **Gateway interface:** `backend/app/services/payment_gateway.py` defines `PaymentGateway`. The bundled `SimulatedPaymentGateway` makes no network call, uses no credentials and moves no money. It creates a local reference such as `SIM-7E4B5144F6EAF785`.
- **Settlement:** `backend/app/services/payment_service.py` (`initiate_payment`). It runs in one `BEGIN IMMEDIATE` transaction:
  1. check eligibility,
  2. write a `PENDING` attempt,
  3. call the gateway,
  4. on success, mark the attempt `PAID`, add a `PAYMENT_COMPLETED` event and its ledger block, and commit;
  5. on a declined charge, mark the attempt `FAILED`, add a `PAYMENT_FAILED` event and block, and commit;
  6. on any unexpected error, roll everything back.
- **Recipient:** the farmer is the batch's registered owner (`product_batches.created_by`). It is never taken from the request.
- **Endpoints:** see the [Payment API table in the README](../README.md#simulated-farmerretailer-payment-and-settlement-bpt-113).
- **Frontend:** `RetailerPaymentsPanel` and `FarmerPaymentsPanel` in `frontend/src/components/payments/`. They display what the backend returns. Nothing is marked paid until the backend confirms it.

## Payment statuses

| Status | Meaning | Can it change? |
|---|---|---|
| `PENDING` | An attempt is being recorded. It exists only inside the write transaction. | Becomes `PAID` or `FAILED` in the same transaction |
| `PAID` | Successful simulated payment, with a reference and a completion time. | No. A paid payment cannot return to pending or failed |
| `FAILED` | Declined attempt, with a reason. Never shown as paid. | No. A retry is a new attempt with a new key |

Only one `PAID` payment can exist per batch. This is enforced by a partial unique index on `payments(batch_id) WHERE status = 'PAID'`.

## Ledger integration

| Event | Recorded when | Block contents |
|---|---|---|
| `PAYMENT_COMPLETED` | A payment succeeds | batch ID, payment ID, amount in paise, currency `INR`, simulated reference, payer role `retailer`, recipient role `farmer`, time |
| `PAYMENT_FAILED` | A payment is declined | the same fields, with the failure reason and no reference |

- Blocks contain **no user IDs, names, account details or session values**.
- The integrity verifier (`/api/ledger/verify`) checks each payment block against its payment row: the payment ID, amount, currency, status and reference must match. Verification is read-only.
- Historical blocks are unchanged. A test compares the ledger before and after a payment.

## How to demonstrate a successful payment

1. Run the backend and frontend as described in the [README](../README.md#running-the-application). Set the demo passwords in `backend/.env`, as described in the README's demo accounts section.
2. **Farmer:** sign in as `demo.farmer`. Register a batch with a quantity and a price per unit. Note the **batch value** shown in the form.
3. **Distributor:** sign in as `demo.distributor`. Record `Shipped`, `In Transit` and `Delivered to Retailer` for the batch.
4. **Retailer:** sign in as `demo.retailer`. Confirm receipt in *Awaiting receipts and confirmation*. The batch now appears under **Payments due**.
5. Click **Pay Farmer**. Check the summary: farmer recipient, product, batch ID, quantity, unit price and total. It shows the warning **SIMULATED PAYMENT — NO REAL MONEY TRANSFERRED**.
6. Click **Confirm simulated payment of …**. The success panel shows the status, the amount, the simulated reference and the completion time. The batch leaves *Payments due* and appears in *Payment history*.
7. **Farmer:** sign in as `demo.farmer`. Open **Incoming payments** to see the total, the count, and the payment with its reference. Use **Details** for the full record.
8. **Public tracking:** open `/track/<batch ID>` (or scan the QR code) with no sign-in. The page shows the product journey but no payment information.

## How to demonstrate a failed payment (tests)

A failed payment cannot be triggered from the normal user interface, by design. The failure path is covered by automated tests that inject a declining gateway:

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest tests/test_payments.py -k "failed" -v
```

These tests check that:

- a declined charge is recorded as `FAILED` and is never shown as paid,
- the batch can then be paid safely with a new key, and only one `PAID` payment results,
- repeating the same key returns the same failed attempt without a new one,
- a failure during settlement (payment row, event or block) leaves no paid payment, event or block behind.

## Why no real money is transferred

- The only gateway is `SimulatedPaymentGateway`. It makes no network request and holds no credentials.
- No bank account, UPI ID, card number, OTP or payment-provider API is used or stored.
- The project does not integrate Razorpay, Stripe, PayPal, UPI, bank APIs or any wallet.
- The UI never displays a bank, UPI or card screen. Every payment screen carries the simulated warning.

## Farmer view: batches, payment status and tracking

- **My Batches** lists each batch with its payment status, the batch value and the summary totals (total batch value, amount received, amount awaiting payment, paid batches, batches awaiting payment and batches without a price). Totals are calculated from the stored batch and payment records.
- **Shipment Tracking** shows each batch's timeline: Registered, Shipped, In Transit, Delivered to Retailer, Retailer Receipt Confirmed, Payment Due and Payment Completed. A completed stage shows the time it was recorded. A stage that has not happened is labelled "Not yet" and has no time. Payment is a later stage, with its simulated reference once paid.
- **Incoming Payments** shows the payment history and a details view.
- The farmer's views are read-only and only show batches the farmer registered. The list and timeline refresh every 15 seconds.

Statuses shown to the farmer and the retailer are the same: Price Not Set, Payment Not Due, Payment Due, Payment Failed and Paid. "Payment Processing" is not shown because settlement is one synchronous step with no intermediate state.

## Known limitations

- **Simulated only.** No provider is connected, so nothing can be paid for real.
- **Shared retailer payment.** Any signed-in retailer can pay a received batch. Receipt events record the retailer role but not which account confirmed, so a stricter rule would need a change to the existing receipt flow, which this story does not change.
- **No partial payments, refunds, splits, commissions or subscriptions.** These are out of scope.
- **Failed attempts** are retried by the user from the screen with a new attempt, not by any automatic retry.
- **Public tracking** does not show payments. Showing a minimal "payment completed" milestone publicly was considered optional and was not added.
- **Demo sign-in** has no rate limit, CSRF token or password reset (unchanged from earlier stories).
- **Existing batches** from before this feature stay unpriced and unpayable until a new batch is registered. Their price is never invented, and an agreed price cannot be changed after registration.

All payment transactions in this project are simulated for academic demonstration. No actual funds are transferred.
