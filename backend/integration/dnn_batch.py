"""Write village-level predictions from the active dynamic DNN registry.

Each output is keyed by the complete SADD target identity. The registry owns
the per-target artifact mapping and feature schema; this module does not infer
by output position and does not substitute the global 17-output model.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
STORE = BACKEND_ROOT / "integration_store"
OUT_DIR = STORE / "dnn_batch"
OUT = OUT_DIR / "adm4_dnn.jsonl"
INDEX = OUT_DIR / "adm4_dnn_index.json"
COVERAGE = STORE / "coverage" / "adm4_evaluation.jsonl"
POPULATION = STORE / "published" / "fact_population.json"
NEEDS = STORE / "published" / "fact_needs.json"
REGISTRY = STORE / "model_registry"


def _canonical_admin(value: Any) -> str | None:
    from integration.dynamic_dnn.target_registry import canonical_adm4

    return canonical_adm4(value)


def _population() -> dict[str, dict[str, Any]]:
    """Latest unambiguous WorldPop ADM4 value with source provenance."""
    try:
        document = json.loads(POPULATION.read_text(encoding="utf-8"))
    except Exception:
        return {}
    grouped: dict[str, list[tuple[str, float, dict[str, Any]]]] = {}
    for row in document.get("rows") or []:
        code = _canonical_admin(row.get("admin_code"))
        value = row.get("value")
        if (
            not code
            or str(row.get("granularity") or "").lower() != "adm4"
            or str(row.get("source") or "worldpop").strip().lower() != "worldpop"
        ):
            continue
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            continue
        if number < 0 or number != number or number in (float("inf"), float("-inf")):
            continue
        period = str(row.get("year") or row.get("period") or "")
        grouped.setdefault(code, []).append((period, number, {
            "source": row.get("source") or "worldpop",
            "year": period,
            "unit": row.get("unit") or "people",
            "release": row.get("release") or "",
            "population_status": row.get("population_status") or "",
            "retrieved_at_utc": row.get("retrieved_at_utc") or "",
            "response_sha256": row.get("response_sha256") or "",
            "geometry_sha256": row.get("geometry_sha256") or "",
        }))
    result: dict[str, dict[str, Any]] = {}
    for code, candidates in grouped.items():
        latest_period = max(period for period, _, _ in candidates)
        latest_values = {value for period, value, _ in candidates if period == latest_period}
        if len(latest_values) == 1:
            candidate = next(
                metadata for period, value, metadata in candidates
                if period == latest_period and value in latest_values
            )
            result[code] = {"value": latest_values.pop(), **candidate}
    return result


def _villages() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not COVERAGE.exists():
        return out
    with COVERAGE.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            out.append({
                "adm4_code": row.get("adm4_code"),
                "desa": row.get("desa"),
            })
    return out


def _catalog_targets() -> dict[str, set[str]]:
    """Village SADD targets, identified by category/subgroup/section/unit/horizon."""
    try:
        document = json.loads(NEEDS.read_text(encoding="utf-8"))
    except Exception:
        return {}
    from integration.dynamic_dnn.target_registry import build_target_id

    out: dict[str, set[str]] = {}
    for row in document.get("rows") or []:
        if str(row.get("granularity") or "").strip().lower() != "adm4":
            continue
        code = _canonical_admin(row.get("admin_code"))
        if not code:
            continue
        target_id = build_target_id(
            row.get("category_code", ""),
            row.get("subgroup_code", ""),
            row.get("section", ""),
            row.get("calc_unit") or row.get("item_unit") or row.get("unit") or "",
            row.get("horizon") or row.get("period") or "",
        )
        out.setdefault(code, set()).add(target_id)
    return out


def build(limit: int | None = None) -> dict[str, Any]:
    """Persist one explicit result row per covered village."""
    from integration.dynamic_dnn.model_registry import DynamicModelRegistry
    from integration.dynamic_dnn.pipeline import infer_dynamic_batch

    started = time.time()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    model_registry = DynamicModelRegistry(REGISTRY)
    record = model_registry.active_record()
    if record is None or not record.promoted:
        return {"status": "NO_COMPATIBLE_ACTIVE_MODEL", "written": 0}

    targets = sorted(
        target for target in record.supported_targets
        if model_registry.supports_target(target)
    )
    population_by_admin = _population()
    catalog_by_village = _catalog_targets()
    villages = _villages()
    if limit is not None:
        villages = villages[:max(0, limit)]

    served = 0
    unavailable = 0
    with OUT.open("w", encoding="utf-8") as handle:
        for village in villages:
            code = _canonical_admin(village.get("adm4_code"))
            population_record = population_by_admin.get(code) if code else None
            values: dict[str, float] = {}
            missing: list[str] = []
            if population_record is None:
                missing = ["population"]
            else:
                try:
                    values["population"] = float(population_record["value"])
                    if values["population"] != values["population"] or values["population"] in (float("inf"), float("-inf")):
                        missing = ["non_finite_feature"]
                except (TypeError, ValueError, OverflowError):
                    missing = ["invalid_feature_value"]
            village_catalog = sorted(catalog_by_village.get(code, set())) if code else []
            supported_ids = [
                target for target in village_catalog
            if model_registry.supports_target(target)
            ]
            predictions = (
                infer_dynamic_batch(
                    REGISTRY.parent,
                    supported_ids,
                    values,
                )
                if code and not missing and supported_ids else {}
            )
            if predictions:
                status, reason = "PREDICTION_AVAILABLE", ""
            elif code is None:
                status, reason = "INVALID_ADMIN_CODE", "Kode desa tidak valid sebagai ADM4"
            elif missing:
                status, reason = "INPUT_UNAVAILABLE", f"Fitur registry tidak tersedia/valid: {', '.join(missing)}"
            elif not village_catalog:
                status, reason = "NO_SADD_CATALOG_TARGETS", "Tidak ada target fact_needs ADM4 untuk desa ini"
            elif not supported_ids:
                status, reason = "TARGETS_UNSUPPORTED", "Registry aktif belum mendukung target katalog desa ini"
            else:
                status, reason = "INFERENCE_UNAVAILABLE", "Artifact target tidak menghasilkan prediksi valid"
            if predictions:
                served += 1
            else:
                unavailable += 1
            document = {
                "adm4_code": code or village.get("adm4_code"),
                "desa": village.get("desa"),
                "status": status,
                "reason": reason,
                "model_version": record.version,
                "model_artifacts": {
                    target: record.target_artifacts[target].get("artifact_path", "")
                    for target in predictions
                },
                "features": {
                    "order": sorted(values),
                    "vector": [values[name] for name in sorted(values)],
                    "measured": values,
                    "values": values,
                    "provenance": {
                        "population": population_record or {
                            "source": "published/fact_population.json",
                            "status": "unavailable",
                        },
                    },
                },
                "predictions": predictions,
                "catalog_target_ids": village_catalog,
                "unsupported_target_ids": [target for target in village_catalog if target not in supported_ids],
                "predictions_available": len(predictions),
                "catalog_target_count": len(village_catalog),
                "supported_target_count": len(supported_ids),
                "ground_truth": "UNAVAILABLE",
            }
            handle.write(json.dumps(document, ensure_ascii=False, separators=(",", ":")) + "\n")

    counts = {
        "adm4_total": len(villages),
        "with_prediction": served,
        "without_input_or_supported_target": unavailable,
        "supported_targets": len(targets),
        "village_catalog_targets": sum(len(ids) for ids in catalog_by_village.values()),
        "model_version": record.version,
        "elapsed_sec": round(time.time() - started, 1),
    }
    INDEX.write_text(json.dumps({
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        **counts,
    }, indent=1, ensure_ascii=False), encoding="utf-8")
    return counts


if __name__ == "__main__":
    import sys

    limit = int(sys.argv[1]) if len(sys.argv) > 1 else None
    print(json.dumps(build(limit=limit), indent=1, ensure_ascii=False))
