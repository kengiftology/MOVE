# PoC: 右折コスト・信号ペナルティの実装検証

コンセプト文書 §8 の最優先PoC。GraphHopper 11.0 の設定のみ(Javaコード変更なし)で
「右折最小化 × 信号回避」ルーティングが成立するかを、関東の実OSMデータで検証する。

## 仕組み

1. **前処理** ([preprocess_signals.py](preprocess_signals.py))
   GraphHopperは車の信号ノード `highway=traffic_signals` を標準では無視する
   (crossingパーサーは歩行者用 `crossing:signals` タグしか読まない)。
   そこで信号ノードに `crossing:signals=yes` を合成 → エッジに `crossing=TRAFFIC_SIGNALS`
   が乗り、カスタムモデルから参照可能になる。同時に信号座標を `data/signals.csv` に出力。

2. **プロファイル** ([config.yml](config.yml) / [custom_models/kei.json](custom_models/kei.json))
   - `car` = 標準(Google的な最短時間)
   - `kei` = 右折ペナルティ25秒(信号交差点の右折は50秒)+信号通過15秒
   - 速度・通行可否は両者完全に同一 → 差分がターンペナルティの純粋な効果になる
   - `change_angle` は符号付き(正=右)なので左側通行の日本では右折だけを狙い撃ちできる

3. **比較検証** ([compare.py](compare.py))
   関東10区間で両プロファイルを比較。所要時間 / 右折回数 / 信号通過数 / 距離を集計し、
   `results/summary.md`(表)と `results/map.html`(地図で2ルート重ね表示)を出力。

## 実行手順

```powershell
# 1. 前処理(数分)
python preprocess_signals.py data/kanto-latest.osm.pbf data/kanto-signals.osm.pbf data/signals.csv

# 2. グラフインポート(初回のみ、10〜20分)
& "C:\Program Files\Eclipse Adoptium\jdk-21.0.11.10-hotspot\bin\java.exe" -Xmx16g -jar graphhopper-web-11.0.jar import config.yml

# 3. サーバー起動(localhost:8989。ブラウザでGraphHopper Mapsが開ける)
& "C:\Program Files\Eclipse Adoptium\jdk-21.0.11.10-hotspot\bin\java.exe" -Xmx8g -jar graphhopper-web-11.0.jar server config.yml

# 4. 比較実行
python compare.py
```

## ペナルティ値の根拠(暫定・要実測チューニング)

| ペナルティ | 値 | 根拠 |
|---|---|---|
| 信号通過 | 15秒 | 平均サイクル長×停止確率の控えめな見積り |
| 右折(信号なし) | 25秒 | 対向車待ち |
| 右折(信号あり) | 50秒 | 対向待ち+右折待ちで余分なサイクルを跨ぐリスク |
| Uターン | 60秒 | GraphHopper推奨値 |

注意: ペナルティは経路選択にのみ影響し、表示所要時間には加算されない(GraphHopperの仕様)。
つまり比較表の時間差は「同じ速度モデルでの純粋な走行時間差」であり、
実際の時短効果 = 右折・信号待ち削減の実時間 −(走行時間の増分)として実測検証する。

## 既知の限界(PoCの割り切り)

- 信号判定はエッジ単位の近似(信号交差点に接する全エッジにフラグが付く)。
  隣接交差点が両方信号の場合など、まれに過剰カウントする
- 時間帯学習・幅員(軽トラ優位)はこのPoCの範囲外(次フェーズ)
- 信号カウントは座標マッチ(1e-5度グリッド)による近似
