import { useEffect, useState } from 'react';
import FarmerBatchPanel from '../components/batches/FarmerBatchPanel.jsx';
import DistributorShipmentPanel from '../components/shipments/DistributorShipmentPanel.jsx';
import RetailerReceiptPanel from '../components/receipts/RetailerReceiptPanel.jsx';
import FarmerPaymentsPanel from '../components/payments/FarmerPaymentsPanel.jsx';
import FarmerShipmentTrackingPanel from '../components/tracking/FarmerShipmentTrackingPanel.jsx';
import RetailerPaymentsPanel from '../components/payments/RetailerPaymentsPanel.jsx';
import LedgerAudit from '../components/ledger/LedgerAudit.jsx';
import BatchHistoryPanel from '../components/history/BatchHistoryPanel.jsx';
import { fetchRoleActions } from '../services/accessService.js';
import { navigationForRole } from '../utils/roleNavigation.js';

const LOAD_ERROR = 'Could not load the actions for this role. Make sure the backend is running.';
const DEFAULT_SECTION = '#workspace-top';

/** The section link the address points at. Navigation links are in-page anchors, so the hash is the state. */
function currentSectionHash() {
  return window.location.hash || DEFAULT_SECTION;
}

/**
 * Role-specific landing view. The action list comes from the backend, which checks the
 * active session role before returning anything. Batch registration is shown only to the
 * farmer role; Distributor and Retailer sessions never render the form.
 */
export default function RoleWorkspacePage({ role, roleLabel, roleDescription }) {
  const [state, setState] = useState({ status: 'loading', actions: [], error: null });

  const [activeSection, setActiveSection] = useState(currentSectionHash);
  const [historyRequest, setHistoryRequest] = useState(null);

  // Opens the batch history section for one batch, from the farmer's batch list.
  function viewHistory(batch) {
    setHistoryRequest({ batchId: batch.batch_id, nonce: Date.now() });
    setActiveSection('#batch-history');
    window.location.hash = 'batch-history';
  }

  useEffect(() => {
    const onHashChange = () => setActiveSection(currentSectionHash());
    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setState({ status: 'loading', actions: [], error: null });

    fetchRoleActions({ signal: controller.signal })
      .then((body) => {
        setState({ status: 'ready', actions: body.actions, error: null });
      })
      .catch((error) => {
        if (error?.name === 'AbortError') return;
        setState({ status: 'error', actions: [], error: LOAD_ERROR });
      });

    return () => controller.abort();
  }, [roleLabel]);

  return (
    <section className="workspace" id="workspace-top" aria-labelledby="workspace-heading">
      <h1 id="workspace-heading" className="dashboard__heading">
        {roleLabel} workspace
      </h1>
      {roleDescription ? <p className="dashboard__description">{roleDescription}</p> : null}
      <nav className="role-nav" aria-label={`${roleLabel} workspace sections`}>
        <ul className="role-nav__list">
          {navigationForRole(role).map((item) => (
            <li key={item.href}>
              <a
                className={`role-nav__link${activeSection === item.href ? ' role-nav__link--active' : ''}`}
                href={item.href}
                aria-current={activeSection === item.href ? 'location' : undefined}
                onClick={() => setActiveSection(item.href)}
              >
                {item.label}
              </a>
            </li>
          ))}
        </ul>
      </nav>

      <div id="role-panel">
        {role === 'farmer' ? <FarmerBatchPanel onViewHistory={viewHistory} /> : null}
        {role === 'distributor' ? <DistributorShipmentPanel /> : null}
        {role === 'retailer' ? <RetailerReceiptPanel /> : null}
        {role === 'farmer' ? <FarmerShipmentTrackingPanel onViewHistory={viewHistory} /> : null}
        {role === 'farmer' ? <FarmerPaymentsPanel /> : null}
        {role === 'retailer' ? <RetailerPaymentsPanel /> : null}
      </div>

      <h2 className="dashboard__section-heading">Available actions</h2>
      {state.status === 'loading' ? <p role="status">Loading actions…</p> : null}
      {state.status === 'error' ? (
        <div className="alert alert--danger" role="alert">
          {state.error}
        </div>
      ) : null}
      {state.status === 'ready' && state.actions.length === 0 ? (
        <p>No actions are assigned to this role.</p>
      ) : null}
      {state.status === 'ready' && state.actions.length > 0 ? (
        <ul className="action-list">
          {state.actions.map((action) => (
            <li key={action.key} className="action-list__item">
              <span className="action-list__label">{action.label}</span>
              <span className="action-list__status">
                {action.available ? 'Available' : 'Not available yet'}
              </span>
            </li>
          ))}
        </ul>
      ) : null}

      <div id="batch-history">
        <BatchHistoryPanel request={historyRequest} />
      </div>
      <div id="ledger">
        <LedgerAudit />
      </div>
    </section>
  );
}
