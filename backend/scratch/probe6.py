import sys,os,json,time
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from integration.store import IntegrationStore
from integration.registry import DesaRegistry
reg=DesaRegistry.load()
hits=[r for r in reg.all() if str(getattr(r,'desa','')).strip().lower()=='sukajaya'] if hasattr(reg,'all') else []
if not hits:
    print('methods', [m for m in dir(reg) if not m.startswith('_')])
    print('sukajaya search via find')
    try:
        print(reg.find('sukajaya'))
    except Exception as e: print('find err',e)
else:
    for h in hits: print(h)
