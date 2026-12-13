import sys,os,json,time
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from integration.dynamic_dnn.target_registry import build_target_id
d=json.load(open('integration_store/published/fact_needs.json'))
reg=json.load(open('integration_store/model_registry/registry.json'))
from pathlib import Path
recs=json.load(open('integration_store/model_registry/target_registry.json'))
for code in ['ID32','ID8103141001']:
    rows=[r for r in d['rows'] if r['admin_code']==code]
    tids=[build_target_id(r.get('category_code',''),r.get('subgroup_code',''),r.get('section',''),r.get('horizon',''),r.get('calc_unit') or r.get('item_unit') or r.get('unit') or '') for r in rows]
    active=reg['versions'][reg['active_version']]
    sup=set(active['supported_targets'])
    print(code,'rows',len(rows),'support',sum(1 for t in tids if t in sup),'unsup',len([t for t in tids if t not in sup]))
    print(' sample unsupported', [t for t in tids if t not in sup][:3])
    print(' target_registry statuses', {k:sum(1 for e in recs['targets'].values() if e['status']==k) for k in set(e['status'] for e in recs['targets'].values())})
