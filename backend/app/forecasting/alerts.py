from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from app.forecasting.schemas import ForecastResponseOut, ForecastScenarioRequest


class CashVarianceAlertRequest(BaseModel):
    scenario: ForecastScenarioRequest = Field(default_factory=ForecastScenarioRequest)
    min_cash_threshold: float = Field(default=100000.0, ge=0.0)
    max_weekly_variance_pct: float = Field(default=10.0, ge=0.0, le=100.0)
    max_weekly_drop_amount: float = Field(default=75000.0, ge=0.0)


class CashVarianceAlertOut(BaseModel):
    week_number: int
    week_start: date
    alert_type: Literal[
        "negative_ending_cash",
        "min_cash_breach",
        "weekly_variance_exceeded",
        "weekly_net_drop_exceeded",
    ]
    severity: Literal["warning", "high", "critical"]
    metric: str
    baseline_value: float
    actual_value: float
    threshold: float
    delta: float
    message: str


class CashVarianceAlertsOut(BaseModel):
    alert_count: int
    critical_count: int
    high_count: int
    warning_count: int
    breached: bool
    alerts: list[CashVarianceAlertOut]


def evaluate_cashflow_variance_alerts(
    baseline: ForecastResponseOut,
    scenario: ForecastResponseOut,
    *,
    min_cash_threshold: float = 100000.0,
    max_weekly_variance_pct: float = 10.0,
    max_weekly_drop_amount: float = 75000.0,
) -> CashVarianceAlertsOut:
    """Evaluate 13-week rolling cash balances & scenario variances against alert thresholds."""
    alerts: list[CashVarianceAlertOut] = []
    base_by_wk = {w.week_number: w for w in baseline.weeks}

    for wk in scenario.weeks:
        base_wk = base_by_wk.get(wk.week_number)
        if wk.closing_cash < 0:
            alerts.append(
                CashVarianceAlertOut(
                    week_number=wk.week_number,
                    week_start=wk.week_start,
                    alert_type="negative_ending_cash",
                    severity="critical",
                    metric="closing_cash",
                    baseline_value=base_wk.closing_cash if base_wk else wk.closing_cash,
                    actual_value=wk.closing_cash,
                    threshold=0.0,
                    delta=round(wk.closing_cash, 2),
                    message=(
                        f"Week {wk.week_number} closing cash projected negative "
                        f"(${wk.closing_cash:,.2f})."
                    ),
                )
            )
        elif wk.closing_cash < min_cash_threshold:
            alerts.append(
                CashVarianceAlertOut(
                    week_number=wk.week_number,
                    week_start=wk.week_start,
                    alert_type="min_cash_breach",
                    severity="high",
                    metric="closing_cash",
                    baseline_value=base_wk.closing_cash if base_wk else wk.closing_cash,
                    actual_value=wk.closing_cash,
                    threshold=round(min_cash_threshold, 2),
                    delta=round(wk.closing_cash - min_cash_threshold, 2),
                    message=(
                        f"Week {wk.week_number} closing cash (${wk.closing_cash:,.2f}) falls below "
                        f"minimum cash buffer (${min_cash_threshold:,.2f})."
                    ),
                )
            )

        if base_wk and abs(base_wk.closing_cash) > 1e-6:
            var_pct = round(
                ((wk.closing_cash - base_wk.closing_cash) / abs(base_wk.closing_cash)) * 100.0, 2
            )
            if var_pct <= -max_weekly_variance_pct:
                alerts.append(
                    CashVarianceAlertOut(
                        week_number=wk.week_number,
                        week_start=wk.week_start,
                        alert_type="weekly_variance_exceeded",
                        severity="high" if abs(var_pct) >= 20.0 else "warning",
                        metric="closing_cash_variance_pct",
                        baseline_value=base_wk.closing_cash,
                        actual_value=wk.closing_cash,
                        threshold=round(-max_weekly_variance_pct, 2),
                        delta=var_pct,
                        message=(
                            f"Week {wk.week_number} cash variance {var_pct:.1f}% exceeds "
                            f"-{max_weekly_variance_pct:.1f}% tolerance vs baseline."
                        ),
                    )
                )

        if wk.net_cash_flow <= -max_weekly_drop_amount:
            alerts.append(
                CashVarianceAlertOut(
                    week_number=wk.week_number,
                    week_start=wk.week_start,
                    alert_type="weekly_net_drop_exceeded",
                    severity="warning",
                    metric="net_cash_flow",
                    baseline_value=base_wk.net_cash_flow if base_wk else wk.net_cash_flow,
                    actual_value=wk.net_cash_flow,
                    threshold=round(-max_weekly_drop_amount, 2),
                    delta=round(wk.net_cash_flow, 2),
                    message=(
                        f"Week {wk.week_number} net cash outflow (${wk.net_cash_flow:,.2f}) "
                        f"exceeds ${max_weekly_drop_amount:,.2f} single-week drop threshold."
                    ),
                )
            )

    critical_count = sum(1 for a in alerts if a.severity == "critical")
    high_count = sum(1 for a in alerts if a.severity == "high")
    warning_count = sum(1 for a in alerts if a.severity == "warning")
    return CashVarianceAlertsOut(
        alert_count=len(alerts),
        critical_count=critical_count,
        high_count=high_count,
        warning_count=warning_count,
        breached=len(alerts) > 0,
        alerts=alerts,
    )
