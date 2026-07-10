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

# 5. MOVE PoCアプリ(住所検索つき比較画面)を起動 → http://localhost:8080 が自動で開く
cd app; python -X utf8 server.py
```

## MOVE PoCアプリ(app/)

GraphHopper付属UIは住所検索が使えない(ジオコーダ未搭載)ため、専用画面を用意した。

- **住所・施設名で検索**(国土地理院APIを中継。番地・号レベルまで解決)/ 地図クリック / 座標直入力 / 現在地📍
- **3案比較カード**: 標準(グレー)/ 時短(赤)/ 裏道(青)を実効時間・信号数・右折数・有料距離で比較
- **自前ナビ(β)**: 選んだ案の完全な形状に沿って現在地追従・次の曲がり角までの距離表示・音声案内(300m前+直前の2段階、日本語)・目的地到着判定。ルートを60m以上外れると自動リルート(同じ案の条件で再計算)。画面ON固定(Wake Lock)。httpsアクセス時のみ有効
- 「Gマップ」ボタン: Googleマップへの引き継ぎも残置(経由地6点の近似。Googleが再最適化するため形状は保証されない)
- お気に入り(☆)・履歴チップ / 有料道路回避(既定ON)/ 渋滞時間帯モード(朝7-10時・夕16-19時は自動ON)/ 信号機表示
- 実効時間 = 走行時間+信号・右折待ち(平常15s/25s、渋滞45s/30s。仮定値・要実測較正)

### スマホから使う

1. PC画面右上の「📱スマホで使う」でQRコードを表示し、**同じWi-Fi内の**スマホで読み取る(`https://<PCのIP>:8443`)
2. 初回は自己署名証明書の警告 →「詳細設定」→「アクセスする」で進む(現在地📍にhttpsが必須のため)
3. ブラウザメニューの「ホーム画面に追加」でアプリ化
4. つながらない場合: 初回起動時に出るWindowsファイアウォールのダイアログで「アクセスを許可」しているか確認

- サーバーは `0.0.0.0` で待ち受け(http:8080 / https:8443)。証明書・アイコンは初回起動時に自動生成(cert.pem/key.pemはコミットしない)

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
