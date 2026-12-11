/**
 * Exact INR arithmetic for the payment feature (BPT-113). It mirrors backend/app/services/money.py, which
 * remains the authority. Amounts are whole paise held in BigInt, never floating-point numbers.
 */

const PRICE_PATTERN = /^[0-9]+(\.[0-9]{1,2})?$/;
const QUANTITY_PATTERN = /^[0-9]+(\.[0-9]+)?$/;
export const UNIT_PRICE_MAX_PAISE = 100000000; // 10,00,000 rupees

/**
 * Parses a rupee price such as "25", "25.5" or "25.50" into whole paise.
 * Returns { paise } on success, or { error } with a message for the user.
 */
export function parseRupeesToPaise(text) {
  const value = String(text ?? '').trim();
  if (value.startsWith('-')) return { error: 'Price per unit must be greater than zero.' };
  if (!PRICE_PATTERN.test(value)) {
    if (/^[0-9]+\.[0-9]{3,}$/.test(value)) {
      return { error: 'Price per unit can have at most two decimal places (paise).' };
    }
    return { error: 'Price per unit must be an amount in rupees, for example 25 or 25.50.' };
  }
  const [whole, fraction = ''] = value.split('.');
  const paise = BigInt(whole) * 100n + BigInt((fraction + '00').slice(0, 2));
  if (paise <= 0n) return { error: 'Price per unit must be greater than zero.' };
  if (paise > BigInt(UNIT_PRICE_MAX_PAISE)) return { error: 'Price per unit must be 10,00,000 rupees or less.' };
  return { paise: Number(paise) };
}

/**
 * quantity x unit price in whole paise. quantity is the text the user typed (for example "12.5").
 * Returns null when the product is not a whole number of paise, so the caller can refuse it.
 */
export function batchTotalPaise(quantityText, unitPricePaise) {
  const value = String(quantityText ?? '').trim();
  if (!QUANTITY_PATTERN.test(value) || !Number.isInteger(unitPricePaise)) return null;
  const [whole, fraction = ''] = value.split('.');
  const scale = 10n ** BigInt(fraction.length);
  const scaled = BigInt(whole + fraction) * BigInt(unitPricePaise);
  if (scaled % scale !== 0n) return null;
  return Number(scaled / scale);
}

/** "₹2,500.00" for a whole number of paise. Integer arithmetic only; the paise are never rounded. */
export function formatInr(paise) {
  if (!Number.isInteger(paise)) return 'Price not set';
  const sign = paise < 0 ? '-' : '';
  const absolute = Math.abs(paise);
  const rupees = Math.trunc(absolute / 100);
  const remainder = String(absolute % 100).padStart(2, '0');
  return `${sign}₹${new Intl.NumberFormat('en-IN').format(rupees)}.${remainder}`;
}
