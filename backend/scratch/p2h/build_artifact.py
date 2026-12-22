import sys, os, json, time
sys.path.insert(0, os.getcwd())
import main, numpy as np

out_path = os.path.join('..', 'PHASE2H_MEASURED_MODEL_OUTPUT.json')

# 1. Real DNN outputs for every scored zone, straight from the live payload.
d = main.get_dashboard_data()
zones = d['map_data']['red_zones']
rows = []
for z in zones:
    item = z.get('itemized_logistics') or {}
    rows.append({
        "adm4_code": z.get('adm4_code'),
        "desa": z.get('desa'),
        "adm3": z.get('adm3'), "adm2": z.get('adm2'), "adm1": z.get('adm1'),
        "itemized_population": z.get('itemized_population'),
        "itemized_pop_source": z.get('itemized_pop_source'),
        "count_reports": z.get('count'),
        "outputs": item,
        "n_outputs": len(item),
    })

pred_meta = d.get('metrics', {})
art = {
    "generated_at_utc": time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
    "zones_total": len(zones),
    "zones_with_17_outputs": sum(1 for r in rows if r['n_outputs'] == 17),
    "zones_without_outputs": sum(1 for r in rows if r['n_outputs'] == 0),
    "output_dim_expected": 17,
    "source": "predict_itemized_logistics_batch / model/model_logistics.h5",
    "zones": rows,
}
json.dump(art, open(out_path,'w'), indent=1, default=str)
print("zones", len(zones), "| 17-output", art["zones_with_17_outputs"], "| empty", art["zones_without_outputs"])
print("sample", json.dumps(rows[0]["outputs"], indent=0)[:200])
