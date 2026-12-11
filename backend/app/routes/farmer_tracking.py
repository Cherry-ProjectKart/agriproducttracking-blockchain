"""Farmer shipment and payment tracking (BPT-113 fix). Read-only and limited to the farmer's own batches.

GET /api/farmer/tracking   per-batch shipment and payment timeline, plus the farmer's summary totals (farmer only)

The farmer is taken from the signed session. The response reuses the existing shipment events and history
service, so it shows the same records the distributor and ledger show. The farmer cannot change a status.
"""

from flask import Blueprint, jsonify

from app.auth import current_account, require_role
from app.db import get_db
from app.errors import ApiError
from app.services.batch_service import farmer_exists
from app.services.farmer_service import farmer_summary, farmer_tracking

farmer_tracking_bp = Blueprint("farmer_tracking", __name__)


@farmer_tracking_bp.get("/farmer/tracking")
@require_role("farmer")
def get_farmer_tracking():
    active = current_account()
    farmer_id = active["user_id"] if active is not None else None
    if not isinstance(farmer_id, int) or not farmer_exists(get_db(), farmer_id):
        raise ApiError(401, "Your session is no longer valid. Sign in again to continue.")
    batches = farmer_tracking(get_db(), farmer_id)
    return jsonify({"batches": batches, "summary": farmer_summary(batches)}), 200
