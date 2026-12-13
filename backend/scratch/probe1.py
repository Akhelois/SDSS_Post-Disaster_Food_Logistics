import sys,os
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from integration.store import IntegrationStore
from services import region_allocation as ra
st=IntegrationStore(paths=None)
idx=ra.region_index(st)
print('villages with rows', len(idx))
for c in ['ID3201140004','ID8103141001','ID3201271005','ID3201170001']:
    print(c, len(idx.get(c,[])))
