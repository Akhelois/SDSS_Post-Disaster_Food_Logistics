import json
import os
import numpy as np
import pandas as pd

from config import LOGISTIK_PER_KK


def merge_nearby_hubs(cc, min_dist_m):
    min_dist_deg = min_dist_m / 111320
    coords = cc[['safe_lat', 'safe_lon']].values
    merged, used = [], set()
    for i in range(len(coords)):
        if i in used:
            continue
        group = [i]
        for j in range(i + 1, len(coords)):
            if j not in used:
                same_island = cc.iloc[i]['island'] == cc.iloc[j]['island']
                dist = np.sqrt((coords[i][0] - coords[j][0]) ** 2 + (coords[i][1] - coords[j][1]) ** 2)
                if dist < min_dist_deg and same_island:
                    group.append(j)
                    used.add(j)
        used.add(i)
        rows = cc.iloc[group]
        all_desa = set()
        for dl in rows['desa_list'].dropna():
            for d in str(dl).split(', '):
                d = d.strip()
                if d and d != 'Tidak Diketahui':
                    all_desa.add(d)
        best_hub = rows.loc[rows['jumlah_red'].idxmax()]
        merged.append({
            'safe_lat': best_hub['safe_lat'],
            'safe_lon': best_hub['safe_lon'],
            'desa_list': ', '.join(sorted(all_desa)) if all_desa else '',
            'jumlah_red': int(rows['jumlah_red'].sum()),
            'avg_confidence': float(rows['avg_confidence'].max()),
            'island': str(rows['island'].iloc[0]),
            'cluster_ids': list(rows['cluster_id'])
        })
    return pd.DataFrame(merged).reset_index().rename(columns={'index': 'hub_id'})


def calculate_priority_scores(zones):
    """
    Multi-Criteria Priority Scoring untuk distribusi logistik pasca-bencana.

    Three documented pillars: georeferenced incident-report count, WorldPop
    village population, and elapsed-time urgency. A missing pillar makes the
    score unavailable; population is not a vulnerability index, and elapsed
    time is not an emergency-duration scenario parameter.

    BOBOT (tetap/deterministik):
    Equal weighting method (Dawes, 1979) -- masing-masing 1/3.

    NORMALISASI:
    Min-max normalization per pilar, lalu skor akhir = weighted sum.

    KATEGORI PRIORITAS:
    Fixed documented thresholds: Kritis >= 0.65, Siaga >= 0.40, otherwise Waspada.
    """
    if not zones:
        return zones

    store_pop_map = {}
    population_year = None
    try:
        from integration.store import IntegrationStore
        _st = IntegrationStore(paths=None)
        _pdoc = _st.read_published("fact_population")
        if _pdoc:
            _worldpop_rows = []
            for _r in _pdoc.get("rows", []):
                _ac = str(_r.get("admin_code") or "").strip().upper()
                _source = str(_r.get("source") or "").strip().lower()
                _year = _r.get("year")
                _value = _r.get("value")
                _unit = str(_r.get("unit") or "").strip().lower()
                if (
                    len(_ac) == 12
                    and _ac.startswith("ID")
                    and _ac[2:].isdigit()
                    and _source == "worldpop"
                    and isinstance(_year, (int, float))
                    and np.isfinite(_year)
                    and float(_year).is_integer()
                    and _unit == "people"
                    and isinstance(_value, (int, float))
                    and np.isfinite(_value)
                    and _value >= 0
                ):
                    _worldpop_rows.append((_ac, int(_year), float(_value)))
            if _worldpop_rows:
                population_year = max(row[1] for row in _worldpop_rows)
                latest_rows = {}
                for _ac, _year, _value in _worldpop_rows:
                    if _year == population_year:
                        latest_rows.setdefault(_ac, []).append(_value)
                # A repeated ADM4 key in the selected snapshot is ambiguous;
                # never let input order silently choose its population value.
                store_pop_map = {
                    _ac: values[0]
                    for _ac, values in latest_rows.items()
                    if len(values) == 1
                }
    except Exception:
        store_pop_map = {}

    eligible = []
    for z in zones:
        count = z.get('count')
        population = None
        adm4_code = str(z.get('adm4_code') or z.get('adm4') or '').strip().upper()
        if adm4_code:
            population = store_pop_map.get(adm4_code)
        elapsed = z.get('elapsed_hours')

        valid_count = isinstance(count, (int, float)) and np.isfinite(count) and count >= 0
        valid_population = isinstance(population, (int, float)) and np.isfinite(population) and population >= 0
        event_date = z.get('event_date')
        valid_event_date = (
            event_date is not None
            and bool(str(event_date).strip())
            and pd.notna(pd.to_datetime(event_date, errors='coerce'))
        )
        valid_elapsed = (
            valid_event_date
            and isinstance(elapsed, (int, float))
            and np.isfinite(elapsed)
            and elapsed >= 0
        )
        z['population'] = population if valid_population else None
        z['pop_source'] = 'WorldPop' if valid_population else None
        z['required_pillars'] = 3
        z['available_pillars'] = sum((valid_count, valid_population, valid_elapsed))
        z['completeness_ratio'] = round(z['available_pillars'] / 3, 4)
        z['priority_pillars_provenance'] = {
            'kerusakan_fisik': {'status': 'observed' if valid_count else 'unavailable', 'source': 'georeferenced incident report points (count)'},
            'demografi_terdampak': {
                'status': 'estimated' if valid_population else 'unavailable',
                'source': 'WorldPop' if valid_population else None,
                'admin_code': adm4_code if valid_population else None,
                'year': population_year if valid_population else None,
                'unit': 'people' if valid_population else None,
            },
            'waktu_kritis': {'status': 'observed' if valid_elapsed else 'unavailable', 'source': 'elapsed_hours'},
        }
        if not (valid_count and valid_population and valid_elapsed):
            z.update(priority_score=None, priority_pct=None, priority_label='Tidak tersedia', priority_rank=None, priority_pillars=None)
            continue

        eligible.append((z, float(count), float(population), float(elapsed)))

    if not eligible:
        return zones

    densities = [row[1] for row in eligible]
    populations = [row[2] for row in eligible]
    urgencies = []
    for z, count, population, elapsed in eligible:
        if elapsed <= 0:
            urgency = 1.0
        elif elapsed <= 6:
            urgency = 1.0
        elif elapsed <= 24:
            urgency = 0.95 - ((elapsed - 6) / 18.0) * 0.15
        elif elapsed <= 72:
            urgency = 0.80 - ((elapsed - 24) / 48.0) * 0.25
        elif elapsed <= 168:
            urgency = 0.55 - ((elapsed - 72) / 96.0) * 0.20
        else:
            urgency = max(0.20, 0.35 - ((elapsed - 168) / 720.0) * 0.15)
        urgencies.append(round(urgency, 4))

    log_d = [np.log1p(c) for c in densities]
    log_p = [np.log1p(p) for p in populations]

    min_ld, max_ld = min(log_d), max(log_d)
    min_lp, max_lp = min(log_p), max(log_p)

    d_norm = [(v - min_ld) / (max_ld - min_ld) if max_ld > min_ld else 0.5 for v in log_d]
    p_norm = [(v - min_lp) / (max_lp - min_lp) if max_lp > min_lp else 0.5 for v in log_p]

    W_DENSITY = 1.0 / 3.0
    W_POPULATION = 1.0 / 3.0
    W_URGENCY = 1.0 / 3.0

    raw_scores = []
    for i in range(len(eligible)):
        s = (W_DENSITY * d_norm[i] +
             W_POPULATION * p_norm[i] +
             W_URGENCY * urgencies[i])
        raw_scores.append(s)

    min_s = min(raw_scores)
    max_s = max(raw_scores)

    for i, (z, _, _, _) in enumerate(eligible):
        if max_s > min_s:
            scaled_score = 0.15 + ((raw_scores[i] - min_s) / (max_s - min_s)) * 0.83
        else:
            scaled_score = raw_scores[i]

        pillar_damage = round(d_norm[i], 4)
        pillar_pop = round(p_norm[i], 4)
        pillar_urgency = urgencies[i]

        z['priority_score'] = round(scaled_score, 4)
        z['priority_pillars'] = {
            'kerusakan_fisik': pillar_damage,
            'demografi_terdampak': pillar_pop,
            'waktu_kritis': pillar_urgency,
            'bobot_kerusakan': round(W_DENSITY, 4),
            'bobot_demografi': round(W_POPULATION, 4),
            'bobot_waktu': round(W_URGENCY, 4),
            'kontribusi_kerusakan': round(W_DENSITY * pillar_damage, 4),
            'kontribusi_demografi': round(W_POPULATION * pillar_pop, 4),
            'kontribusi_waktu': round(W_URGENCY * pillar_urgency, 4)
        }

    ranked = sorted((row[0] for row in eligible), key=lambda x: x['priority_score'], reverse=True)
    for rank, z in enumerate(ranked, 1):
        z['priority_rank'] = rank
        score = z['priority_score']
        if score >= 0.65:
            z['priority_label'] = 'Kritis'
        elif score >= 0.40:
            z['priority_label'] = 'Siaga'
        else:
            z['priority_label'] = 'Waspada'

    return zones

