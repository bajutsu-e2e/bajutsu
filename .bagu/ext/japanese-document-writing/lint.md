このリポジトリの検証は textlint である。設定は
[`tools/textlint/.textlintrc.json`](../../../tools/textlint/.textlintrc.json) にあり、
`textlint-rule-preset-ja-technical-writing` を含む日本語向けのルールを有効にしている。
`sentence-length` は1文がおよそ100字を超えると指摘し、`max-ten` は読点が4つ以上の文を指摘する。
`no-doubled-joshi` は同じ助詞の重複を指摘する。実行方法は
`english-document-writing` の textlint の節と同じである。
