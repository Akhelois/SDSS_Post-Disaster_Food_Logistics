import sys,os,json,time
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from integration.store import IntegrationStore
from services.region_allocation import build_allocation
st=IntegrationStore(paths=None)
for code in ['ID3201140004','ID8103141001','ID3201271005']:
    t=time.time(); doc=build_allocation(st,code); dt=time.time()-t
    print('==',code,'status',doc['status'],'items',doc.get('items_total'),'preds_avail',doc.get('predictions_available'),'t=%.2fs'%dt)
    print('  model', {k:doc['model'].get(k) for k in ('loaded','artifact','model_version','active_targets_count','input_dim')})
    print('  dukcapil', doc['dukcapil']['total_households'], doc['dukcapil']['status'], doc['dukcapil']['provenance'].get('period'), doc['dukcapil']['provenance'].get('source'))
    print('  inputs_reason', str(doc.get('inputs_reason'))[:200])
    fb=doc.get('fallback')
    if fb: print('  fallback level',fb['level'],'items',fb['items_total'])
    for it in (doc.get('items') or [])[:2]:
        print('  item',it['identity']['item_code'],it['identity']['horizon'],'est',(it['estimasi'] or {}).get('value'),'pred',{k:it['prediction'].get(k) for k in ('status','reason','predicted_quantity')})
