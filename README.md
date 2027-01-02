# Japan 3D Buildings

日本全国の建物外形に高さと底面標高を付け、必要に応じて LOD1 相当の立体を生成できるオープンデータを目指します。基本の配布形式は GeoParquet を想定しています。

**検証段階（Experimental）**　PLATEAU 整備地域の4市区で計107,153棟の推定高さを比較し、別途、香川県東かがわ市で22,533件の立体を試作しました。全国版の建物データは未整備です。

## 静岡県の公開点群を3地域で追加検証

[藤枝市・菊川市・森町での検証](docs/virtual-shizuoka.md)では、PLATEAUの建物外形と公開点群を使いました。点群由来のモデル高さと比較できた **1,018件** の平均絶対差は **0.73 m**。菊川市で一律3 mとされていた324件のうち、194件が高さの補完候補です。測量資料が重複する可能性があり、4市区の既存集計とは別に扱います。

[静岡県32市町の照合表](docs/virtual-mesh.csv) ・ [高さと保留理由](results/virtual-heights.csv) ・ [軽量2D・3D地図の作成](docs/virtual-shizuoka.md#軽量地図)

## 島田市の公開点群と階数推定を同じ建物で比較

静岡県島田市の4図郭で、基礎調査の外形を共通に使って高さを求めました。両方式を照合できた **262棟** のPLATEAUとの平均絶対差は、香川県の階数係数で **1.46 m**、VIRTUAL SHIZUOKAの航空レーザ点群で **0.20 m** でした。PLATEAUも点群の中央値を用いており、元の測量が重複している可能性があります。

階数不明381棟のうち、要確認の61棟と推定保留の1棟を除く **319棟** が補完候補です。階数不明で照合できた120棟は大きな建物に偏っています。4図郭の結果は下記の4市区集計と分けています。

[検証結果・軽量Webマップの作成手順](docs/shimada-lidar.md) ・ [4方式の比較](results/shimada_lidar_baselines.csv) ・ [補完状況](results/shimada_lidar_coverage.csv)

## 東かがわ市の3D建物マップ

**軽量版**の `light.html` は、三本松・横内周辺の区画から始まります。市内を131区画に分け、選んだ1区画だけを2D・3Dで描画します。インターネット接続やWebGLは不要です。棟別データ入りのHTMLは手元で生成します。

県の2023年調査に収録された建物外形28,039件のうち、推定高さのある **22,533件（80.36%）** を立体化しました。高さ不明の5,506件は外形のみ表示します。建物を選ぶと階数・推定高さ・底面標高・屋根標高を確認できます。東かがわ市の値は収録状況を示し、下記4市区の高さ精度の比較には含みません。

[軽量版の使い方](docs/higashikagawa.md#軽量版) ・ [WebマップとGeoParquet・CityJSONの作成手順](docs/higashikagawa.md) ・ [市内の集計](results/higashikagawa.json) ・ [35調査区の内訳](results/districts_37207.csv)

[検証画像を見る](docs/validation.md) ・ [全国の調査対象と保有状況](docs/public-data-survey.md) ・ [比較結果の CSV](results/summary.csv) ・ [データの出典と再現手順](docs/reproduce.md) ・ [ライセンス](LICENSE)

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

## 全国の都市計画基礎調査

[PLATEAUの建築物配信目録](docs/plateau-buildings.csv)に対象298市区町村の情報があり、うち1件はテスト表記でした。[地理院の点群・標高の範囲](docs/municipal-mesh.csv)も1,374件について集計しました。[集計方法、例外と利用条件](docs/source-coverage.md)をあわせてご覧ください。

[1,374市区町村の調査台帳](docs/municipalities.csv) ・ [調査状況と再現手順](docs/national-inventory.md) ・ [点群の資料一覧](docs/point-cloud-sources.csv) ・ [高さの採用基準](docs/height-policy.md)

国交省の都市別一覧にある1,528行を市区町村コードで整理しました。PLATEAUの掲載名と配布先のコードが一致したのは291市区町村です。建物の整備範囲や、各棟で利用できる高さは別に確認します。

都市計画区域を含む **1,374 市区町村**（2025年3月末、東京23区を個別に集計）を、データ公開の有無を問わず最初の調査対象とします。2021年の国交省アンケートでは、回答した1,363市区町村のうち1,293市区町村が基礎調査の結果を整備または保有していました。棟別の建物ポリゴンを保有する市区町村の全国総数は未確定です。

[58市町の追加調査](docs/survey-followup.md)、[47市町村の配布ファイルの点検](docs/archive-review.md)、[東京・福岡の69件](docs/regional-surveys.md)を経て、配布案内や地域集計を含む基礎調査資料を確認したのは **283件**、建物ポリゴンの公開を確認できたのは **19市町** です。高松市・さぬき市・島田市・茅野市・宗像市の5市が一次調査時の PLATEAU 掲載名と一致しました。

[国土地理院の公共測量記録](docs/airborne-records.md)にある航空レーザ測量を含む事業の対象地域に、[1,302市区町村](docs/municipal-airborne.csv)の名前がありました。[計画機関・実施期間](docs/airborne-projects.csv)から原点群の所在を調べられます。屋根点の有無と一般配布の可否は個別に確認します。

[集計の根拠と内訳](docs/public-data-survey.md) ・ [市町別一覧（CSV）](docs/building-polygon-inventory.csv) ・ [公開データ一次調査表（Excel）](docs/全国3D建物_公開データ調査.xlsx)

## 収録内容

| 場所 | 内容 |
| --- | --- |
| [src](src) | CityGML 抽出、FLATEAU 照合、基礎調査・点群の処理、比較集計 |
| [results](results) | 高さ比較、外形照合、東かがわ市・島田市の点検結果、東京の使用図郭一覧 |
| [再現手順](docs/reproduce.md) | データの入手先、入力ファイルの配置、実行コマンド |
| [tests](tests) | 元データを必要としない動作テスト |

FLATEAU V2 の `cal_height_m`、`cal_zmin_m`、`cal_zmax_m` と CityGML の立体から算出した値を照合しました。対象 4市区の 399,081 棟では、各項目で 1 cm を超える差はありませんでした。高さの比較には、意味の異なる `measured_height` を混用しないようにしています。

## 追加検証と残る課題

- [会津若松市の建物現況](docs/archive-review.md)では48,586件の外形・階数を確認し、[重複や階数の異常など79件を保留](results/storeys_07202.csv)しました。階数からの試算候補は48,507件で、屋根と地盤は未検証です。
- [宗像市と茅野市の追加比較](docs/survey-transfer.md)では、高松市の階数別中央値と点群由来のモデル高さの平均絶対差が宗像市2022年度で1.55m、茅野市2021年度で2.00mでした。茅野市の地上0階32,296件は精度比較から外し、[外形照合の感度](results/survey_transfer_sizes.csv)を記録しました。

- [島田市の追加3図郭](docs/shimada-review.md)では、30㎡未満の階数不明215棟のうち40棟を照合しました。平均絶対差は0.071 mでしたが、175棟は未照合です。追加688棟のうち24棟で、外形を0.5 m内側に縮めると屋根標高の中央値が1 mを超えて変わりました。
- [東かがわ市の再点検](docs/higashikagawa-review.md)では、立体化した7件を保留しました。高さ不明5,506件のうち36件は外形の要確認、5,470件は屋根の観測待ちです。
- [東かがわ市の航空レーザ測量の原典](docs/higashikagawa-sources.md)を2事業まで絞り込みました。[129メッシュの優先順](results/mesh_37207_sources.csv)のうち上位21メッシュに2,760件が集中しています。

## 出典とライセンス

本プロジェクトのコードと付属ドキュメントには [MIT License](LICENSE) を適用します。

比較には、国土交通省 [Project PLATEAU](https://www.mlit.go.jp/plateau/)、Pacific Spatial Solutions [FLATEAU V2](https://source.coop/pacificspatial/flateau-2-0)、[香川県](https://opendata.pref.kagawa.lg.jp/dataset/917.html)・[島田市](https://opendata.pref.shizuoka.jp/dataset/11874.html) の都市計画基礎調査、[VIRTUAL SHIZUOKA](https://registry.opendata.aws/virtual_shizuoka/)、[東京都の点群データ](https://www.geospatial.jp/ckan/dataset/tokyopc-23ku-2024) を利用しました。

東かがわ市の地盤標高は [© Mapterhorn](https://mapterhorn.com/attribution/) のTerrainタイルを加工しました。[Webマップの出典と利用条件](docs/higashikagawa.md)に詳細を記載しています。

[集計結果](results) は各データを本プロジェクトで加工・集計したものです。原データや棟別の中間ファイルは同梱していません。各データには提供元の利用条件が適用されます。[対象年度と使用ファイル](docs/reproduce.md) をあわせてご確認ください。
