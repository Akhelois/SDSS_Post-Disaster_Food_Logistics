import sys,os,json
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from integration.dynamic_dnn.target_registry import TargetRegistry, build_target_id
d=json.load(open('integration_store/published/fact_needs.json'))
t=TargetRegistry(__import__('pathlib').Path('integration_store/model_registry/target_registry.json'))
rows=[r for r in d['rows'] if r.get('admin_code')=='ID32']
ok=0; miss=[]
for r in rows:
    tid=build_target_id(r.get('category_code'),r.get('subgroup_code'),r.get('section'),r.get('horizon'),r.get('calc_unit') or r.get('item_unit') or r.get('unit') or '')
    if t.get(tid): ok+=1
    else: miss.append(tid)
print('province rows',len(rows),'registered',ok,'miss',len(miss))
print(miss[:5])
