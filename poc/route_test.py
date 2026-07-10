"""任意OD区間の car vs kei 比較テスト。

usage: python route_test.py <from_lat,from_lon> <to_lat,to_lon> [名称]
出力: コンソールに比較表、results/test_<名称>.html に地図
"""
import json
import pathlib
import sys

from compare import MAP_TEMPLATE, analyze, load_signals, route

HERE = pathlib.Path(__file__).parent


def main() -> None:
    alat, alon = map(float, sys.argv[1].split(","))
    blat, blon = map(float, sys.argv[2].split(","))
    name = sys.argv[3] if len(sys.argv) > 3 else "test"

    signal_cells = load_signals()
    rows = {}
    for profile in ("car", "kei"):
        p = route(profile, (alat, alon), (blat, blon))
        rows[profile] = analyze(p, signal_cells)

    c, k = rows["car"], rows["kei"]
    print(f"=== {name} ===")
    print(f"{'':14}{'標準(car)':>12} {'時短(kei)':>12} {'差':>10}")
    print(f"{'走行時間(分)':14}{c['time_min']:>12.1f} {k['time_min']:>12.1f} {k['time_min']-c['time_min']:>+10.1f}")
    print(f"{'距離(km)':14}{c['distance_km']:>12.1f} {k['distance_km']:>12.1f} {k['distance_km']-c['distance_km']:>+10.1f}")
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


if __name__ == "__main__":
    main()
