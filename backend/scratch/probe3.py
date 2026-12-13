import sys,os,time,json
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from integration.store import IntegrationStore
from services import region_allocation as ra
st=IntegrationStore(paths=None)
for c in ['ID3201140004','ID8103141001','ID3201271005']:
    hh=ra.households_total(st,c); pop=ra.population_for(st,c)
    print(c,'hh',hh[0],hh[1].get('period'),hh[1].get('source'),'pop',pop[0],pop[1].get('source'),pop[1].get('year'))
