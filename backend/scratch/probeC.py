import sys,os,json
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for ds in ['fact_households','fact_population','fact_impact']:
    d=json.load(open('integration_store/published/%s.json'%ds))
    print(ds,'rows',len(d['rows']),'batch',d.get('meta',{}).get('batch_id'))
    for c in ['ID3201140004','ID8103141001','ID3201271005']:
        rs=[r for r in d['rows'] if r.get('admin_code')==c]
        print(' ',c,len(rs), rs[:1])
