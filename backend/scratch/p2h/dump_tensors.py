import sys, os, json
sys.path.insert(0, os.getcwd())
import main
import services.itemized_logistics as il

captured = {}
orig = il.predict_itemized_logistics_batch
def spy(records):
    captured['records'] = [dict(r) for r in records]
    return orig(records)
il.predict_itemized_logistics_batch = spy

d = main.get_dashboard_data()
recs = captured.get('records', [])
zones = d['map_data']['red_zones']
print("records captured:", len(recs), "| zones:", len(zones), "| 17-out:", sum(1 for z in zones if z.get('itemized_logistics')))
json.dump(recs, open('scratch/p2h/actual_tensors.json','w'), indent=1, default=str)
