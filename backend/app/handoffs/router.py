"""FastAPI router receiving signed `procurement.po.approved.v1` handoffs."""

from __future__ import annotations

import json
import os
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from app.core.workforce_core import (
    SIGNATURE_HEADER,
    TIMESTAMP_HEADER,
    USING_WORKFORCE_CORE,
    HandoffAuditLedger,
    HandoffSignatureError,
    verify_handoff_signature,
)

router = APIRouter(prefix="/handoffs", tags=["handoffs"])

PO_HITL_THRESHOLD_USD = 10_000.0
_DEFAULT_SECRET = "dev-workforce-signing-secret-do-not-use-in-prod"
_ledger = HandoffAuditLedger()
_seen_delivery_ids: dict[str, dict[str, Any]] = {}


def _signing_secret() -> str:
    return os.getenv("WORKFORCE_SIGNING_SECRET") or _DEFAULT_SECRET


@router.post("/procurement-po")
async def receive_procurement_po_handoff(request: Request) -> dict[str, Any]:
    raw_body = await request.body()
    ts_header = request.headers.get(TIMESTAMP_HEADER)
    sig_header = request.headers.get(SIGNATURE_HEADER)
    try:
        verify_handoff_signature(raw_body, _signing_secret(), ts_header, sig_header)
    except HandoffSignatureError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    event = json.loads(raw_body.decode("utf-8"))
    delivery_id = str(event.get("delivery_id") or "")
    if not delivery_id:
        raise HTTPException(status_code=422, detail="delivery_id is required")

    if delivery_id in _seen_delivery_ids:
        return {**_seen_delivery_ids[delivery_id], "idempotent_replay": True}

    payload = event.get("payload") or {}
    amount_usd = float(payload.get("amount_usd") or 0.0)
    requester_id = str(payload.get("requester_id") or "unknown")
    po_number = str(payload.get("po_number") or "PO-UNKNOWN")
    approval = event.get("approval")

    if amount_usd >= PO_HITL_THRESHOLD_USD:
        approver_id = str((approval or {}).get("approver_id") or "")
        approver_role = str((approval or {}).get("approver_role") or "").lower()
        sod_violation = bool(approval) and approver_id == requester_id
        role_mismatch = bool(approval) and approver_role != "cfo"
        if not approval or sod_violation or role_mismatch:
            reason = (
                f"Segregation of Duties violation for {po_number}"
                if sod_violation
                else f"PO {po_number} (${amount_usd:,.2f}) requires CFO sign-off."
            )
            audit = _ledger.append(
                "handoff.po_hitl_blocked",
                requester_id,
                {"delivery_id": delivery_id, "po_number": po_number, "amount_usd": amount_usd},
            )
            raise HTTPException(
                status_code=409,
                detail={
                    "error": "hitl_approval_required",
                    "delivery_id": delivery_id,
                    "po_number": po_number,
                    "required_role": "cfo",
                    "reason": reason,
                    "audit_hash": audit["entry_hash"],
                },
            )

    voucher_id = f"APV-{po_number.split('-')[-1]}"
    audit = _ledger.append(
        "handoff.po_accepted",
        requester_id,
        {"delivery_id": delivery_id, "po_number": po_number, "voucher_id": voucher_id},
    )
    response = {
        "status": "accepted",
        "delivery_id": delivery_id,
        "po_number": po_number,
        "ap_voucher_id": voucher_id,
        "idempotent_replay": False,
        "using_workforce_core": USING_WORKFORCE_CORE,
        "audit_hash": audit["entry_hash"],
    }
    _seen_delivery_ids[delivery_id] = response
    return response


@router.get("/audit/verify")
async def verify_handoff_audit() -> dict[str, Any]:
    return _ledger.verify()
