# 自治体別の基礎調査資料を58市町で再確認

2027年1月2日。一次調査で資料を直接対応付けた170市区町村のうち14市町を再点検し、新たに44市町を[全国台帳](municipalities.csv)に加えた。この段階では配布案内や地域別の集計を含めて **214/1,374件**。この時点で建物ごとの外形を確認したのは18市町。続く[47市町村の点検](archive-review.md)で会津若松市を加えて[19市町](building-polygon-inventory.csv)になった。その後、[東京・福岡の69件](regional-surveys.md)を追加し、資料が未調査の市区町村は1,160件から1,091件に減った。すべての建物が収録されているかは別途確認が必要。

[58市町の根拠とURL](survey-followup.csv) ・ [図層と階数表の照合](survey-table-checks.csv) ・ [入力ファイルの版](survey-inputs.csv)

| 範囲 | 点検 | 新規 | 分かったこと |
| --- | ---: | ---: | --- |
| 静岡県 | 32 | 31 | 県の[静岡市分](https://opendata.pref.shizuoka.jp/dataset/9920.html)などの注1では、建物利用調査について各市町に確認するよう案内している。[島田市](https://opendata.pref.shizuoka.jp/dataset/11874.html)は別配布の建物外形を優先 |
| 大分県 | 16 | 8 | 17件のGIS配布を確認。15市町で階数は小地域別。由布市は挾間町と湯布院町の2資料。[佐伯市](https://data.bodik.jp/dataset/440001_city_plan_442054)のZIPは国勢調査小地域図2層で階数図層は未確認 |
| 神奈川県 | 3 | 1 | [横須賀市](https://data.bodik.jp/dataset/142018_00_22_toshikeikaku_11kisochousa)、[厚木市](https://data.bodik.jp/dataset/142123_p_46573)、[真鶴町](https://data.bodik.jp/dataset/143839_toshikeikakukisotyousa)の2020年度図11は小ゾーン別の棟数 |
| 長野県・福岡県 | 2 | 1 | [茅野市](https://data.bodik.jp/dataset/202142_r3tohsikeikakukmz)と[宗像市](https://www.city.munakata.lg.jp/kiji0037569/index.html)で外形と階数を確認。[階数とモデル高さを比較](survey-transfer.md) |
| 大阪府 | 3 | 3 | [豊中市](https://data.bodik.jp/dataset/272035_toshikeikakukiso)、[枚方市](https://data.bodik.jp/dataset/270008_toshikeikaku_osaka-r7-hirakata)、[東大阪市](https://data.bodik.jp/dataset/270008_toshikeikaku_osaka-r7-higashiosaka)は配布先の案内を確認。棟別ファイルとリンク先の利用条件は未確認 |
| 埼玉県・愛知県 | 2 | 0 | [さいたま市](https://www.city.saitama.lg.jp/001/010/014/002/p097965.html)は建物高さ・階数の記載があるがZIP取得時に[配布先の休止案内](https://aigid.jp/2026/12/3563/)が返った。[津島市](https://www.city.tsushima.lg.jp/kurashi/sumaikenchiku/toshikeikaku/tokeiopendeta.html)はSHPの取得がHTTP 403。いずれも実データの確認を保留 |

## 階数表の単位を見分ける

- 大分県ではSHPがポリゴンでも、DBFのキーは `small_area`。地下階の有無と地上階数の組合せを表す16列と不明の1列があり、CSVには「小地域コード」がある。例として[大分市](https://data.bodik.jp/dataset/440001_city_plan_442011)の688行、[竹田市](https://data.bodik.jp/dataset/440001_city_plan_442089)の68行、[豊後大野市](https://data.bodik.jp/dataset/440001_city_plan_442127)の132行は地域別集計。地区の代表的な階数を各建物に付けない。
- 形状と階数表の数が違う場合がある。杵築市ではDBFが137件、地域コードのあるCSVが22行。両者を行番号で結合しない。CSVは英語の第2見出し等を除き有効な小地域コードのある行を数えた。非掲載・秘匿の理由は推定していない。
- 神奈川県の3市町は `ZCODE` 等を検査した。横須賀市508行で506コード、厚木市451行で445コード、真鶴町37行で37コード。地域コード数と建物数を分けて扱う。

## 検証と出典

[配布ファイルの検査](../src/survey_tables.py)は国・県・市町のリンク集と別に、固定したZIP・CSVの中身を確認する。[入力一覧](survey-inputs.csv)には今回使用した大分県・神奈川県の36ファイル、宗像市・茅野市の9ファイル、[国土地理院の測量関連資料](airborne-records.md)46ファイルの配布URL、バイト数、SHA-256を記録。公開内容が更新された場合は版を確認するまで停止する。

```powershell
python src/survey_tables.py --fetch
python src/municipalities.py
```

初回は通常の `requirements.txt` と台帳用の `requirements-inventory.txt`、[原表の準備](national-inventory.md)が必要。最初のコマンドは大分・神奈川の約60MBのみを取得し、結果は `work/check/survey-table-checks.csv` に出力する。2番目は手作業で確認した58市町の資料一覧と一次調査、建物外形の確認表を突き合わせる。Excel原本はそのまま残した。

資料は各リンク先の表示を参照。大分県、横須賀市、厚木市、真鶴町、茅野市の[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.ja)の配布データを加工して集計。静岡県の各資料、BODIKの目録、リンク先の別資料はそれぞれ条件を確認する。
