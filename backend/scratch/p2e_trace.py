import sys, os as _o
sys.path.insert(0,_o.getcwd())
import main, pandas as pd
from services.petabencana import fetch_petabencana_reports
geo = main.load_geodata(main.OUTPUT_GEOJSON)
print("A geojson rows:", len(geo))
pb = fetch_petabencana_reports(hours=72)
print("B live petabencana rows:", 0 if pb is None else len(pb))
merged = pd.concat([geo, pb], ignore_index=True) if pb is not None and not pb.empty else geo
print("C df_raw after concat:", len(merged))
conf = merged[merged['confidence'] >= 0.2]
print("D after confidence>=0.2:", len(conf))
print("=> total_damage = len(df_raw) =", len(merged))
