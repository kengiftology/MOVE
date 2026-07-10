"""渋滞時間帯(朝ラッシュ想定)での時短モデル検証。

渋滞モデル(時間帯学習レイヤーのMVP。係数は仮置き・要実測較正):
  ・幹線(trunk/primary)の実勢速度 45%(40km/h→18km/h相当)
  ・二次幹線(secondary) 60% / 生活道路(tertiary以下) 85%
  ・信号待ち+30秒、右折+15秒(kei系のみ。待ち行列の伸びを表現)

比較する5ケース:
  A 標準・平常時       (car, 自由流)
  B 渋滞知らず標準     (Aのルートに固執してラッシュを走った場合)
  C 標準・渋滞考慮     (car + 渋滞速度 = 渋滞を知るナビの最速)
  D 時短・渋滞考慮     (kei + 渋滞速度 + ラッシュ増しペナルティ)
  E 裏道時短・渋滞考慮  (D + 大通り優先度0.5)

usage: python rush_test.py <from_lat,from_lon> <to_lat,to_lon> [名称]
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
SIGNAL_COND = "prev_crossing == TRAFFIC_SIGNALS && crossing == TRAFFIC_SIGNALS"
RIGHT_COND = "change_angle >= 40 && change_angle <= 140"

RUSH_SPEED = [
    {"if": "road_class == TRUNK || road_class == PRIMARY", "multiply_by": "0.45"},
    {"if": "road_class == SECONDARY", "multiply_by": "0.6"},
    {"if": "road_class == TERTIARY || road_class == UNCLASSIFIED || road_class == RESIDENTIAL",
     "multiply_by": "0.85"},
]
RUSH_TURNS = [
    {"if": SIGNAL_COND, "add": "30"},
    {"if": RIGHT_COND, "add": "15"},
]
URA_PRIORITY = [{"if": "road_class == TRUNK || road_class == PRIMARY", "multiply_by": "0.5"}]


def seg_km(pts, i, j):
    d = 0.0
    for n in range(i, min(j, len(pts) - 1)):
        lon1, lat1 = pts[n][:2]
        lon2, lat2 = pts[n + 1][:2]
        x = math.radians(lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2))
        y = math.radians(lat2 - lat1)
        d += 6371.0 * math.hypot(x, y)
    return d


def big_road_km(path):
    by = defaultdict(float)
    pts = path["points"]["coordinates"]
    for a, b, v in path["details"]["road_class"]:
        by[v] += seg_km(pts, a, b)
    return by["trunk"] + by["primary"]


def run(profile, points, cm):
    """複数waypoint対応のルート取得(compare.routeの2点版を拡張)。"""
    import urllib.request
    body = {
        "points": [[lon, lat] for lat, lon in points],
        "profile": profile,
        "points_encoded": False,
        "instructions": True,
        "calc_points": True,
        "custom_model": cm,
        "details": ["road_class"],
    }
    req = urllib.request.Request(
        "http://localhost:8989/route",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read())["paths"][0]


def pin_points(path, n=20):
    """ルート形状に沿った中間waypointを抽出(渋滞知らずの固執走行を再現)。"""
    pts = path["points"]["coordinates"]
    return [(pts[int(len(pts) * f)][1], pts[int(len(pts) * f)][0])
            for f in [i / (n + 1) for i in range(1, n + 1)]]


def main() -> None:
    alat, alon = map(float, sys.argv[1].split(","))
    blat, blon = map(float, sys.argv[2].split(","))
    name = sys.argv[3] if len(sys.argv) > 3 else "rush"
    A, B = (alat, alon), (blat, blon)

    signal_cells = load_signals()

    cm_flat = {"priority": AVOID_TOLL}
    cm_rush_car = {"priority": AVOID_TOLL, "speed": RUSH_SPEED}
    cm_rush_kei = {"priority": AVOID_TOLL, "speed": RUSH_SPEED, "turn_penalty": RUSH_TURNS}
    cm_rush_ura = {"priority": AVOID_TOLL + URA_PRIORITY, "speed": RUSH_SPEED,
                   "turn_penalty": RUSH_TURNS}

    rows = {}
    p_flat_car = run("car", [A, B], cm_flat)
    rows["A 標準・平常時"] = p_flat_car
    # B: Aのルートを中間waypointで固定し、渋滞速度で再計算
    rows["B 渋滞知らず標準(A固執)"] = run("car", [A, *pin_points(p_flat_car), B], cm_rush_car)
    rows["C 標準・渋滞考慮"] = run("car", [A, B], cm_rush_car)
    rows["D 時短・渋滞考慮"] = run("kei", [A, B], cm_rush_kei)
    rows["E 裏道時短・渋滞考慮"] = run("kei", [A, B], cm_rush_ura)

    # 実効時間 = 走行時間 + 信号待ち + 右折待ち(ターンペナルティは表示時間に
    # 入らないGraphHopper仕様のため、全案共通の待ち時間仮定で統一評価する)
    # ラッシュ時の仮定: 信号45秒/回、右折30秒/回(要実測較正)
    SIG_W, RIGHT_W = 45 / 60, 30 / 60
    FLAT_SIG_W, FLAT_RIGHT_W = 15 / 60, 25 / 60

    print(f"=== {name}: 朝ラッシュ条件(幹線45%速度 / 実効=+信号45s+右折30s) ===")
    print(f"{'案':24}{'走行(分)':>9}{'実効(分)':>9}{'距離(km)':>9}{'大通り(km)':>10}{'信号':>5}{'右折':>5}")
    res = {}
    for label, p in rows.items():
        r = analyze(p, signal_cells)
        r["big_km"] = big_road_km(p)
        if label.startswith("A"):
            r["eff_min"] = r["time_min"] + r["signals"] * FLAT_SIG_W + r["rights"] * FLAT_RIGHT_W
        else:
            r["eff_min"] = r["time_min"] + r["signals"] * SIG_W + r["rights"] * RIGHT_W
        res[label] = r
        print(f"{label:24}{r['time_min']:>9.1f}{r['eff_min']:>9.1f}{r['distance_km']:>9.1f}"
              f"{r['big_km']:>10.1f}{r['signals']:>5}{r['rights']:>5}")

    b, c = res["B 渋滞知らず標準(A固執)"], res["C 標準・渋滞考慮"]
    d, e = res["D 時短・渋滞考慮"], res["E 裏道時短・渋滞考慮"]
    print(f"\n渋滞時の時短効果(実効時間ベース):")
    print(f"  D 時短:     vs 渋滞知らず標準 {d['eff_min']-b['eff_min']:+.1f}分"
          f" / vs 渋滞考慮標準 {d['eff_min']-c['eff_min']:+.1f}分 (信号{d['signals']}回)")
    print(f"  E 裏道時短: vs 渋滞知らず標準 {e['eff_min']-b['eff_min']:+.1f}分"
          f" / vs 渋滞考慮標準 {e['eff_min']-c['eff_min']:+.1f}分 (信号{e['signals']}回)")

    # 地図: B(グレー)/D(赤)/E(青)+信号機
    signals = load_signal_coords_in_bbox(res.values())
    data = {
        "name": f"{name} 朝ラッシュ比較",
        "routes": [
            {"key": "渋滞知らず標準", "color": "#888", "w": 7,
             "pts": res["B 渋滞知らず標準(A固執)"]["coordinates"],
             "info": f"実効{b['eff_min']:.0f}分/信号{b['signals']}"},
            {"key": "時短", "color": "#e8442a", "w": 5,
             "pts": d["coordinates"], "info": f"実効{d['eff_min']:.0f}分/信号{d['signals']}"},
            {"key": "裏道時短", "color": "#1a73e8", "w": 3.5,
             "pts": e["coordinates"], "info": f"実効{e['eff_min']:.0f}分/信号{e['signals']}"},
        ],
        "signals": signals,
    }
    out = HERE / "results" / f"rush_{name}.html"
    out.write_text(MAP_SIG_TEMPLATE.replace("__DATA__", json.dumps(data, ensure_ascii=False)),
                   encoding="utf-8")
    print(f"\nmap: {out} (信号機{len(signals)}基を表示)")
    os.startfile(out)  # 毎回ブラウザで自動オープン


def load_signal_coords_in_bbox(results) -> list:
    lats, lons = [], []
    for r in results:
        for lon, lat, *_ in r["coordinates"]:
            lats.append(lat)
            lons.append(lon)
    pad = 0.01
    lat0, lat1 = min(lats) - pad, max(lats) + pad
    lon0, lon1 = min(lons) - pad, max(lons) + pad
    out = []
    with open(HERE / "data" / "signals.csv", encoding="utf-8") as f:
        next(f)
        for line in f:
            _, la, lo = line.rstrip().split(",")
            la, lo = float(la), float(lo)
            if lat0 <= la <= lat1 and lon0 <= lo <= lon1:
                out.append([round(la, 5), round(lo, 5)])
    return out


MAP_SIG_TEMPLATE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>MOVE PoC 渋滞時ルート比較</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>html,body,#map{height:100%;margin:0}
#panel{position:absolute;top:10px;right:10px;z-index:1000;background:#fff;
padding:10px 14px;border-radius:8px;box-shadow:0 1px 6px rgba(0,0,0,.3);font-family:sans-serif;font-size:13px}
.sw{display:inline-block;width:18px;height:4px;vertical-align:middle;margin-right:4px}
label{display:block;cursor:pointer;margin:2px 0}</style></head><body>
<div id="map"></div>
<div id="panel"><b id="ttl"></b><div id="items"></div>
<label><input type="checkbox" id="cb_sig" checked>
<span style="color:#f5a300">●</span> 信号機</label></div>
<script>
const D = __DATA__;
document.getElementById('ttl').textContent = D.name;
const map = L.map('map', {preferCanvas: true});
L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',
  {attribution:'&copy; OpenStreetMap contributors'}).addTo(map);
let bounds = null;
for (const r of D.routes) {
  const line = L.polyline(r.pts.map(c => [c[1], c[0]]),
    {color: r.color, weight: r.w, opacity: .85}).addTo(map);
  bounds = bounds ? bounds.extend(line.getBounds()) : line.getBounds();
  const lb = document.createElement('label');
  lb.innerHTML = `<input type="checkbox" checked><span class="sw" style="background:${r.color}"></span>${r.key} (${r.info})`;
  lb.querySelector('input').onchange = e =>
    e.target.checked ? line.addTo(map) : map.removeLayer(line);
  document.getElementById('items').appendChild(lb);
}
const sigLayer = L.layerGroup(D.signals.map(s =>
  L.circleMarker([s[0], s[1]], {radius: 3, color: '#c47f00', weight: 1,
    fillColor: '#ffb300', fillOpacity: .9})));
sigLayer.addTo(map);
document.getElementById('cb_sig').onchange = e =>
  e.target.checked ? sigLayer.addTo(map) : map.removeLayer(sigLayer);
map.fitBounds(bounds, {padding: [30, 30]});
</script></body></html>
"""

if __name__ == "__main__":
    main()
