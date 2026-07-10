"""標準ルート(car) vs 軽トラ時短ルート(kei) の比較検証。

各ODペアについて両プロファイルでルートを取得し、
所要時間 / 距離 / 右折回数 / 左折回数 / 信号通過数 を集計する。
結果は results/results.json と results/summary.md に保存し、
2ルートを地図で見比べる results/map.html を生成する。

usage: python compare.py
"""
import json
import pathlib
import sys
import urllib.request

BASE = "http://localhost:8989"
HERE = pathlib.Path(__file__).parent
OUT = HERE / "results"

# (名称, 出発lat, 出発lon, 目的lat, 目的lon) — 関東の実在的な仕事移動を想定
OD_PAIRS = [
    ("世田谷・用賀 → 川崎・武蔵小杉", 35.6266, 139.6330, 35.5766, 139.6598),
    ("春日部 → 越谷",               35.9753, 139.7523, 35.8912, 139.7909),
    ("八王子 → 立川",               35.6559, 139.3389, 35.6978, 139.4138),
    ("船橋 → 松戸",                 35.7019, 139.9856, 35.7877, 139.9032),
    ("宇都宮 → 鹿沼",               36.5595, 139.8986, 36.5672, 139.7446),
    ("前橋 → 高崎",                 36.3833, 139.0733, 36.3228, 139.0128),
    ("土浦 → つくば",               36.0785, 140.2113, 36.0827, 140.1113),
    ("平塚 → 伊勢原",               35.3277, 139.3497, 35.3966, 139.3153),
    ("川越 → 所沢",                 35.9089, 139.4823, 35.7861, 139.4690),
    ("北千住 → 草加",               35.7496, 139.8049, 35.8254, 139.8052),
]

RIGHT_SIGNS = {2, 3}   # TURN_RIGHT, TURN_SHARP_RIGHT
LEFT_SIGNS = {-2, -3}  # TURN_LEFT, TURN_SHARP_LEFT


def load_signals() -> set[tuple[float, float]]:
    """信号ノード座標を1e-5度(≒1.1m)グリッドに丸めた集合として読む。"""
    cells = set()
    with open(HERE / "data" / "signals.csv", encoding="utf-8") as f:
        next(f)
        for line in f:
            _, lat, lon = line.rstrip().split(",")
            cells.add((round(float(lat), 5), round(float(lon), 5)))
    return cells


def route(
    profile: str,
    a: tuple[float, float],
    b: tuple[float, float],
    custom_model: dict | None = None,
    details: list[str] | None = None,
) -> dict:
    body = {
        "points": [[a[1], a[0]], [b[1], b[0]]],  # lon,lat順
        "profile": profile,
        "points_encoded": False,
        "instructions": True,
        "calc_points": True,
    }
    if custom_model:
        body["custom_model"] = custom_model
    if details:
        body["details"] = details
    req = urllib.request.Request(
        f"{BASE}/route",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read())["paths"][0]


def analyze(path: dict, signal_cells: set) -> dict:
    signs = [i["sign"] for i in path["instructions"]]
    pts = path["points"]["coordinates"]  # [lon, lat]
    signals = {
        (round(lat, 5), round(lon, 5))
        for lon, lat, *_ in pts
        if (round(lat, 5), round(lon, 5)) in signal_cells
    }
    return {
        "time_min": path["time"] / 60000,
        "distance_km": path["distance"] / 1000,
        "rights": sum(1 for s in signs if s in RIGHT_SIGNS),
        "lefts": sum(1 for s in signs if s in LEFT_SIGNS),
        "signals": len(signals),
        "coordinates": pts,
    }


def main() -> None:
    OUT.mkdir(exist_ok=True)
    signal_cells = load_signals()
    print(f"signal cells loaded: {len(signal_cells)}")

    results = []
    for name, alat, alon, blat, blon in OD_PAIRS:
        row = {"name": name}
        try:
            for profile in ("car", "kei"):
                p = route(profile, (alat, alon), (blat, blon))
                row[profile] = analyze(p, signal_cells)
            results.append(row)
            c, k = row["car"], row["kei"]
            print(
                f"{name}: car {c['time_min']:.1f}分/右折{c['rights']}/信号{c['signals']}"
                f" | kei {k['time_min']:.1f}分/右折{k['rights']}/信号{k['signals']}"
            )
        except Exception as e:
            print(f"{name}: ERROR {e}")
            row["error"] = str(e)
            results.append(row)

    with open(OUT / "results.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=1)

    write_summary(results)
    write_map(results)
    print(f"written: {OUT}")


def write_summary(results: list) -> None:
    lines = [
        "# PoC検証結果: 標準ルート(car) vs 軽トラ時短ルート(kei)",
        "",
        "kei = 右折ペナルティ(25s, 信号交差点では50s)+信号通過ペナルティ(15s)。",
        "速度モデル・通行可否は両者同一。時間はペナルティを含まない純粋な走行時間予測。",
        "",
        "| 区間 | 時間 car→kei (分) | 右折 car→kei | 左折 car→kei | 信号 car→kei | 距離 car→kei (km) |",
        "|---|---|---|---|---|---|",
    ]
    for r in results:
        if "error" in r:
            lines.append(f"| {r['name']} | ERROR: {r['error']} | | | | |")
            continue
        c, k = r["car"], r["kei"]
        lines.append(
            f"| {r['name']} | {c['time_min']:.1f} → {k['time_min']:.1f} "
            f"(+{k['time_min']-c['time_min']:.1f}) "
            f"| {c['rights']} → {k['rights']} | {c['lefts']} → {k['lefts']} "
            f"| {c['signals']} → {k['signals']} "
            f"| {c['distance_km']:.1f} → {k['distance_km']:.1f} |"
        )
    ok = [r for r in results if "error" not in r]
    if ok:
        dr = sum(r["car"]["rights"] - r["kei"]["rights"] for r in ok)
        ds = sum(r["car"]["signals"] - r["kei"]["signals"] for r in ok)
        dt = sum(r["kei"]["time_min"] - r["car"]["time_min"] for r in ok)
        lines += [
            "",
            f"**合計({len(ok)}区間)**: 右折 −{dr}回 / 信号 −{ds}回 / "
            f"走行時間 +{dt:.1f}分(モデル上。実際は右折・信号待ちの削減がこれを上回るかが論点)",
        ]
    (OUT / "summary.md").write_text("\n".join(lines), encoding="utf-8")


def write_map(results: list) -> None:
    data = [
        {
            "name": r["name"],
            "car": r["car"]["coordinates"],
            "kei": r["kei"]["coordinates"],
        }
        for r in results
        if "error" not in r
    ]
    html = MAP_TEMPLATE.replace("__DATA__", json.dumps(data, ensure_ascii=False))
    (OUT / "map.html").write_text(html, encoding="utf-8")


MAP_TEMPLATE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>MOVE PoC ルート比較</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
html,body,#map{height:100%;margin:0}
#panel{position:absolute;top:10px;right:10px;z-index:1000;background:#fff;
padding:10px 14px;border-radius:8px;box-shadow:0 1px 6px rgba(0,0,0,.3);font-family:sans-serif}
#panel button{display:block;width:100%;margin:2px 0;text-align:left;border:0;
background:#f0f0f0;padding:6px 8px;border-radius:4px;cursor:pointer}
#panel button.on{background:#1a73e8;color:#fff}
.legend{margin-top:8px;font-size:12px}
.sw{display:inline-block;width:18px;height:4px;vertical-align:middle;margin-right:4px}
</style></head><body>
<div id="map"></div>
<div id="panel"><b>区間を選択</b><div id="btns"></div>
<div class="legend"><span class="sw" style="background:#888"></span>標準(car)<br>
<span class="sw" style="background:#e8442a"></span>軽トラ時短(kei)</div></div>
<script>
const DATA = __DATA__;
const map = L.map('map');
L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',
  {attribution:'&copy; OpenStreetMap contributors'}).addTo(map);
let layers = [];
function show(i, btn) {
  layers.forEach(l => map.removeLayer(l)); layers = [];
  document.querySelectorAll('#btns button').forEach(b => b.classList.remove('on'));
  btn.classList.add('on');
  const d = DATA[i];
  const car = L.polyline(d.car.map(c => [c[1], c[0]]), {color:'#888', weight:6, opacity:.8}).addTo(map);
  const kei = L.polyline(d.kei.map(c => [c[1], c[0]]), {color:'#e8442a', weight:4, opacity:.9}).addTo(map);
  layers = [car, kei];
  map.fitBounds(car.getBounds().extend(kei.getBounds()), {padding:[30,30]});
}
DATA.forEach((d, i) => {
  const b = document.createElement('button');
  b.textContent = d.name;
  b.onclick = () => show(i, b);
  document.getElementById('btns').appendChild(b);
});
if (DATA.length) show(0, document.querySelector('#btns button'));
</script></body></html>
"""

if __name__ == "__main__":
    main()
