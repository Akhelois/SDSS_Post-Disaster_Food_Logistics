from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

GOLDEN_TIME_LIMIT_HOURS = 72.0


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None


def _hours_between(start: str | None, end: str | None) -> float | None:
    t0 = _parse_iso(start)
    t1 = _parse_iso(end)
    if t0 is None or t1 is None:
        return None
    return (t1 - t0).total_seconds() / 3600.0


@dataclass
class GoldenTimeRecord:
    event_id: str
    admin_code: str
    event_occurred_at: str | None = None
    event_detected_at: str | None = None
    data_ingested_at: str | None = None
    processing_started_at: str | None = None
    segmentation_completed_at: str | None = None
    spatial_analysis_completed_at: str | None = None
    prediction_completed_at: str | None = None
    recommendation_generated_at: str | None = None
    operator_approved_at: str | None = None
    dispatch_started_at: str | None = None
    delivery_completed_at: str | None = None

    def evaluate(self, *, now_iso: str | None = None) -> dict[str, Any]:
        elapsed = _hours_between(self.event_occurred_at, self.delivery_completed_at)
        if elapsed is not None:
            remaining = GOLDEN_TIME_LIMIT_HOURS - elapsed
            utilization = (elapsed / GOLDEN_TIME_LIMIT_HOURS) * 100.0
            if elapsed > GOLDEN_TIME_LIMIT_HOURS:
                status = "EXCEEDED_72H"
            elif utilization >= 80.0:
                status = "APPROACHING_LIMIT"
            else:
                status = "WITHIN_72H"
        else:
            in_prog_elapsed = _hours_between(self.event_occurred_at, now_iso) if now_iso else None
            remaining = (GOLDEN_TIME_LIMIT_HOURS - in_prog_elapsed) if in_prog_elapsed is not None else None
            utilization = ((in_prog_elapsed / GOLDEN_TIME_LIMIT_HOURS) * 100.0) if in_prog_elapsed is not None else None
            if in_prog_elapsed is not None:
                status = "OVERDUE" if in_prog_elapsed > GOLDEN_TIME_LIMIT_HOURS else "IN_PROGRESS"
            else:
                status = "TIME_DATA_INSUFFICIENT"

        return {
            **asdict(self),
            "detection_latency_h": _hours_between(self.event_occurred_at, self.event_detected_at),
            "data_ingestion_latency_h": _hours_between(self.event_detected_at, self.data_ingested_at),
            "segmentation_latency_h": _hours_between(self.processing_started_at, self.segmentation_completed_at),
            "spatial_analysis_latency_h": _hours_between(self.segmentation_completed_at, self.spatial_analysis_completed_at),
            "prediction_latency_h": _hours_between(self.spatial_analysis_completed_at, self.prediction_completed_at),
            "recommendation_latency_h": _hours_between(self.prediction_completed_at, self.recommendation_generated_at),
            "approval_latency_h": _hours_between(self.recommendation_generated_at, self.operator_approved_at),
            "dispatch_latency_h": _hours_between(self.operator_approved_at, self.dispatch_started_at),
            "delivery_latency_h": _hours_between(self.dispatch_started_at, self.delivery_completed_at),
            "golden_time_elapsed_h": round(elapsed, 4) if elapsed is not None else None,
            "golden_time_remaining_h": round(remaining, 4) if remaining is not None else None,
            "golden_time_utilization_pct": round(utilization, 2) if utilization is not None else None,
            "golden_time_status": status,
        }


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_vals[int(k)]
    return sorted_vals[f] * (c - k) + sorted_vals[c] * (k - f)


@dataclass
class TechnicalLatencyTracker:
    samples: dict[str, list[float]] = field(default_factory=dict)
    errors: dict[str, int] = field(default_factory=dict)
    metadata: list[dict[str, Any]] = field(default_factory=list)

    def record(
        self,
        stage: str,
        duration_sec: float,
        *,
        cache_state: str = "warm",
        admin_code: str = "",
        event_id: str = "",
        model_version: str = "",
        error: bool = False,
    ) -> None:
        key = f"{stage}:{cache_state}"
        self.samples.setdefault(key, []).append(float(duration_sec))
        if error:
            self.errors[key] = self.errors.get(key, 0) + 1
        self.metadata.append({
            "stage": stage,
            "cache_state": cache_state,
            "duration_sec": round(float(duration_sec), 6),
            "admin_code": admin_code,
            "event_id": event_id,
            "model_version": model_version,
            "error": error,
        })

    def summary(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for key, vals in sorted(self.samples.items()):
            s = sorted(vals)
            n = len(s)
            out[key] = {
                "count": n,
                "mean_sec": round(sum(s) / n, 6),
                "p50_sec": round(_percentile(s, 50), 6),
                "p90_sec": round(_percentile(s, 90), 6),
                "p95_sec": round(_percentile(s, 95), 6),
                "p99_sec": round(_percentile(s, 99), 6) if n >= 20 else None,
                "min_sec": round(s[0], 6),
                "max_sec": round(s[-1], 6),
                "errors": self.errors.get(key, 0),
            }
        return out
