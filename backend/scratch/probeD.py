import sys,os,json,time
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from integration.dynamic_dnn.pipeline import infer_dynamic_batch,_LOADED_MODELS
from integration.dynamic_dnn.target_registry import build_target_id
rec=json.load(open('integration_store/model_registry/registry.json'))
act=rec['versions'][rec['active_version']]
print('active',act['version'],'targets',len(act['supported_targets']),'artifact exists',os.path.exists(act['artifact_path']))
tids=act['supported_targets']
t0=time.time()
out=infer_dynamic_batch('integration_store',tids,[3413.65,1668.0,0.0,0.0])
print('first infer %.2fs'%(time.time()-t0),'n',len(out))
t1=time.time()
out2=infer_dynamic_batch('integration_store',tids,[3413.65,1668.0,0.0,0.0])
print('cached infer %.3fs'%(time.time()-t1))
print('cached models',list(_LOADED_MODELS))
for k in tids[:6]:
    print(k,round(out[k],3))
