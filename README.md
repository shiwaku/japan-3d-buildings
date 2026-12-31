# Japan 3D Buildings

日本全国の建物外形に高さと底面標高を付け、必要に応じて LOD1 相当の立体を生成できるオープンデータを目指します。基本の配布形式は GeoParquet を想定しています。

**検証段階（Experimental）**　現在は PLATEAU 整備地域の 4市区で、計 107,153 棟の推定高さを比較しています。公開物は検証コード、比較結果、再現手順です。全国版の建物データと立体生成機能は未整備です。

[検証画像を見る](docs/validation.md) ・ [比較結果の CSV](results/summary.csv) ・ [データの出典と再現手順](docs/reproduce.md) ・ [ライセンス](LICENSE)

## 検証画像

各図の左は PLATEAU の LOD1 の高さ、右は推定高さです。緑は差が ±1 m 以内、青は低め、黄・赤は高めの推定を示します。画像を選ぶと拡大できます。

| 航空レーザ点群（新宿区・千代田区） | 都市計画基礎調査（高松市・島田市） |
| --- | --- |
| [![点群による推定高さと PLATEAU を2街区で比較](docs/figures/03_lidar_3d.png)](docs/figures/03_lidar_3d.png) | [![基礎調査による推定高さと PLATEAU を2街区で比較](docs/figures/04_survey_3d.png)](docs/figures/04_survey_3d.png) |
| [点群の精度グラフ](docs/figures/01_lidar.png) | [基礎調査の精度グラフ](docs/figures/02_survey.png) |

3D 図は各地域から選んだ街区の例です。図中の棟数と平均絶対差は、その街区だけの集計です。全体の結果は次の表に示します。

[6枚の検証画像と解説](docs/validation.md) ・ [全107,153棟の散布図](docs/figures/05_all_buildings.png) ・ [島田市の階数推定3方式](docs/figures/06_shimada_storeys.png)

## 4市区での検証

PLATEAU CityGML の `bldg:lod1Solid` から最高標高と最低標高の差を求め、建物ごとに推定高さとの差を集計しました。平均絶対差はその差の絶対値の平均です。

| 地域 | PLATEAU 年度 | 高さの推定方法 | 比較棟数 | 平均絶対差 | 差が ±3 m 以内 |
| --- | ---: | --- | ---: | ---: | ---: |
| 高松市 | 2022 | 都市計画基礎調査の「建物高さ1」 | 80,631 | 1.86 m | 84.3% |
| 島田市 | 2023 | 基礎調査の地上階数に香川県の係数を適用 | 8,497 | 1.52 m | 86.9% |
| 新宿区の一部 | 2025 | 航空レーザ点群 | 17,757 | 0.30 m | 98.7% |
| 千代田区の一部 | 2025 | 航空レーザ点群 | 268 | 0.91 m | 92.2% |

[集計表](results/summary.csv) の `inputs` は処理対象の棟数、`height_available` は高さが得られた棟数、`n` は比較条件を満たした棟数です。符号付きの差は推定値から PLATEAU の値を引いたものです。

- **基礎調査**では、外形の重なりを表す IoU が互いに最大で 0.80 以上、かつ他の候補との IoU が 0.50 未満の組を採用しました。高さの有無と参照データの品質でも絞り込んでいます。
- **点群**では、PLATEAU の建物外形を固定し、外形内の点の標高中央値から、外周の地盤標高の最小値を引きました。地盤はクラス 2 の点から補間しました。点群の範囲に完全に含まれる外形を対象としています。
- **解釈上の注意**として、4市区で外形の由来や建物の構成が異なります。点群は PLATEAU の作成時に使われたデータと重複する可能性があります。数値は参照モデルとの一致度を表します。両手法の優劣や全国の精度はこの表だけでは判断できません。

高松市で階数ごとに PLATEAU の高さの中央値を求め、島田市の同じ 8,497 棟に適用すると、平均絶対差は **0.95 m** でした。高松市の標本が 100 棟未満の階数には香川県の係数を適用しました。島田市での該当は 1 棟です。[階数による推定方法の比較](results/shimada_transfer_metrics.csv)

## 収録内容

| 場所 | 内容 |
| --- | --- |
| [src](src) | CityGML 抽出、FLATEAU 照合、基礎調査・点群の処理、比較集計 |
| [results](results) | 4市区の集計値、FLATEAU 照合結果、東京の使用図郭一覧 |
| [再現手順](docs/reproduce.md) | データの入手先、入力ファイルの配置、実行コマンド |
| [tests](tests) | 元データを必要としない動作テスト |

FLATEAU V2 の `cal_height_m`、`cal_zmin_m`、`cal_zmax_m` と CityGML の立体から算出した値を照合しました。対象 4市区の 399,081 棟では、各項目で 1 cm を超える差はありませんでした。高さの比較には、意味の異なる `measured_height` を混用しないようにしています。

## 次の検証

まず同じ建物群について、基礎調査の外形を共通に使い、階数と点群から独立に高さを推定します。両方の高さが得られた棟で差を比較し、推定できない棟の割合も調べます。その後、PLATEAU 未整備地域へ展開する方針です。

## 出典とライセンス

本プロジェクトのコードと付属ドキュメントには [MIT License](LICENSE) を適用します。

比較には、国土交通省 [Project PLATEAU](https://www.mlit.go.jp/plateau/)、Pacific Spatial Solutions [FLATEAU V2](https://source.coop/pacificspatial/flateau-2-0)、[香川県](https://opendata.pref.kagawa.lg.jp/dataset/917.html)・[島田市](https://opendata.pref.shizuoka.jp/dataset/11874.html) の都市計画基礎調査、[VIRTUAL SHIZUOKA](https://registry.opendata.aws/virtual_shizuoka/)、[東京都の点群データ](https://www.geospatial.jp/ckan/dataset/tokyopc-23ku-2024) を利用しました。

[集計結果](results) は各データを本プロジェクトで加工・集計したものです。原データや棟別の中間ファイルは同梱していません。各データには提供元の利用条件が適用されます。[対象年度と使用ファイル](docs/reproduce.md) をあわせてご確認ください。
