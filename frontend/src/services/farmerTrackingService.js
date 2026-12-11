import { getJson } from './apiClient.js';

/**
 * The farmer's shipment and payment tracking for their own batches (read-only).
 * Resolves with { batches, summary }. Each batch has ordered stages; a stage is "completed" only when its
 * event is recorded, and timestamps come only from those events.
 */
export function fetchFarmerTracking({ signal } = {}) {
  return getJson('/api/farmer/tracking', { signal });
}
