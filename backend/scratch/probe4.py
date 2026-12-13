import sys,os,time,json
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from integration.store import IntegrationStore
from services import region_allocation as ra
st=IntegrationStore(paths=None)
for c in ['ID3201140004','ID8103141001','ID3201271005']:
    t=time.perf_counter()
    d=ra.build_allocation(st,c)
    dt=time.perf_counter()-t
    print(c, d['status'], 'items',d.get('items_total'),'preds',d.get('predictions_available'),'t=%.2f'%dt,
          'model',d['model'].get('loaded'),d['model'].get('active_targets_count'),'fallback', bool(d.get('fallback')))
    if d.get('fallback'):
        fb=d['fallback']
        print('  fb level',fb['level'],fb['origin_name'],'items',len(fb['items']), 'sources', [(s['level'],s['name'],s['rows']) for s in fb.get('sources',[])])
        fbi=fb['items']
        print('  pred sample', [ (i.get('category_code'), (i.get('prediction') or {}).get('status'), (i.get('prediction') or {}).get('reason','')[:70]) for i in fbi[:3]])
        print('  value sample', [i.get('value') for i in fbi[:3]])
