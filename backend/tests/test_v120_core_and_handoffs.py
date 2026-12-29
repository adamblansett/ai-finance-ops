"""Tests for v1.2.0 ai-workforce-core adoption and signed procurement PO handoffs."""

from __future__ import annotations

import json
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.core.workforce_core import build_handoff_headers
from tests.conftest import make_test_app


async def test_procurement_po_handoff_hitl_sod_and_audit(tmp_path: Path) -> None:
    app = make_test_app(tmp_path)
    secret = "dev-workforce-signing-secret-do-not-use-in-prod"

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        unauth = await client.post("/api/v1/handoffs/procurement-po", json={"bad": True})
        assert unauth.status_code == 401

        low = {
            "delivery_id": "fin-po-low-1001",
            "payload": {"po_number": "PO-1001", "amount_usd": 4500.0, "requester_id": "alice"},
        }
        raw_low = json.dumps(low, separators=(",", ":")).encode("utf-8")
        ok = await client.post(
            "/api/v1/handoffs/procurement-po",
            content=raw_low,
            headers=build_handoff_headers(raw_low, secret),
        )
        assert ok.status_code == 200
        assert ok.json()["ap_voucher_id"] == "APV-1001"
        assert ok.json()["idempotent_replay"] is False

        replay = await client.post(
            "/api/v1/handoffs/procurement-po",
            content=raw_low,
            headers=build_handoff_headers(raw_low, secret),
        )
        assert replay.status_code == 200
        assert replay.json()["idempotent_replay"] is True

        high = {
            "delivery_id": "fin-po-high-2002",
            "payload": {"po_number": "PO-2002", "amount_usd": 15000.0, "requester_id": "alice"},
        }
        raw_high = json.dumps(high, separators=(",", ":")).encode("utf-8")
        blocked = await client.post(
            "/api/v1/handoffs/procurement-po",
            content=raw_high,
            headers=build_handoff_headers(raw_high, secret),
        )
        assert blocked.status_code == 409
        assert blocked.json()["detail"]["required_role"] == "cfo"

        sod = {
            "delivery_id": "fin-po-sod-2003",
            "payload": {"po_number": "PO-2003", "amount_usd": 15000.0, "requester_id": "alice"},
            "approval": {"approver_id": "alice", "approver_role": "cfo"},
        }
        raw_sod = json.dumps(sod, separators=(",", ":")).encode("utf-8")
        sod_res = await client.post(
            "/api/v1/handoffs/procurement-po",
            content=raw_sod,
            headers=build_handoff_headers(raw_sod, secret),
        )
        assert sod_res.status_code == 409

        approved = {
            "delivery_id": "fin-po-ok-2004",
            "payload": {"po_number": "PO-2004", "amount_usd": 15000.0, "requester_id": "alice"},
            "approval": {"approver_id": "cfo-bob", "approver_role": "cfo"},
        }
        raw_app = json.dumps(approved, separators=(",", ":")).encode("utf-8")
        app_res = await client.post(
            "/api/v1/handoffs/procurement-po",
            content=raw_app,
            headers=build_handoff_headers(raw_app, secret),
        )
        assert app_res.status_code == 200
        assert app_res.json()["ap_voucher_id"] == "APV-2004"

        verify = await client.get("/api/v1/handoffs/audit/verify")
        assert verify.status_code == 200
        assert verify.json()["valid"] is True
        assert verify.json()["total_entries"] >= 4
