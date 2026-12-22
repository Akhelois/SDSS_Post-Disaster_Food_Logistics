import sys, os, json
sys.path.insert(0, os.getcwd())
import main
import services.itemized_logistics as il
captured = {}
orig = il.predict_itemized_logistics_batch
def spy(records):
    captured['records'] = [dict(r) for r in records]
    captured['out'] = orig(records)
    return captured['out']
il.predict_itemized_logistics_batch = spy
d = main.get_dashboard_data()
zones = d['map_data']['red_zones']
recs = captured['records']; outs = captured['out']
zs = [z for z in zones if z.get('itemized_logistics')]
pairs = []
for z, r, o in zip(zs, recs, outs):
    pairs.append({"adm4": z.get('adm4_code'), "desa": z.get('desa'),
                  "count": z.get('count'), "sim_count": z.get('sim_count'),
                  "damage_provenance": z.get('damage_provenance'),
                  "itemized_population": z.get('itemized_population'),
                  "itemized_pop_source": z.get('itemized_pop_source'),
                  "input": [r['damage_count'], r['affected_kk'], r['total_population'],
                            r['disaster_type'], r['severity_level'], r['emergency_duration'], r['vulnerability_idx']],
                  "outputs": o})
json.dump(pairs, open('scratch/p2h/pairs.json','w'), indent=1, default=str)
print("pairs:", len(pairs))
