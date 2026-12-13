import sys,os,json
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
d=json.load(open('integration_store/published/fact_needs.json'))
for r in d['rows']:
    if r.get('admin_code')=='ID32' and r.get('category_code') in ('air_minum','beras'):
        print(r.get('category_code'), r.get('subgroup_code'), r.get('section'), r.get('horizon'), r.get('calc_unit') or r.get('item_unit'), r.get('value'), r.get('measure_kind'))
