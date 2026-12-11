import { useEffect, useRef } from 'react';

/**
 * Calls `refresh` every `intervalMs` while the component is mounted, so the farmer's views pick up shipment
 * and payment records as the Distributor and Retailer record them. The timer is cleared on unmount.
 */
export default function usePeriodicRefresh(refresh, intervalMs = 15000) {
  const latest = useRef(refresh);
  latest.current = refresh;

  useEffect(() => {
    const timer = setInterval(() => latest.current(), intervalMs);
    return () => clearInterval(timer);
  }, [intervalMs]);
}
