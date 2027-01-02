# 全国の建物データ調査台帳

[1,374市区町村のCSV](municipalities.csv) ・ [20都道府県の点群関連資料](point-cloud-sources.csv) ・ [建物外形を確認した19市町](building-polygon-inventory.csv) ・ [高さの採用基準](height-policy.md)

2027年1月2日に照合。対象は[都市計画区域を含む市区町村](public-data-survey.md)で、区域外だけの自治体や準都市計画区域だけの自治体については別途調査が必要。自治体別CSVは1市区町村につき1行。市区町村コードは先頭の0を含む5桁の文字列として読み込む。

## 調査状況

[配信目録と範囲図の追加照合](source-coverage.md)では、[建築物モデルの配信情報](plateau-buildings.csv)を298市区町村で確認した。うち1件はテスト表記。[地理院の点群と標高の範囲](municipal-mesh.csv)は全1,374件を集計した。[公共測量の自治体別索引](municipal-airborne.csv)では、1,302件で航空レーザ測量を含む事業の記載があった。[記録の読み方](airborne-records.md)と[基礎調査資料の追加確認](survey-followup.md)をあわせて参照する。

| 確認したこと | 件数 | 読み方 |
| --- | ---: | --- |
| 対象自治体 | 1,374 | 市786、特別区23、町529、村36。複数の都市計画区域に名前が出る115市町村も1件として集計 |
| PLATEAUの掲載名・リンク先コードが一致 | 291 | 市217、特別区23、町45、村6。自治体全域の建物整備や最新年度を保証しない |
| 同じ都道府県・自治体名で基礎調査資料を確認 | 283 | 一次調査170件に44件と[東京・福岡の69件](regional-surveys.md)を追加。集計表や配布案内も含む。建物外形を確認したのは19市町 |
| 自治体別の基礎調査資料をまだ対応付けていないもの | 1,091 | 基礎調査資料を「未調査」とした。公開の有無は未判定 |
| 点群関連資料のある都道府県に属する自治体 | 676 | 市内で建物の屋根を取得できるかは別に判定する。県の記録には道路、森林、地盤だけの資料もある |

各行の件数は観点が異なり重複する。PLATEAUと基礎調査資料の両方に名前のある自治体は123件。PLATEAUの掲載名を確認できなかった1,083件も未整備とは断定しない。

### 資料の選び方

1. **建物外形**は「基礎調査資料」「調査時期等」「階数」「高さ」「配布形式」「基礎調査の利用条件」と資料URLを確認する。空欄は資料から値を転記できなかったことを示す。「項目なし」は配布項目に含まれないことを確認した場合に限る。資料に町丁目単位の集計しかない場合、棟別の高さに割り当てない。
2. **PLATEAU**は個別の配布ページで、対象範囲、整備年度、建物LOD、外形と高さの定義を確認する。「リンク末尾の年」はURLの一部。複数版が存在する場合もあり、計測年とは限らない。東京23区の一括リンクと特定エリアのリンクは各区の掲載名に加算していない。
3. **点群と地盤**は都道府県名で[資料一覧](point-cloud-sources.csv)と結合する。「資料あり」は調査の手がかり。点群の実際の取得範囲や時点が市区町村ごとに判明するまで、屋根を取得できるとは扱わない。市区町村の確認列の「公開未確認」は調べたが一般公開を確認できなかったもの、「未調査」は市区町村単位での記録がないもの。[静岡県の32市町](virtual-shizuoka.md)で「配布図郭のみ照合」とあるものは、2021年分に同じ図郭名があることを確認した。「該当図郭なし」はこの年度の照合条件での結果。検証資料のファイル名はこのディレクトリを基準にした相対パス。
4. **広域の候補**として国土地理院の[基盤地図情報](https://service.gsi.go.jp/kiban/)には[建築物の外周線と数値標高モデル](https://service.gsi.go.jp/kiban/app/help/)がある。配布範囲・更新時点・閉じた外形への変換可否と[測量成果の利用手続](https://www.gsi.go.jp/LAW/2930-index.html)を確認する。地盤用DEMだけでは屋根標高は得られない。

### 既存の検証範囲と利用条件

| 地域 | 外形・高さ | 点群・地盤、範囲と取得方法 |
| --- | --- | --- |
| [藤枝市・菊川市・森町](virtual-shizuoka.md) | 2023年度PLATEAUの建物外形を使用。基礎調査の外形確認数には含めない | 2021年分のVIRTUAL SHIZUOKAを各1図郭、0.5 m地盤格子と照合。飛行日と鉛直基準の確認は継続 |
| [島田市](shimada-review.md) | [市の基礎調査](https://opendata.pref.shizuoka.jp/dataset/11874.html)の建物利用調査はCC BY。階数からの高さは試算、調査年度は要確認 | 2021年度中西部の[VIRTUAL SHIZUOKA](https://registry.opendata.aws/virtual_shizuoka/)を公開バケットから取得。航空レーザ計7図郭と0.5 m地盤格子。CC BY 4.0とODbLのデュアルライセンス |
| [東かがわ市](higashikagawa-review.md) | [香川県の基礎調査](https://opendata.pref.kagawa.lg.jp/dataset/917.html)2023年、35調査区。県の[利用規約](https://opendata.pref.kagawa.lg.jp/privacy.html)と配布時の注意事項を参照 | [© Mapterhorn](https://mapterhorn.com/attribution/)の地盤を387タイル分使用。日本の原資料の時点と[利用条件](https://mapterhorn.com/faq/)を確認する。屋根を含む点群の一般配布条件は未確認 |
| [会津若松市](archive-review.md) | 建物現況SHPと階数。高さ項目なし | 航空レーザ測量を含む4事業を特定。屋根点群・地盤の実データは未調査 |
| [宗像市・茅野市](survey-transfer.md) | 宗像市は2017・2022年度のSHP、茅野市は2021年度のKMZ | 点群由来のモデル高さと照合。原点群・地盤は未調査 |
| [高松市](reproduce.md) | 同じ県の調査の2022年分。高さは階数からの推定値 | 高松市2022年度版CityGMLの地形TIN。点群を使った高さの推定は未実施 |
| [新宿区・千代田区](reproduce.md) | 各区2025年度版CityGMLの建物外形 | [東京都23区のLAS](https://www.geospatial.jp/ckan/dataset/tokyopc-23ku-2024)のうち新宿区99図郭、千代田区20図郭。地盤分類の点も利用。飛行日は未確認、再配布時に配布ページの条件を確認 |

[PLATEAUの利用条件](https://www.mlit.go.jp/plateau/faq/)は配布版の表示とあわせて確認する。台帳の条件欄には調査時の表示を転記しており、加工結果の全国一括再配布の可否は判定していない。

## 照合方法と再現

国交省の[令和7年都市計画現況調査](https://www.mlit.go.jp/toshi/tosiko/toshi_tosiko_tk_000217.html)の2025年3月31日現在、表2（1）（ニ）から市区町村名が入った1,528行を取得。都道府県と区域名の組は997件。東京は原表の各区を採用し、合計欄の「東京都区部」を重ねて足さない。国土地理院の[市区町村コード表](https://maps.gsi.go.jp/js/muni.js)はテキストとして読み、富谷市の新旧2コードは[市制施行の記録](https://www.e-stat.go.jp/municipalities/cities/absorption-separation-of-municipalities/04216)により旧04423を除外した。

[一次調査の原本](全国3D建物_公開データ調査.xlsx)の「PLATEAU掲載名」306件と[公開一覧](https://www.mlit.go.jp/plateau/open-data/)の一致を確認。「基礎調査」185件のうち対象外の自治体や複数市町の資料など15件は個別の自治体に転記せず、島田市は[建物ポリゴン確認表](building-polygon-inventory.csv)の確認結果を反映。「点群」20件は都道府県別に記録した。Excel原本は変更していない。さらに[58市町の点検結果](survey-followup.csv)を5桁コードと都道府県・市町名で照合し、県の案内と別に建物ファイルを確認した島田市では市の配布元を優先した。次に、別の[47市町村の配布ファイル](archive-checks.csv)を点検し、会津若松市を外形の確認済みに加えた。

香川県のうち[8市町の属性点検](../results/kagawa_candidates.csv)では、推定高さあり130,745件のうち622件を外形重複や属性の要確認として除いた。試作候補は193,703件中130,123件。これは地盤との照合前の件数で、東かがわ市の立体化後の要確認7件はこの段階では除いていない。琴平町は県の配布ページの調査年と異なるため、元属性の2021年を台帳に残した。

- 8市町の計算では外形が有効で面積が正かを検査し、頂点順を正規化した同一座標の重複群をすべて保留した。正の高さがあり、地上階数が欠損、階数別係数との差が0.5 m超、木造・土蔵造で16階以上のいずれかに該当する行も保留した。値の誤記とは断定していない。
- 読込時にGDALのポリゴン構成の警告があった。読込後は193,703件すべて有効かつ正の面積のポリゴンかマルチポリゴンだった。近接した外形や部分重複、位置の正しさは未検証。

### 再計算の手順

リポジトリのルートで以下を実行する。市区町村台帳の再計算には同梱の8市町の集計、[東京・福岡の確認表](regional-surveys.csv)、[静岡県の図郭照合表](virtual-mesh.csv)などを使う。一次調査とPLATEAUの掲載名が変わった場合は、変更点を点検できるように処理が停止する。

```powershell
python -m pip install -r requirements-inventory.txt
New-Item -ItemType Directory -Force -Path work/national | Out-Null
Invoke-WebRequest -Uri 'https://www.mlit.go.jp/toshi/tosiko/content/001756762.xls' -OutFile work/national/001756762.xls
Invoke-WebRequest -Uri 'https://maps.gsi.go.jp/js/muni.js' -OutFile work/national/muni.js
Invoke-WebRequest -Uri 'https://www.mlit.go.jp/plateau/open-data/' -OutFile work/national/plateau.html
python src/municipalities.py
```

`work/check/` の `municipalities.csv` と `point-cloud-sources.csv` を `docs/` と比較する。8市町の集計を元から再現する場合は[香川県4市5町の建物用途現況](higashikagawa.md)を用意し、通常の `requirements.txt` を入れた環境で `python src/kagawa_screen.py data/kagawa.zip` を実行する。結果は `work/check/kagawa_candidates.csv` に出力する。
