# 自治体別の建築物モデルと航空レーザ測量の範囲

[建築物モデルの配信目録 298件](plateau-buildings.csv) ・ [点群と標高の範囲 1,374件](municipal-mesh.csv) ・ [元の台帳](municipalities.csv) ・ [取得元と照合用の値](source-index.csv)

2027年1月2日に公開目録と範囲図を加工して集計した。2表は[全国台帳](national-inventory.md)の「市区町村コード」（先頭の0を含む5桁）で結合できる。**配信目録で建築物を確認できた自治体は298件で、うち1件にテスト表記がある**。地理院の有償点群、無償の自治体点群、地盤用の数値標高モデル（DEM）は分けて扱う。

## 建物と地形の配信

国土交通省の[PLATEAU配信サービス](https://docs.plateauview.mlit.go.jp/api/rest/operations/datacatalogplateau-datasets/)で、今回の対象1,374市区町村のうち[公開一覧](https://www.mlit.go.jp/plateau/open-data/)との初回照合で見つかった291件すべてに建築物のLOD1配信情報があった。さらに**守口市、門真市、宇和島市、室戸市、南国市、土佐市、東洋町**の7市町に2025年度のデータが載っていた。高知市は掲載リンク末尾の2023年に対して配信目録は2025年度。東かがわ市は今回の目録でも建築物を確認できなかった。

| 調べた項目 | 台帳内の件数 | 解釈 |
| --- | ---: | --- |
| 建築物の3D TilesにLOD1あり | 298 | 内訳は名称一致297件と「多古町（テスト）」1件。テスト分は通常の採用候補から外す |
| うちLOD2も配信 | 248 | うちLOD3を含む16件、そのうちLOD4を含む2件。各LODの整備範囲は異なる |
| APIのCityGML一覧で建築物を収録 | 297 | テスト表記1件を含む。射水市はこの一覧の外に配布案内あり |
| 上記のうち地形も収録 | 294 | 長野市、太地町、延岡市の3件は地物型に地形の記載がない |
| 基礎調査資料の直接対応が未調査で、建築物の配信がある | 175 | [東京・福岡の追加確認](regional-surveys.md)後の台帳で再集計。配信298件中123件に基礎調査資料のリンクあり |

[配信目録](plateau-buildings.csv)は `datasets` から `type_en=bldg` の3D Tilesを選び、自治体コードと都道府県・自治体名を照合した。名称のゼロ幅スペースを除去し、テスト表記を明記した。テクスチャの有無や区別配信を重ねて数えず、政令市は市単位に集約した。19市ではLOD1配信単位の区コードを併記した。東京の特別区は個別に数えた。対象外の自治体、都単位、サンプルはこの集計に含めていない。

- 「整備年度」はAPIの `year`、「登録年度」は `registration_year`。レーザの計測年は別に確認する。つくば市では建築物の3D TilesとCityGMLの登録年度と仕様番号が異なるため、別の列に保存した。
- [CityGML一覧](https://docs.plateauview.mlit.go.jp/datasets/citygml/)の `feature_types` に `bldg` があるものを照合し、`dem` の有無を併記した。「建物を含むCityGML」は年度指定のZIPリンク。**開くと大容量の取得が始まる場合がある**ので、先に「ZIPバイト数」を確認する。今回は目録だけを取得した。外形・高さ・地形の実ファイルや対象範囲は自治体ごとに要確認。
- [射水市の別目録](https://search.ckan.jp/datasets/www.geospatial.jp__ckan__dataset%3Aplateau-16211-imizu-shi-2024)には2024年度版CityGMLにLOD0・1の記載がある。[配布ページ](https://www.geospatial.jp/ckan/dataset/plateau-16211-imizu-shi-2024)も参照する。APIの空欄や範囲図の0件から非公開とは判定しない。
- 出典は国土交通省 [PLATEAU配信目録](https://api.plateauview.mlit.go.jp/datacatalog/plateau-datasets)。[サイトポリシー第3項](https://www.mlit.go.jp/plateau/site-policy/)に従い出典と加工を明示する。権利表記や個別条件、第三者の権利を確認し、棟別に配布する場合は使用版と加工内容を残す。

## 地理院の航空レーザ測量関連の範囲

[総務省統計局の市区町村別メッシュ・コード一覧](https://www.stat.go.jp/data/mesh/m_itiran.html)（2020年10月1日）と、国土地理院の[地理院地図](https://maps.gsi.go.jp/)の概略範囲図を加工した。表は**範囲図に入る約1kmメッシュの中心の数**。対照する範囲図はそれぞれ別で、数値を足し合わせない。

| 目録 | 1か所以上該当した自治体 | 他市区町村と共有しないメッシュでも該当 |
| --- | ---: | ---: |
| 地盤用DEM1A（1m） | 1,303 | 1,233 |
| 地盤用DEM5A（5m） | 1,372 | 1,360 |
| 地理院刊行の点群 | 259 | 234 |

[判定表](municipal-mesh.csv)の「単独メッシュ」は統計局の全国一覧でその自治体のみに属するメッシュ。台帳の対象外の自治体も境界判定に使用し、政令市では2020年時点の各区を市にまとめて同一メッシュを1回だけ数えた。1,374件中12件は単独メッシュがない。地理院点群の25件は共有メッシュだけで該当し、市区町村内で利用できるかは詳細図で確認する。単独のメッシュでも市域全体の収録や特定建物の点の存在は保証できない。

[地理院地図のレイヤー定義](https://github.com/gsi-cyberjapan/gsimaps/blob/gh-pages/layers_txt/layers7.txt)にある `fgd_dem1a_area_dtil`、`fgd_dem5a_area_dtil`、`3d_pcd_area_dtil` のズーム5でX 26～29、Y 11～14を照会し、配信のあったファイルをそれぞれ5件、5件、4件使用。HTTP 404のタイルはポリゴンを追加しなかった。点群範囲図の自己接触するリング1件は形状を修復し、面だけを使用した。中心が概略範囲の境界上にある場合も含む。公開時点・行政区域の時点差、沿岸や小面積の範囲、概略化、配信されなかったタイルによる見落としがあり得る。

- [地理院の点群](https://www.gsi.go.jp/gazochosa/tengun.html)は2026年12月28日版の範囲を使用。地表、建物や植生を含むLAZで、2次メッシュ単位の受注生産、有償。複製・使用について提供元が案内する[承認手続](https://www.gsi.go.jp/LAW/2930-index.html)を確認する。今回、購入・申請はしていない。
- [基盤地図情報のDEM](https://service.gsi.go.jp/kiban/app/help/)は地盤の候補。屋根標高の代用はできない。地理院の点群が0件の島田市、新宿区、千代田区でも自治体の公開点群を利用できた。[東かがわ市では詳細図で測量事業を確認](higashikagawa-sources.md)した。
- 出典は[総務省統計局](https://www.stat.go.jp/info/riyou.html)と[国土地理院](https://www.gsi.go.jp/kikakuchousei/kikakuchousei40182.html)。両機関の公開情報を本プロジェクトで加工・集計した。各範囲図の利用条件と原測量の成果の入手・再配布条件は個別に確認する。

## 再現

[既存の環境](reproduce.md)から実行する。`--fetch` は[入力一覧](source-index.csv)のURLから未取得の目録・範囲図・統計表だけを順番に保存する。手元に同じファイルがある場合は省略できる。外部データが更新されてバイト数やSHA-256が変わったときは処理が止まる。版の切替時は変更箇所を再確認する。

```powershell
python src/plateau_inventory.py --fetch
python src/municipal_mesh.py --fetch
python -m unittest discover -s tests
```

出力は `work/check/plateau-buildings.csv` と `work/check/municipal-mesh.csv`。保存するのは自治体別の目録と集計だけ。建物単位のデータや点群は付属しない。
