import csv
import io
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from tests.conftest import CONTROLLER_HEADERS, make_test_app


@pytest.mark.asyncio
async def test_quickbooks_netsuite_exports_and_cash_variance_alerts(tmp_path: Path) -> None:
    app = make_test_app(tmp_path)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        seed_res = await client.post("/api/v1/seed/demo", headers=CONTROLLER_HEADERS)
        assert seed_res.status_code in (200, 201)

        iif_res = await client.get(
            "/api/v1/exports/quickbooks-journal.iif", headers=CONTROLLER_HEADERS
        )
        assert iif_res.status_code == 200
        assert "!TRNS\tTRNSID\tTRNSTYPE" in iif_res.text
        assert "ENDTRNS" in iif_res.text

        qb_csv_res = await client.get(
            "/api/v1/exports/quickbooks-journal.csv", headers=CONTROLLER_HEADERS
        )
        assert qb_csv_res.status_code == 200
        qb_rows = list(csv.DictReader(io.StringIO(qb_csv_res.text)))
        assert len(qb_rows) >= 2
        total_debits = round(sum(float(r["Debits"] or 0.0) for r in qb_rows), 2)
        total_credits = round(sum(float(r["Credits"] or 0.0) for r in qb_rows), 2)
        assert total_debits > 0.0
        assert total_debits == total_credits

        ns_res = await client.get(
            "/api/v1/exports/netsuite-journal.csv?subsidiary=US-West",
            headers=CONTROLLER_HEADERS,
        )
        assert ns_res.status_code == 200
        ns_rows = list(csv.DictReader(io.StringIO(ns_res.text)))
        assert len(ns_rows) >= 2
        assert all(r["Subsidiary"] == "US-West" for r in ns_rows)

        base_alerts = await client.get(
            "/api/v1/forecasting/cashflow/alerts?min_cash_threshold=100000",
            headers=CONTROLLER_HEADERS,
        )
        assert base_alerts.status_code == 200

        stress_alerts = await client.post(
            "/api/v1/forecasting/cashflow/alerts",
            headers=CONTROLLER_HEADERS,
            json={
                "scenario": {
                    "ar_collection_rate_pct": 55.0,
                    "ar_delay_days": 14,
                    "ap_deferral_days": 0,
                    "revenue_growth_pct": -20.0,
                    "expense_shock_pct": 40.0,
                    "min_cash_buffer": 480000.0,
                },
                "min_cash_threshold": 480000.0,
                "max_weekly_variance_pct": 5.0,
                "max_weekly_drop_amount": 10000.0,
            },
        )
        assert stress_alerts.status_code == 200
        alerts_body = stress_alerts.json()
        assert alerts_body["breached"] is True
        assert alerts_body["alert_count"] >= 1
        alert_types = {a["alert_type"] for a in alerts_body["alerts"]}
        assert "min_cash_breach" in alert_types or "weekly_variance_exceeded" in alert_types
