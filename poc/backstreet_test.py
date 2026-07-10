"""大通り回避(裏道)モデルの検証。

3ルートを比較する:
  car  = 標準(有料回避のみ)
  kei  = 時短(右折・信号ペナルティ+有料回避)
  ura  = 裏道時短(keiに加えて trunk/primary の優先度を下げる)

usage: python backstreet_test.py <from_lat,from_lon> <to_lat,to_lon> [名称] [強度]
強度: trunk/primaryの優先度係数(既定0.3。小さいほど大通りを嫌う)
"""
import json
import math
import os
import pathlib
import sys
from collections import defaultdict

from compare import analyze, load_signals, route

HERE = pathlib.Path(__file__).parent

AVOID_TOLL = [{"if": "toll == ALL", "multiply_by": "0.05"}]


def seg_km(pts: list, i: int, j: int) -> float:
    d = 0.0
    for n in range(i, min(j, len(pts) - 1)):
        lon1, lat1 = pts[n][:2]
        lon2, lat2 = pts[n + 1][:2]
        x = math.radians(lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2))
        y = math.radians(lat2 - lat1)
        d += 6371.0 * math.hypot(x, y)
    return d


def breakdown(path: dict) -> tuple[dict, list]:
    pts = path["points"]["coordinates"]
    by_class = defaultdict(float)
    for a, b, v in path["details"]["road_class"]:
        by_class[v] += seg_km(pts, a, b)
    by_street = defaultdict(float)
    for a, b, v in path["details"].get("street_name", []):
        if v:
            by_street[v] += seg_km(pts, a, b)
    top = sorted(by_street.items(), key=lambda x: -x[1])[:5]
    return dict(by_class), top


def main() -> None:
    alat, alon = map(float, sys.argv[1].split(","))
    blat, blon = map(float, sys.argv[2].split(","))
    name = sys.argv[3] if len(sys.argv) > 3 else "test"
    strength = float(sys.argv[4]) if len(sys.argv) > 4 else 0.3

    variants = {
        "car": ("car", {"priority": AVOID_TOLL}),
        "kei": ("kei", {"priority": AVOID_TOLL}),
        "ura": ("kei", {"priority": AVOID_TOLL + [
            {"if": "road_class == TRUNK || road_class == PRIMARY",
             "multiply_by": str(strength)},
        ]}),
    }

    signal_cells = load_signals()
    rows = {}
    for key, (profile, cm) in variants.items():
        p = route(profile, (alat, alon), (blat, blon),
                  custom_model=cm, details=["road_class", "street_name", "toll"])
        rows[key] = analyze(p, signal_cells)
        rows[key]["by_class"], rows[key]["top_streets"] = breakdown(p)

    print(f"=== {name} (有料基本回避 / 裏道強度={strength}) ===")
    hdr = f"{'':14}{'標準(car)':>12} {'時短(kei)':>12} {'裏道(ura)':>12}"
    print(hdr)
    for label, fld, fmt in [("走行時間(分)", "time_min", ".1f"),
                            ("距離(km)", "distance_km", ".1f")]:
        print(f"{label:14}" + "".join(f"{rows[k][fld]:>12{fmt}} " for k in ("car", "kei", "ura")))
    for label, fld in [("右折(回)", "rights"), ("左折(回)", "lefts"), ("信号(回)", "signals")]:
        print(f"{label:14}" + "".join(f"{rows[k][fld]:>12} " for k in ("car", "kei", "ura")))

    print("\n-- 道路種別の内訳(km) --")
    classes = sorted({c for r in rows.values() for c in r["by_class"]},
                     key=lambda c: -rows["car"]["by_class"].get(c, 0))
    for c in classes:
        print(f"{c:14}" + "".join(f"{rows[k]['by_class'].get(c, 0):>12.1f} " for k in ("car", "kei", "ura")))

    print("\n-- 主要道路(km) --")
    for k in ("car", "kei", "ura"):
        streets = " / ".join(f"{nm} {d:.1f}km" for nm, d in rows[k]["top_streets"])
        print(f"[{k}] {streets}")

    data = [{"name": name,
             "car": rows["car"]["coordinates"],
             "kei": rows["kei"]["coordinates"],
             "ura": rows["ura"]["coordinates"]}]
    out = HERE / "results" / f"backstreet_{name}.html"
    out.write_text(MAP3_TEMPLATE.replace("__DATA__", json.dumps(data, ensure_ascii=False)),
                   encoding="utf-8")
    print(f"\nmap: {out}")
    os.startfile(out)  # 地図を毎回ブラウザで自動オープン


MAP3_TEMPLATE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>MOVE PoC 3ルート比較</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>html,body,#map{height:100%;margin:0}
#panel{position:absolute;top:10px;right:10px;z-index:1000;background:#fff;
padding:10px 14px;border-radius:8px;box-shadow:0 1px 6px rgba(0,0,0,.3);font-family:sans-serif;font-size:13px}
.sw{display:inline-block;width:18px;height:4px;vertical-align:middle;margin-right:4px}
label{display:block;cursor:pointer}</style></head><body>
<div id="map"></div>
<div id="panel"><b id="ttl"></b>
<label><input type="checkbox" id="cb_car" checked><span class="sw" style="background:#888"></span>標準(car)</label>
<label><input type="checkbox" id="cb_kei" checked><span class="sw" style="background:#e8442a"></span>時短(kei)</label>
<label><input type="checkbox" id="cb_ura" checked><span class="sw" style="background:#1a73e8"></span>裏道(ura)</label>
</div>
<script>
const D = __DATA__[0];
document.getElementById('ttl').textContent = D.name;
const map = L.map('map');
L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',
  {attribution:'&copy; OpenStreetMap contributors'}).addTo(map);
const colors = {car:'#888', kei:'#e8442a', ura:'#1a73e8'};
const weights = {car:7, kei:5, ura:3.5};
const lines = {};
let bounds = null;
for (const k of ['car','kei','ura']) {
  lines[k] = L.polyline(D[k].map(c => [c[1], c[0]]),
    {color:colors[k], weight:weights[k], opacity:.85}).addTo(map);
  bounds = bounds ? bounds.extend(lines[k].getBounds()) : lines[k].getBounds();
  document.getElementById('cb_'+k).onchange = e =>
    e.target.checked ? lines[k].addTo(map) : map.removeLayer(lines[k]);
}
map.fitBounds(bounds, {padding:[30,30]});
</script></body></html>
"""

if __name__ == "__main__":
    main()
