import sys, json
sys.path.insert(0,".")
from integration.store import IntegrationStore
from services import region_allocation as ra
s=IntegrationStore()
for code in ("ID3201140004","ID8103141001","ID3201271005"):
    p,pp=ra.population_for(s,code)
    h,hp=ra.households_total(s,code)
    r=ra.reconcile_dukcapil_worldpop(s,code,h,hp,p,pp)
    print(code,"pop",p,pp.get("source"),pp.get("year"),"hh",h,hp.get("period"),"recon",r.get("status"))
