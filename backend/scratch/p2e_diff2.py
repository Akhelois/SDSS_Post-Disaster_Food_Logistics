import sys, os as _o
sys.path.insert(0,_o.getcwd())
import main
main._dashboard_cache["data"]=None; main._dashboard_cache["mtime"]=0; main._dashboard_cache["last_calc"]=0
d=main.get_dashboard_data(); rz=d['map_data']['red_zones']
had=[z for z in rz if z.get('has_bmkg') or z.get('has_petabencana')]
print("payload zones:",len(rz))
print("zones with count==1:",sum(1 for z in rz if z['count']==1))
print("zones with count==1 & bmkg/pb:",sum(1 for z in rz if z['count']==1 and (z.get('has_bmkg') or z.get('has_petabencana'))))
print("sum count:",sum(z['count'] for z in rz))
# count distribution
from collections import Counter
print("count distribution (top):",Counter(z['count'] for z in rz).most_common(6))
