# 検証の再現手順

Python 3.12 を利用します。以下はリポジトリのルートで実行する PowerShell の例です。入力データと棟別の中間ファイルは Git 管理から除外しています。

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m unittest discover -s tests
```

上のテストには、配布する集計表だけで市と調査区、図郭と面積区分、各推定方法の比較母数を照合する検査も含みます。Node.js を利用できる場合は `node --test tests/shimada_3d.test.js` で3D表示の計算も検査できます。

東かがわ市だけを試作する場合は[香川県の調査と標高タイルからの作成手順](higashikagawa.md)を使ってください。下記の4市区のファイルは不要です。

## 中間ファイルがある場合

`full_37201.parquet`、`grid_22209.parquet`、`las_13104.parquet`、`las_13101.parquet` があるフォルダを `--work` で指定します。元の集計表を保持するため、次の例では `work/check` に出力します。

```powershell
python src/summary.py --work ./work --out ./work/check
```

## 公開データから再計算する場合

国土交通省 [Project PLATEAU](https://www.mlit.go.jp/plateau/) の CityGML と Pacific Spatial Solutions [FLATEAU V2](https://source.coop/pacificspatial/flateau-2-0) の建物 GeoParquet を使います。下表の ZIP を `data/citygml/`、Parquet を `data/flateau/` に元の名前で置きます。自治体ごとに表の版だけを置いてください。

| 市区コード | CityGML | FLATEAU V2 |
| --- | --- | --- |
| 13101 | [13101_chiyoda-ku_pref_2025_citygml_1_op.zip](https://assets.cms.plateau.reearth.io/assets/d1/e11ec4-3ad6-4923-a441-32cbd7455dee/13101_chiyoda-ku_pref_2025_citygml_1_op.zip) | [chiyoda-ku-13101_building_lod0.parquet](https://data.source.coop/pacificspatial/flateau-2-0/flateau-v2-by-city/chiyoda-ku-13101/chiyoda-ku-13101_building_lod0.parquet) |
| 13104 | [13104_shinjuku-ku_pref_2025_citygml_1_op.zip](https://assets.cms.plateau.reearth.io/assets/db/2866b9-e3c2-4bc4-83d3-b7b42e9b85a1/13104_shinjuku-ku_pref_2025_citygml_1_op.zip) | [shinjuku-ku-13104_building_lod0.parquet](https://data.source.coop/pacificspatial/flateau-2-0/flateau-v2-by-city/shinjuku-ku-13104/shinjuku-ku-13104_building_lod0.parquet) |
| 37201 | [37201_takamatsu-shi_city_2022_citygml_4_op.zip](https://assets.cms.plateau.reearth.io/assets/f8/919edd-4961-4b84-a02d-61254c9d2d53/37201_takamatsu-shi_city_2022_citygml_4_op.zip) | [takamatsu-shi-37201_building_lod0.parquet](https://data.source.coop/pacificspatial/flateau-2-0/flateau-v2-by-city/takamatsu-shi-37201/takamatsu-shi-37201_building_lod0.parquet) |
| 22209 | [22209_shimada-shi_city_2023_citygml_2_op.zip](https://assets.cms.plateau.reearth.io/assets/ae/e64fed-9a3e-4b90-a8a5-e53d327b41e0/22209_shimada-shi_city_2023_citygml_2_op.zip) | [shimada-shi-22209_building_lod0.parquet](https://data.source.coop/pacificspatial/flateau-2-0/flateau-v2-by-city/shimada-shi-22209/shimada-shi-22209_building_lod0.parquet) |

### 外形、階数、地盤、点群

- 高松市は [香川県の建物用途現況](https://opendata.pref.kagawa.lg.jp/dataset/917.html) の 4市5町 SHP 版を `data/kagawa.zip` に配置します。底面には高松市 CityGML の地形 TIN を使います。[GIS 定義書](https://opendata.pref.kagawa.lg.jp/dataset/917/resource/15932/GIS%E5%AE%9A%E7%BE%A9%E6%9B%B8.pdf) に基づく係数は平屋 5.06、2階建て 4.02、3階建て以上 3.21 m/階です。
- 島田市は [都市計画基礎調査の建物利用現況](https://opendata.pref.shizuoka.jp/dataset/11874.html) を `data/shimada.zip` に配置します。地上階数 `KAISU1` の 999 は欠損として扱い、香川県の係数を試験的に適用しました。地盤には [VIRTUAL SHIZUOKA](https://registry.opendata.aws/virtual_shizuoka/) 中西部の航空レーザ 0.5 m グリッドを使います。図郭ごとの TXT 入り ZIP を `data/grid/08od*.zip` に配置します。
- 東京は [東京都 23 区の点群データ](https://www.geospatial.jp/ckan/dataset/tokyopc-23ku-2024) の LAS を使います。[新宿区の99図郭](../results/tiles_13104.csv) と [千代田区の20図郭](../results/tiles_13101.csv) をそれぞれ `data/las/13104/`、`data/las/13101/` に配置します。ファイル名は `09LD*.las` を想定しています。図郭一覧の `created` は LAS ヘッダーの作成日で、計測日は未確認です。座標系の記録がない図郭では図郭名と周辺座標から平面直角座標系第 IX 系と仮定しました。

### 実行

```powershell
New-Item -ItemType Directory -Path work -Force | Out-Null
foreach ($code in @('37201','22209','13104','13101')) {
    $zip = (Get-ChildItem -LiteralPath data/citygml -Filter "${code}_*.zip").FullName
    $flat = (Get-ChildItem -LiteralPath data/flateau -Filter "*-${code}_building_lod0.parquet").FullName
    python src/reference.py $zip "work/ref_${code}.parquet" $code
    if ($LASTEXITCODE -ne 0) { throw "reference $code" }
    python src/flateau.py $flat "work/ref_${code}.parquet" "work/flateau_${code}.json" $code
    if ($LASTEXITCODE -ne 0) { throw "flateau $code" }
}
python src/survey.py data/kagawa.zip work/ref_37201.parquet work/pairs_37201.parquet
python src/terrain.py work/pairs_37201.parquet data/citygml/37201_takamatsu-shi_city_2022_citygml_4_op.zip work/full_37201.parquet
python src/shimada.py data/shimada.zip work/ref_22209.parquet work/pairs_22209.parquet
python src/shimada_ground.py work/pairs_22209.parquet data/grid work/grid_22209.parquet
python src/cloud.py work/ref_13104.parquet data/las/13104 work/las_13104.parquet 13104
python src/cloud.py work/ref_13101.parquet data/las/13101 work/las_13101.parquet 13101
python src/summary.py --work work --out work/check
```

島田市で階数と航空レーザ点群を同じ外形で比較するには、この手順で作成した `grid_22209.parquet` を使います。[追加の4図郭の取得、検算、軽量Webマップ生成](shimada-lidar.md)を参照してください。

処理対象は上記の配布版と図郭に合わせています。別地域や別の版では、属性名、欠損値、図郭名、座標系と高さの取得方法を確認してください。出典データの再配布にあたっては、各提供者の利用条件を確認してください。
