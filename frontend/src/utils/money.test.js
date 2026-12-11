import { describe, expect, it } from 'vitest';
import { batchTotalPaise, formatInr, parseRupeesToPaise } from './money.js';

describe('parseRupeesToPaise', () => {
  it.each([
    ['25', 2500],
    ['25.5', 2550],
    ['25.50', 2550],
    ['0.01', 1],
    ['1000000', 100000000],
  ])('converts %s rupees to %i paise exactly', (text, paise) => {
    expect(parseRupeesToPaise(text)).toEqual({ paise });
  });

  it.each([
    ['', 'Price per unit must be an amount in rupees, for example 25 or 25.50.'],
    ['0', 'Price per unit must be greater than zero.'],
    ['0.00', 'Price per unit must be greater than zero.'],
    ['-5', 'Price per unit must be greater than zero.'],
    ['abc', 'Price per unit must be an amount in rupees, for example 25 or 25.50.'],
    ['1e3', 'Price per unit must be an amount in rupees, for example 25 or 25.50.'],
    ['25.123', 'Price per unit can have at most two decimal places (paise).'],
    ['1000001', 'Price per unit must be 10,00,000 rupees or less.'],
  ])('rejects %j with a clear message', (text, message) => {
    expect(parseRupeesToPaise(text)).toEqual({ error: message });
  });
});

describe('batchTotalPaise', () => {
  it('multiplies the quantity and the price in exact integer paise', () => {
    expect(batchTotalPaise('100', 2500)).toBe(250000);
    expect(batchTotalPaise('12.5', 2550)).toBe(31875);
  });

  it('avoids floating-point drift for decimal quantities', () => {
    // 0.1 x 3 is not exact in binary floating point; the integer method returns the exact paise value.
    expect(batchTotalPaise('0.3', 10)).toBe(3);
    expect(0.1 * 3).not.toBe(0.3);
  });

  it('returns null when the total is not a whole number of paise', () => {
    expect(batchTotalPaise('0.3', 3333)).toBeNull();
    expect(batchTotalPaise('0.333', 1)).toBeNull();
  });

  it('returns null for a malformed quantity', () => {
    expect(batchTotalPaise('-1', 2500)).toBeNull();
    expect(batchTotalPaise('', 2500)).toBeNull();
  });
});

describe('formatInr', () => {
  it('formats whole paise as rupees with Indian digit grouping', () => {
    expect(formatInr(250000)).toBe('₹2,500.00');
    expect(formatInr(2550)).toBe('₹25.50');
    expect(formatInr(1)).toBe('₹0.01');
    expect(formatInr(100000000)).toBe('₹10,00,000.00');
  });

  it('reports a missing price instead of inventing one', () => {
    expect(formatInr(null)).toBe('Price not set');
    expect(formatInr(undefined)).toBe('Price not set');
  });
});
