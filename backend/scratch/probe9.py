import sys,os,json
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
d=json.load(open('integration_store/published/fact_needs.json'))
from collections import Counter
c=Counter(r.get('admin_code') for r in d['rows'])
print('rows',len(d['rows']),'regions',len(c))
for code in ['ID3201271005','ID3201271','ID3201','ID32','ID3201140004','ID8103141001']:
    print(code, c.get(code))
