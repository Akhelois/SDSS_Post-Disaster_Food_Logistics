"""17-item per-village food/relief need calculator.

``CALC_ITEMS`` is the single authoritative item schema: the model's output
order, the fallback's keys and every downstream CSV column are derived from it.
17 is a feature dimension, never a record cap. The fallback arithmetic is only
used when no model artefact is present and must be labelled as such by callers
(see :mod:`integration.calculator`).
"""

import os
import numpy as np
import pandas as pd

#: (column, unit) in model output order. ``*_kg`` / ``*_liter`` are weights and
#: volumes; ``*_pcs`` / ``*_pack`` / ``*_set`` / ``*_box`` are counts.
CALC_ITEMS: tuple[tuple[str, str], ...] = (
    ("beras_kg", "kg"),
    ("minyak_liter", "liter"),
    ("gula_kg", "kg"),
    ("indomie_pcs", "pcs"),
    ("roma_sari_gandum_pack", "pack"),
    ("roma_malkist_abon_pack", "pack"),
    ("roma_kelapa_pack", "pack"),
    ("roma_marie_susu_pack", "pack"),
    ("sarden_pcs", "pcs"),
    ("kornet_pcs", "pcs"),
    ("susu_full_cream_pcs", "pcs"),
    ("susu_dancow_box", "box"),
    ("matras_pcs", "pcs"),
    ("kasur_lipat_pcs", "pcs"),
    ("kompor_set", "set"),
    ("karpet_plastik_pcs", "pcs"),
    ("kipas_angin_pcs", "pcs"),
)

TARGET_COLUMNS: tuple[str, ...] = tuple(name for name, _ in CALC_ITEMS)

CALC_ITEM_UNITS: dict[str, str] = dict(CALC_ITEMS)

MODEL_ID = "itemized_logistics_dl"

MODEL_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'model')
H5_MODEL_PATH = os.path.join(MODEL_DIR, 'itemized_logistics_dl_model.h5')

_dl_model_cache = None

def _load_model():
    global _dl_model_cache
    if _dl_model_cache is None and os.path.exists(H5_MODEL_PATH):
        try:
            from tensorflow import keras
            _dl_model_cache = keras.models.load_model(H5_MODEL_PATH, compile=False)
        except Exception:
            pass
    return _dl_model_cache


def model_loaded() -> bool:
    """True when an artefact exists and Keras could load it."""
    return _load_model() is not None

def predict_itemized_logistics(damage_count, affected_kk, total_population, disaster_type="Banjir", severity_level=3, emergency_duration=10, vulnerability_idx=0.5):
    model = _load_model()
    
    disaster_map = {
        'banjir': 0,
        'gempa bumi': 1,
        'gempa': 1,
        'tanah longsor': 2,
        'longsor': 2,
        'angin kencang': 3,
        'tsunami': 4,
        'kebakaran': 5,
        'kebakaran hutan': 5
    }
    dt_clean = str(disaster_type).lower().strip()
    disaster_type_enc = disaster_map.get(dt_clean, 0)
    
    # Phase 2O: never fabricate an impact figure. A missing/zero affected-household
    # or population input is an upstream data gap, not a licence to infer one
    # from the damage count or from nothing. Callers that legitimately need a
    # fallback (e.g. `main.py` scoring live map zones) pass explicit values.
    if affected_kk is None or float(affected_kk) <= 0:
        raise ValueError(
            "affected_kk must be a positive measured or declared value; "
            "refusing to derive it from damage_count"
        )
    if total_population is None or float(total_population) <= 0:
        raise ValueError(
            "total_population must be a positive measured or declared value; "
            "refusing to derive it from affected_kk"
        )
        
    input_array = np.array([[
        float(damage_count),
        float(affected_kk),
        float(total_population),
        float(disaster_type_enc),
        float(severity_level),
        float(emergency_duration),
        float(vulnerability_idx)
    ]], dtype=np.float32)
    
    if model is not None:
        try:
            raw_preds = model.predict(input_array)
            preds = raw_preds[0] if len(raw_preds.shape) > 1 else raw_preds
            
            target_cols = list(TARGET_COLUMNS)
            
            result = {}
            for col, val in zip(target_cols, np.ravel(preds)):
                whole = CALC_ITEM_UNITS[col] not in ('kg', 'liter')
                result[col] = max(0.0, float(round(float(val)) if whole else round(float(val), 2)))
            return result
        except Exception:
            pass

    # No artefact, or the artefact raised: documented arithmetic fallback. The
    # caller labels this as ``fallback``; it is an estimate, never an observation.
    duration_factor = emergency_duration / 10.0
    return {
        'beras_kg': round(affected_kk * 5.0 * duration_factor, 2),
        'minyak_liter': round(affected_kk * 1.0 * duration_factor, 2),
        'gula_kg': round(affected_kk * 1.0 * duration_factor, 2),
        'indomie_pcs': int(affected_kk * 5 * duration_factor),
        'roma_sari_gandum_pack': int(affected_kk * 1 * duration_factor),
        'roma_malkist_abon_pack': int(affected_kk * 1 * duration_factor),
        'roma_kelapa_pack': int(affected_kk * 1 * duration_factor),
        'roma_marie_susu_pack': int(affected_kk * 1 * duration_factor),
        'sarden_pcs': int(affected_kk * 1 * duration_factor),
        'kornet_pcs': int(affected_kk * 1 * duration_factor),
        'susu_full_cream_pcs': int(affected_kk * 1 * duration_factor),
        'susu_dancow_box': int(affected_kk * 1 * duration_factor),
        'matras_pcs': affected_kk,
        'kasur_lipat_pcs': affected_kk,
        'kompor_set': affected_kk,
        'karpet_plastik_pcs': affected_kk,
        'kipas_angin_pcs': affected_kk
    }


def predict_itemized_logistics_batch(records):
    if not records:
        return []

    model = _load_model()
    target_cols = list(TARGET_COLUMNS)
    disaster_map = {
        'banjir': 0, 'gempa bumi': 1, 'gempa': 1, 'tanah longsor': 2,
        'longsor': 2, 'angin kencang': 3, 'tsunami': 4,
        'kebakaran': 5, 'kebakaran hutan': 5
    }

    input_rows = []
    for r in records:
        dc = float(r["damage_count"])
        akk = float(r["affected_kk"])
        pop = float(r["total_population"])
        # Phase 2O: a record without explicit impact/population figures is a
        # caller bug. Substituting damage_count or akk * 4 here would silently
        # turn an administrative count into a disaster-impact estimate.
        if dc < 0 or akk <= 0 or pop <= 0:
            raise ValueError(
                f"record {r.get('admin_code', '?')} lacks usable damage_count/"
                "affected_kk/total_population; refusing to substitute"
            )
        dt = disaster_map.get(str(r.get('disaster_type', '')).lower().strip(), 0)
        sev = float(r.get('severity_level', 3))
        dur = float(r.get('emergency_duration', 10))
        vuln = float(r.get('vulnerability_idx', 0.5))
        input_rows.append([dc, akk, pop, float(dt), sev, dur, vuln])

    preds = None
    if model is not None:
        try:
            inp = np.array(input_rows, dtype=np.float32)
            preds = model(inp, training=False).numpy()
        except Exception:
            try:
                preds = model.predict(inp, verbose=0)
            except Exception:
                preds = None

    results = []
    for i, r in enumerate(records):
        if preds is not None:
            res = {}
            for col, val in zip(target_cols, np.ravel(preds[i])):
                whole = CALC_ITEM_UNITS[col] not in ('kg', 'liter')
                res[col] = max(0.0, float(round(float(val)) if whole else round(float(val), 2)))
            results.append(res)
        else:
            akk = float(r["affected_kk"])
            dur = r.get('emergency_duration', 10)
            dur_fac = dur / 10.0
            results.append({
                'beras_kg': round(akk * 5.0 * dur_fac, 2),
                'minyak_liter': round(akk * 1.0 * dur_fac, 2),
                'gula_kg': round(akk * 1.0 * dur_fac, 2),
                'indomie_pcs': int(akk * 5 * dur_fac),
                'roma_sari_gandum_pack': int(akk * 1 * dur_fac),
                'roma_malkist_abon_pack': int(akk * 1 * dur_fac),
                'roma_kelapa_pack': int(akk * 1 * dur_fac),
                'roma_marie_susu_pack': int(akk * 1 * dur_fac),
                'sarden_pcs': int(akk * 1 * dur_fac),
                'kornet_pcs': int(akk * 1 * dur_fac),
                'susu_full_cream_pcs': int(akk * 1 * dur_fac),
                'susu_dancow_box': int(akk * 1 * dur_fac),
                'matras_pcs': int(akk),
                'kasur_lipat_pcs': int(akk),
                'kompor_set': int(akk),
                'karpet_plastik_pcs': int(akk),
                'kipas_angin_pcs': int(akk)
            })

    return results
