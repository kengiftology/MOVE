"""OSM前処理: 車の信号ノード(highway=traffic_signals)に crossing:signals=yes を付与する。

GraphHopperのOSMCrossingParserは crossing:signals タグしか読まないため、
このタグを合成することで設定ファイルのみで信号ペナルティを実現する。
同時に信号ノードの座標一覧を signals.csv に出力する(ルート検証時の信号カウント用)。

usage: python preprocess_signals.py <in.pbf> <out.pbf> <signals.csv>
"""
import sys
import time

import osmium


def main(src: str, dst: str, csv_path: str) -> None:
    t0 = time.time()
    n_signals = 0
    n_python = 0

    fp = osmium.FileProcessor(src)
    with osmium.SimpleWriter(dst, overwrite=True) as writer, open(
        csv_path, "w", encoding="utf-8"
    ) as csv:
        csv.write("node_id,lat,lon\n")
        # highwayキーを持つノードだけPython側に流し、それ以外(無タグノード・
        # ウェイ・リレーション)はC++側で直接writerへ流して高速化する
        flt = osmium.filter.KeyFilter("highway").enable_for(osmium.osm.NODE)
        for o in fp.with_filter(flt).handler_for_filtered(writer):
            n_python += 1
            if o.is_node() and o.tags.get("highway") == "traffic_signals":
                n_signals += 1
                loc = o.location
                csv.write(f"{o.id},{loc.lat:.7f},{loc.lon:.7f}\n")
                tags = {t.k: t.v for t in o.tags}
                tags["crossing:signals"] = "yes"
                writer.add(o.replace(tags=tags))
            else:
                writer.add(o)

    print(f"done in {time.time() - t0:.0f}s: {n_signals} signal nodes tagged, "
          f"{n_python} objects passed through python")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])
