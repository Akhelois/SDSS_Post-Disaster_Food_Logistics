import sys, os as _o
sys.path.insert(0,_o.getcwd())
import main
d=main.get_dashboard_data()
rz=d['map_data']['red_zones']
tot=sum(z['count'] for z in rz)
print("zones:",len(rz))
print("sum of count over zones:",tot)
print("zones with count>0:",sum(1 for z in rz if z['count']>0))
print("metrics.total_damage:",d['metrics']['total_damage'])
