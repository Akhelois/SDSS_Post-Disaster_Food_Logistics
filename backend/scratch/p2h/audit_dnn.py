import sys, os, json
sys.path.insert(0, os.getcwd())
import main
d = main.get_dashboard_data()
zs = d['map_data']['red_zones']
out=[]
for z in zs:
    sc = z.get('sim_count', z.get('count', 1))
    elapsed = z.get('elapsed_hours', 0) or 0
    sev = 4 if z.get('has_bmkg') else (3 if z.get('has_petabencana') else 2)
    dur = max(3, min(30, int(7 + (sc/10))))
    vuln = min(1.0, 0.3 + (sc/200.0) + (0.1 if elapsed>48 else 0))
    out.append({
      "adm4": z.get('adm4_code'), "desa": z.get('desa'),
      "count": z.get('count'), "sim_count": z.get('sim_count'),
      "damage_provenance": z.get('damage_provenance'),
      "itemized_population": z.get('itemized_population'),
      "itemized_pop_source": z.get('itemized_pop_source'),
      "population": z.get('population'),
      "pop_source": z.get('pop_source'),
      "disaster_type": z.get('disaster_type'),
      "severity": sev, "duration": dur, "vuln": round(vuln,3),
      "input_tensor": [sc, sc, z.get('itemized_population'), {'banjir':0,'gempa bumi':1,'gempa':1,'tanah longsor':2,'longsor':2,'angin kencang':3,'tsunami':4,'kebakaran':5,'kebakaran hutan':5}.get(str(z.get('disaster_type','')).lower().strip(),0), sev, dur, round(vuln,3)],
      "outputs": z.get('itemized_logistics'),
      "n_out": len(z.get('itemized_logistics') or {}),
    })
json.dump(out, open('scratch/p2h/dnn_audit.json','w'), indent=1, default=str)
print("zones", len(out))
uniq_tensor = len({tuple(r['input_tensor']) for r in out if r['n_out']==17})
uniq_out = len({tuple(sorted((r['outputs'] or {}).items())) for r in out if r['n_out']==17})
print("distinct input tensors:", uniq_tensor)
print("distinct output vectors:", uniq_out)
sim = sum(1 for r in out if r['count'] is not None and r['sim_count'] != r['count'])
print("zones where sim_count != count:", sim, "of", len(out))
