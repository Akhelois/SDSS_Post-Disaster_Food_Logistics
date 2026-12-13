import sys,os,json
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from integration.registry import DesaRegistry
reg=DesaRegistry.load()
codes=list(reg.codes())
print('codes',len(codes))
for c in codes:
    r=reg.get(c)
    if r and 'sukajaya' in str(getattr(r,'desa','')).lower():
        print(c, r.desa, getattr(r,'kecamatan',''), getattr(r,'kabupaten',''), getattr(r,'provinsi',''))
