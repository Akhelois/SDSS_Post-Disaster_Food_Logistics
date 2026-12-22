import sys, os as _o
sys.path.insert(0,_o.getcwd())
import main
main._dashboard_cache["data"]=None; main._dashboard_cache["mtime"]=0; main._dashboard_cache["last_calc"]=0
d=main.get_dashboard_data()
rz=d['map_data']['red_zones']
print("red_zones:",len(rz))
print("sum(zona.count):",sum(z['count'] for z in rz))
print("metrics.total_damage:",d['metrics']['total_damage'])
print("metrics.total_kk:",d['metrics']['total_kk'])
print("geojson features:",len(main.load_geodata(main.OUTPUT_GEOJSON)))
