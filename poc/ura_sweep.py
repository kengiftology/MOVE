"""「信号少なく×裏道多く」の両立点を探すパラメータスイープ。

kei プロファイル(右折25s/信号15s)の上に、リクエスト側カスタムモデルで
  ・大通り(trunk/primary)の優先度係数
  ・信号通過の追加ペナルティ(秒)
を重ね、信号数と大通り距離のパレート表を出す。

usage: python ura_sweep.py <from_lat,from_lon> <to_lat,to_lon> [名称]
"""
import json
import math
import os
import pathlib
import sys
from collections import defaultdict

from compare import analyze, load_signals, route
from backstreet_test import MAP3_TEMPLATE

HERE = pathlib.Path(__file__).parent

AVOID_TOLL = [{"if": "toll == ALL", "multiply_by": "0.05"}]
SIGNAL_COND = "prev_crossing == TRAFFIC_SIGNALS && crossing == TRAFFIC_SIGNALS"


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
    pts = path["points"]["coordinates"]
    by = defaultdict(float)
    for a, b, v in path["details"]["road_class"]:
        by[v] += seg_km(pts, a, b)
    return by["trunk"] + by["primary"]


def variant_model(trunk_factor: float | None, extra_signal: int | None) -> dict:
    cm: dict = {"priority": list(AVOID_TOLL)}
    if trunk_factor is not None:
        cm["priority"].append(
            {"if": "road_class == TRUNK || road_class == PRIMARY",
             "multiply_by": str(trunk_factor)})
    if extra_signal:
        cm["turn_penalty"] = [{"if": SIGNAL_COND, "add": str(extra_signal)}]
    return cm


def main() -> None:
    alat, alon = map(float, sys.argv[1].split(","))
    blat, blon = map(float, sys.argv[2].split(","))
    name = sys.argv[3] if len(sys.argv) > 3 else "sweep"

    # (表示名, プロファイル, 大通り係数, 信号追加秒)
    variants = [
        ("標準(car)",        "car", None, None),
        ("時短(kei)",        "kei", None, None),
        ("大通り0.7",        "kei", 0.7, None),
        ("大通り0.7+信号30", "kei", 0.7, 30),
        ("大通り0.5+信号30", "kei", 0.5, 30),
        ("大通り0.5+信号60", "kei", 0.5, 60),
        ("大通り0.4+信号60", "kei", 0.4, 60),
        ("信号60のみ",       "kei", None, 60),
    ]

    signal_cells = load_signals()
    rows = []
    for label, profile, tf, es in variants:
        try:
            p = route(profile, (alat, alon), (blat, blon),
                      custom_model=variant_model(tf, es),
                      details=["road_class"])
            r = analyze(p, signal_cells)
            r["label"], r["big_km"] = label, big_road_km(p)
            rows.append(r)
        except Exception as e:
            print(f"{label}: ERROR {e}")

    print(f"=== {name} スイープ(有料基本回避) ===")
    print(f"{'案':18}{'時間(分)':>9}{'距離(km)':>9}{'大通り(km)':>10}{'信号':>5}{'右折':>5}{'左折':>5}")
    for r in rows:
        print(f"{r['label']:18}{r['time_min']:>9.1f}{r['distance_km']:>9.1f}"
              f"{r['big_km']:>10.1f}{r['signals']:>5}{r['rights']:>5}{r['lefts']:>5}")

    with open(HERE / "results" / f"sweep_{name}.json", "w", encoding="utf-8") as f:
        json.dump([{k: v for k, v in r.items() if k != "coordinates"} for r in rows],
                  f, ensure_ascii=False, indent=1)

    # 地図: car / kei / 両立案(kei比で信号を増やさず大通りを最も減らした案)
    kei = next(r for r in rows if r["label"] == "時短(kei)")
    cands = [r for r in rows if r["label"] not in ("標準(car)", "時短(kei)")
             and r["signals"] <= kei["signals"]]
    best = min(cands, key=lambda r: r["big_km"]) if cands else kei
    print(f"\n両立案: {best['label']} (信号{best['signals']}≦kei{kei['signals']}, "
          f"大通り{best['big_km']:.1f}km vs kei{kei['big_km']:.1f}km)")
    car = next(r for r in rows if r["label"] == "標準(car)")
    data = [{"name": f"{name} 両立案={best['label']}",
             "car": car["coordinates"], "kei": kei["coordinates"],
             "ura": best["coordinates"]}]
    out = HERE / "results" / f"sweep_{name}.html"
    out.write_text(MAP3_TEMPLATE.replace("__DATA__", json.dumps(data, ensure_ascii=False)),
                   encoding="utf-8")
    print(f"map: {out}")
    os.startfile(out)  # 地図を毎回ブラウザで自動オープン


if __name__ == "__main__":
    main()
