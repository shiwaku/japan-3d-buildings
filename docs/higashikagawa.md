# 東かがわ市 3D建物マップ

香川県の2023年調査で東かがわ市に分類された28,039件に地盤標高を付け、推定高さがある **22,533件（80.36%）** をLOD1相当の立体にした。35調査区の収録件数を分母とした割合で、市内全建物に対する網羅率や推定精度を示すものではない。PLATEAU公式の整備成果ではなく、独自の試作である。

[要確認7件の原資料との照合と高さ不明5,506件の判定](higashikagawa-review.md) ・ [調査区別の保留理由](../results/districts_37207_review.csv)

## 軽量版

手元で生成した `work/higashikagawa/light.html` を開く。初期位置は**三本松・横内周辺のメッシュ51343206**。屋根の観測待ち221件、面積1㎡未満で高さ不明6件、推定高さあり1,334件の区画で、最初はその一部を拡大して表示する。

- 「区画全体」で表示中の区画を見渡す。左の地区名で、該当地区を含む区画を絞り込める。地区の境界で切らず、同じ区画にある周辺地区の建物も一緒に描く。色付きの小さな区画図からも移動できる。
- ドラッグで回転・傾きを変える。「移動」をオンにするとドラッグで移動できる。2Dでは北が上。地図にフォーカスした状態で矢印キー、＋・−、Homeも使える。
- 外形を押すか、市内の原資料IDを入力して検索する。建物の詳細の下の選択欄と左右の矢印で、市内全体の観測待ち5,470件、高さ不明の微小外形36件、立体の要確認7件をそれぞれたどれる。「位置のみ」の印は、外形が1画素に満たない場合やほかの建物に隠れた場合の目安。面積は元の外形から計算した値を表示する。
- 黄は屋根の観測待ち。赤は要確認で、微小外形や地盤の高低差が推定高さ以上の立体を含む。[地理院の標高データの原典](higashikagawa-sources.md)は屋根点群を探す手掛かり。表示する底面標高はMapterhornから求めた。高さ不明の5,506件には屋根標高も付けていない。

### 読み込みと確認範囲

HTMLは1ファイルで約4.24MB。起動時にファイル全体を読み、**選択中の1区画だけ**を建物データに変換して描く。WebGLや背景タイルは使わず、表示中に外部への通信は発生しない。描画時の横幅を操作中520画素、静止時1,120画素までに制限し、操作や表示領域などに変化がない間は再描画しない。背景付きの従来版は約12.90MB。サイズは今回の生成例で、CPU・メモリ使用量や速度の改善率は未計測。

外形内の代表点で[基準地域メッシュ](higashikagawa-sources.md)に割り当て、境界をまたぐ外形を切らずに1回だけ表示する。観測待ちがある129区画と、観測待ちがない2区画の計131区画。最大は51342299の1,827件。周囲の区画を連続して見る場合は背景付きの地図を使う。

2027年1月2日に元のGeoParquetと軽量版を照合し、28,039件の原資料ID、地区、用途、構造、階数、高さ、確認フラグが一致した。内側の穴は高さ不明の外形を含めて52個。表示用の座標は東西・南北の各軸で最大0.5mmの丸めがある。屋根の観測待ちの原典別件数と境界をまたぐ件数は[区画別集計](../results/mesh_37207_sources.csv)と一致した。

## 背景付きの地図

配布フォルダの `index.html` をWebGL 2対応ブラウザで開く。最初は三本松・湊周辺が表示される。地区名を選ぶと該当の調査区まで移動する。色は緑が5 m、青が8 m、オレンジが10 m以上。灰色の5,506件は高さ不明のため外形だけを示す。クリックすると調査区、用途、原資料のID、推定高さ、地盤標高などを確認できる。

「2D」は平面の外形、「3D」は平らな地図上で推定高さだけ押し出した表示。実際の地盤の起伏は描画しない。地盤標高を含む立体を扱うにはCityJSONを使う。地図の建物とMapLibre GL JSはHTMLに内蔵し、背景の[地理院タイル（淡色地図）](https://maps.gsi.go.jp/development/ichiran.html)のみオンラインで読み込む。

## 出力ファイル

| ファイル | 内容 |
| --- | --- |
| `light.html` | 1区画ずつ描画するオフラインの2D・3D地図。原資料IDで市内を検索できる |
| `index.html` | Webマップ。地図の表示地区を変えても、周囲の地区の建物は引き続き表示する |
| `higashikagawa.parquet` | 全28,039件の元の2D外形、出典、地区、階数、高さ、底面・屋根標高、確認フラグを含むGeoParquet 1.0 |
| `higashikagawa.city.json` | 屋根・底面・外壁と内壁を持つ22,533件のCityJSON 2.0のBuilding / Solid |
| `higashikagawa.json`、`districts_37207.csv` | 市内と調査区ごとの件数 |
| `review.csv` | 要確認の立体7件。外形面積1㎡未満の2件と、外周の標高差が推定高さ以上の5件 |
| `terrain-sha256.json` | 使用した387枚の標高タイルの z/x/y とSHA-256。取得版の照合用 |

### 高さ・座標・注意点

- `building_id` は市町番号・調査年・原資料のIDを組み合わせたキー。CityJSONのオブジェクトIDと共通。地図には末尾の `source_id` を表示する。
- `attr_h_m` は「建物高さ1」の原値。`est_h_m` はその正の値を採用した推定高さ。県は地上階数に階数別の係数を乗じている。`rule_h_m` は同じ係数で再計算した参考値。実測高さは未検証。原値0のレコードでは `est_h_m` と `roof_m` を欠損にして `status=height_missing` とした。
- 水平座標はJGD2011平面直角座標系第IV系（EPSG:6672、東・北の順、m）。ZはMapterhorn Terrainの標高値（m）。測量時点・鉛直基準の地域別照合は行っていない。
- 外周と内周を1 m以下の間隔に分け、Mapterhorn Terrainのズーム16、512ピクセルのTerrariumタイルをピクセル中心基準で双線形補間した。タイル境界では隣接タイルを参照。`base_m` は境界の最低標高、`ground_range_m` は最高と最低の差、`roof_m` は `base_m + est_h_m`。今回は全件で全標本点の標高を取得できた。地盤が急に変化する場所では一部が地中に入ることがある。
- `review` は面積が小さい場合に `small_area`、標高差が推定高さ以上なら `terrain`。該当レコードを残し、`status=solid` かつ `review` が空文字の条件で22,526件に絞れる。
- 立体では座標をミリメートルに丸めた。33件に内側の穴が計36個あり、すべて維持した。うち21件は境界同士の点接触をそのまま押し出すと縦の辺を4面が共有するため、内側の接点を1 mm動かした（`solid_ring_adjusted=true`）。元の外形はGeoParquetに保持した。桁数は測量精度を表さない。

## 再作成

Python 3.12を使い、リポジトリのルートで実行する。生成物は `work/higashikagawa/` に置く。Gitにはコード・文書・集計値だけを収録する。

1. [香川県の配布ページ](https://opendata.pref.kagawa.lg.jp/dataset/917.html)から「4市5町 5-1-1_建物用途現況_shp.zip」を取得し、`data/kagawa.zip` に置く。展開済みのSHPも指定できる。
2. [Mapterhorn Terrainの配布ページ](https://mapterhorn.com/data-access/)で日本の `6-55-25.pmtiles` を確認する。全体は約58 GiB。東かがわ市周辺のズーム16だけを切り出す場合は、[PMTiles CLI](https://docs.protomaps.com/pmtiles/cli) で次のように取得できる。手元に全体のファイルがある場合はそのまま指定できる。

```powershell
pmtiles extract https://download.mapterhorn.com/6-55-25.pmtiles data/higashikagawa-dem.pmtiles --bbox=134.20,34.15,134.46,34.30 --minzoom=16 --maxzoom=16
python -m pip install -r requirements.txt
python src/higashikagawa.py data/kagawa.zip data/higashikagawa-dem.pmtiles
python src/higashikagawa_light.py --fetch
```

軽量版の[生成処理](../src/higashikagawa_light.py)は[地盤データ原典の照合](higashikagawa-sources.md)と同じ範囲図を使用する。保存済みなら `--fetch` は不要。以下は背景付きの従来版を作る場合のみnpmで実行する。

```powershell
npm install --prefix work/maplibre --no-save --ignore-scripts maplibre-gl@5.24.0
python src/build_map.py work/maplibre/node_modules/maplibre-gl/dist
```

軽量版のオフラインテストでは合成した外形とNode.jsを使用する。

```powershell
python -m unittest discover -s tests
node --test --test-concurrency=1 tests/light_map.test.js tests/shimada_3d.test.js
```

## 出典と利用条件

建物外形・属性は香川県土木部都市計画課 [都市計画基礎調査（土地利用・建物）](https://opendata.pref.kagawa.lg.jp/dataset/917.html)（CC BY 4.0）を加工。[GIS定義書 2ページ](https://opendata.pref.kagawa.lg.jp/dataset/917/resource/15932/GIS%E5%AE%9A%E7%BE%A9%E6%9B%B8.pdf#page=2) ・ [利用時の注意事項](https://opendata.pref.kagawa.lg.jp/dataset/917/resource/15925/%E3%83%87%E3%83%BC%E3%82%BF%E5%88%A9%E7%94%A8%E6%99%82%E3%81%AE%E6%B3%A8%E6%84%8F%E4%BA%8B%E9%A0%85.pdf) ・ [利用規約](https://opendata.pref.kagawa.lg.jp/privacy.html)

地盤標高は [© Mapterhorn](https://mapterhorn.com/attribution/) のTerrainタイルを加工。日本域の原資料には国土地理院「基盤地図情報（数値標高モデル）」が含まれる。[提供元の情報](https://github.com/mapterhorn/mapterhorn/tree/main/source-catalog)と[利用条件](https://mapterhorn.com/faq/)を参照。背景付きの地図では国土地理院 [地理院タイル](https://maps.gsi.go.jp/development/ichiran.html)と [MapLibre GL JS 5.24.0](https://github.com/maplibre/maplibre-gl-js/blob/v5.24.0/LICENSE.txt) を使用し、ライセンス表記をHTMLに同梱した。各データとライブラリにはそれぞれの利用条件が適用される。
