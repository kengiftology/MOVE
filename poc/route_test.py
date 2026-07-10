"""任意OD区間の car vs kei 比較テスト。

軽トラ運用の前提でデフォルトは有料道路(toll=ALL)を基本回避する
(優先度1/20 = 大回りになるくらいなら使うが、基本は無料道路)。
有料も使ってよい比較をしたい場合は --toll-ok を付ける。

usage: python route_test.py <from_lat,from_lon> <to_lat,to_lon> [名称] [--toll-ok]
出力: コンソールに比較表、results/test_<名称>.html に地図
"""
import json
import math
import os
import pathlib
import sys

from compare import MAP_TEMPLATE, analyze, load_signals, route

HERE = pathlib.Path(__file__).parent

AVOID_TOLL = {"priority": [{"if": "toll == ALL", "multiply_by": "0.05"}]}


def seg_km(pts: list, i: int, j: int) -> float:
    d = 0.0
    for n in range(i, min(j, len(pts) - 1)):
        lon1, lat1 = pts[n][:2]
        lon2, lat2 = pts[n + 1][:2]
        x = math.radians(lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2))
        y = math.radians(lat2 - lat1)
        d += 6371.0 * math.hypot(x, y)
    return d


def toll_km(path: dict) -> float:
    pts = path["points"]["coordinates"]
    return sum(
        seg_km(pts, a, b) for a, b, v in path["details"]["toll"] if v == "all"
    )


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--toll-ok"]
    avoid_toll = "--toll-ok" not in sys.argv
    alat, alon = map(float, args[0].split(","))
    blat, blon = map(float, args[1].split(","))
    name = args[2] if len(args) > 2 else "test"

    signal_cells = load_signals()
    rows = {}
    for profile in ("car", "kei"):
        p = route(
            profile,
            (alat, alon),
            (blat, blon),
            custom_model=AVOID_TOLL if avoid_toll else None,
            details=["toll"],
        )
        rows[profile] = analyze(p, signal_cells) | {"toll_km": toll_km(p)}

    c, k = rows["car"], rows["kei"]
    print(f"=== {name} {'(有料基本回避)' if avoid_toll else '(有料利用OK)'} ===")
    print(f"{'':14}{'標準(car)':>12} {'時短(kei)':>12} {'差':>10}")
    print(f"{'走行時間(分)':14}{c['time_min']:>12.1f} {k['time_min']:>12.1f} {k['time_min']-c['time_min']:>+10.1f}")
    print(f"{'距離(km)':14}{c['distance_km']:>12.1f} {k['distance_km']:>12.1f} {k['distance_km']-c['distance_km']:>+10.1f}")
    print(f"{'有料区間(km)':14}{c['toll_km']:>12.1f} {k['toll_km']:>12.1f} {k['toll_km']-c['toll_km']:>+10.1f}")
    print(f"{'右折(回)':14}{c['rights']:>12} {k['rights']:>12} {k['rights']-c['rights']:>+10}")
    print(f"{'左折(回)':14}{c['lefts']:>12} {k['lefts']:>12} {k['lefts']-c['lefts']:>+10}")
    print(f"{'信号(回)':14}{c['signals']:>12} {k['signals']:>12} {k['signals']-c['signals']:>+10}")

    # 損益分岐: 信号1回あたり平均待ちが何秒なら時短ルートが勝つか(右折25秒想定)
    ds, dr = c["signals"] - k["signals"], c["rights"] - k["rights"]
    dt = (k["time_min"] - c["time_min"]) * 60
    if ds > 0:
        print(f"損益分岐: 信号待ち平均 {(dt - dr * 25) / ds:.0f}秒/回 以上で時短ルートが勝つ")

    out = HERE / "results" / f"test_{name}.html"
    data = [{"name": name, "car": c["coordinates"], "kei": k["coordinates"]}]
    out.write_text(
        MAP_TEMPLATE.replace("__DATA__", json.dumps(data, ensure_ascii=False)),
        encoding="utf-8",
    )
    print(f"map: {out}")
    os.startfile(out)  # 地図を毎回ブラウザで自動オープン


if __name__ == "__main__":
    main()
