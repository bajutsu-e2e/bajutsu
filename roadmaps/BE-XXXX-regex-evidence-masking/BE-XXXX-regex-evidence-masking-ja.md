[English](BE-XXXX-regex-evidence-masking.md) · **日本語**

# BE-XXXX — 利用者が定義した正規表現で証跡をマスクする

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-XXXX](BE-XXXX-regex-evidence-masking-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **承認済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| トピック | Security hardening |
| 関連 | [BE-0032](../BE-0032-secret-variables/BE-0032-secret-variables-ja.md), [BE-0110](../BE-0110-evidence-store-uri/BE-0110-evidence-store-uri-ja.md), [BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction-ja.md), [BE-0151](../BE-0151-screenshot-secret-capture-warning/BE-0151-screenshot-secret-capture-warning-ja.md), [BE-0153](../BE-0153-encode-aware-secret-redaction/BE-0153-encode-aware-secret-redaction-ja.md), [BE-0171](../BE-0171-element-scoped-visual-assertions/BE-0171-element-scoped-visual-assertions-ja.md), [BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary-ja.md), [BE-0428](../BE-0428-multi-target-scenario-execution/BE-0428-multi-target-scenario-execution-ja.md), [BE-0504](../BE-0504-pr-evidence-comment-action/BE-0504-pr-evidence-comment-action-ja.md) |
<!-- /BE-METADATA -->

## はじめに

Bajutsu は、秘密の名前、値、資格情報としての形が分かっていれば、それを証跡からマスクします。
一方で、形そのものが識別子になる個人情報は、マスクできません。メールアドレス、電話番号、会員番号が
その例です。本項目は `redact.patterns` というリストを加えます。各エントリは、名前を付けた正規表現と、
置き換えの文字列です。run ディレクトリの書き込み口が、書き出すテキストにすべてのエントリを適用します。
run の manifest には、エントリごとに何回一致したかだけを残し、一致した文字列は残しません。

規則には RE2 の意味論を使います。RE2 は入力の長さに比例した時間で照合します。そのため規則が run の
所要時間を予測不能にすることはなく、規則は決定的なまま、判定の経路にも入りません。

## 動機

ステージング環境のデータには、本物に似た氏名、メールアドレス、電話番号が入っていることが多くあります。
その値は、複数の証跡に平文で残ります。`network.json` の本文、`elements.json` のラベル、失敗した
ステップの `reason`、フックのログです。証跡は CI のマシンの外にも出ていきます。証跡の保存先
（[BE-0110](../BE-0110-evidence-store-uri/BE-0110-evidence-store-uri-ja.md)）、PR のコメント
（[BE-0504](../BE-0504-pr-evidence-comment-action/BE-0504-pr-evidence-comment-action-ja.md)）、
export した `.zip` です。個人情報を社外に出す前にマスクすることを規程で求める組織には、今の
Bajutsu でその規程を満たす手段がありません。

既存の仕組みは、どれも事前に分かっているものを手がかりにします。`redact.fields` は JSON のキー名を
指定するので、自由記述のチャット本文やエラーメッセージに入ったアドレスには届きません。
`${secrets.*}`（[BE-0032](../BE-0032-secret-variables/BE-0032-secret-variables-ja.md)）は、run に
教えた値だけをマスクします。資格情報の形の最終防御（[BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary-ja.md)）は、
決まった種類のトークンだけを対象にします。この 3 つは、いずれも「メールアドレスの形をしたもの
すべて」を表現できません。export の後で証跡を加工しても解決しません。その時点で、run ディレクトリも
保存先も PR のコメントも、すでに平文を持っているからです。

**出荷後に確かめられること。** メールアドレスの規則を書いた config で、シナリオを 1 本実行します。
既知のアドレスを run ディレクトリから検索すると、`network.json`、`elements.json`、`report.html`、
フックのログのどこにも見つかりません。検索の対象から、`scenario.yaml` と不透明なメディア
（スクリーンショット、動画）は除きます。`manifest.json` には、メールアドレスの規則が一致した回数が
出ます。その値は 0 より大きくなります。

## 詳細設計

### 規則の形

```yaml
evidence:
  redact:
    patterns:
      - name: email
        regex: '[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}'
        replace: '[masked:email]'
      - name: phone
        regex: '0\d{1,4}-\d{1,4}-\d{3,4}'
```

- `name` は、エラーと manifest で規則を識別する名前です。統合後のリスト内で一意にします。
- `regex` は RE2 の式です。処理はすべての入力を `\n` で分割し、1 行ずつ照合します。そのため、
  規則が行をまたぐことはありません。
- `replace` は文字列そのものです。省略時は `[masked:<name>]` になります。グループ参照は展開しません。
  テンプレートを許すと、一致した文字列をそのまま書き戻せてしまうからです。
- `patterns` は、config の層をまたいで名前をキーに統合します。target のエントリは、同じ名前の
  `defaults` のエントリを置き換えます。`_merge_interrupts` から借りるのは、この同名の置き換えだけです。
  空の上書きでリストを消す挙動は借りません。ほかの `redact` のリストは単純な文字列の和集合です
  （`bajutsu/common/config/schema/_merge.py` の `_UNION_LISTS`）。そのため `patterns` を
  `_UNION_LISTS` に加えるだけでは済みません。それらは `_NO_NULL` でも守られているので、target は
  追加できても消せません。target の `patterns` が空や null でも、継承した規則は消えません。
  `("evidence", "redact", "patterns")` を `_NO_NULL` に加えます。
- run レベルの成果物は、target をまたぐ和集合 `_union_redact`（[BE-0428](../BE-0428-multi-target-scenario-execution/BE-0428-multi-target-scenario-execution-ja.md)、
  `bajutsu/common/runner/pipeline.py`）を使います。2 つの target が同じ名前で異なる正規表現を
  宣言した場合、デバイスの操作の前に run は失敗し、両方の target 名を示します。
- シナリオ単位の `patterns` は対象外です。シナリオの `redact` は、現状どの `Redactor` にも届きません。
  そのため、統合の対象は config だけです。
- 規則は利用者が明示的に有効にするものです。Bajutsu はデフォルトのパターンを同梱しません。デフォルトのメール規則は、
  デバッグに必要なアドレスまで書き換えます。国ごとに違う電話番号の規則を既定にすると、ほかの地域では
  誤りになります。代わりに、そのままコピーして使える例を、クックブックに載せます。

### ロード時の検証と線形時間

config のローダは、各規則をコンパイルします。式が不正なら、規則の名前を示してロードを失敗させます。
RE2 が線形時間で照合できない構文、つまり後方参照と先読み、後読みも拒否します。Python の `re` には
照合のタイムアウトがなく、`(a+)+$` のようなパターンは、悪意のある文字列で書き込み口を止めかねません。
RE2 でコンパイルすれば、この問題を run の最中ではなくロード時に閉じられます。空文字列に一致する式も
拒否します。文字と文字の間すべてに置き換えを挿入してしまうからです。ただし、この検査が見つけられるのは
空文字列に一致する式だけです。置換の処理は、実行時に長さ 0 の一致（たとえば `\b`）も飛ばします。
実際の保証は、この実行時の処理が与えます。

依存を増やすかどうかは、単位 1 で確定させる判断です。CI と対応する開発機の各プラットフォームに、
`google-re2` の wheel があることを確かめます。代替案は後の節に記します。

### 規則を適用する場所

規則は、run ディレクトリの書き込み口（[BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary-ja.md)）の
内側で動くので、run の redactor をすでに持つ書き手は、自分で呼ぶ必要がありません。
`scenario.yaml`、`manifest.json`、`junit.xml`、`report.html`、`ctrf.json` の書き手は、
`bajutsu/common/runner/pipeline.py` で
`RunArtifactWriter(run_dir, Redactor(None, values=secret_values))` として作られます。
`write_report` の既定値（`bajutsu/common/report/html.py`）は `Redactor(None)` です。
`pipeline.py` の `result_redactor` は、ステップの `reason` と `detail` を持つ `<sid>/result.json` を
書きます。これらの箇所には、単位 3 のとおり規則を渡す必要があります。書き込み口の 3 つの経路には、
それぞれ成果物の妥当性を保てる位置でパターンの処理を加えます。

`report.html` と `junit.xml` は、現状は描画済みのテキストとして `write_text` から書き込み口に届きます。
そのため、この 2 つには `html_report` と `junit_xml` が描画する前の入力（結果、定義、ソース）に
パターンの処理を適用します。自由記述の経路のパターン処理は、`scenario.yaml` と同じくこの 2 つの名前を
飛ばします。

- **構造を持つ成果物**（`network.json`、`elements.json`、`appTrace.json`、screen map、変数の記録、
  `report.html` と `junit.xml` の描画への入力）。シリアライズやテンプレートへの埋め込みの前に、各文字列の葉に規則を
  適用します。正規表現は周囲の引用符、括弧、マークアップを見ないので、規則が文書を壊すことは
  ありません。`replace` は Jinja がエスケープするので、規則がマークアップやインラインのスクリプトに
  一致することもありません。ヘッダの値、本文、要素のラベルと値、ステップの `reason` と `detail` は、
  いずれも文字列の葉です。`appTrace.json` は JSON 文書ですが、現状は自由記述の経路で処理されています。
  単位 3 で、この構造を持つ経路に切り替えます。
- **自由記述の成果物**（フックのログ、デバイスのログ）。資格情報の形の最終防御と同じ位置で、テキストに
  規則を適用します。現状、run ディレクトリの書き手に 1 行ずつストリームで書くものはありません。
  フックのログは `write_text` で丸ごとコピーし、デバイスのログは `reserve` と `scrub_reserved` で丸ごと
  処理します。そのため、処理は入力を `\n` で分割し、文字列の葉と同じく 1 行ずつ照合します。そうしないと、
  RE2 の `\s` や否定文字クラスが改行に一致してしまいます。
- **不透明なバイト列**（スクリーンショット、動画）。規則は適用されません。この限界は、暗黙にせず
  明記します（[BE-0151](../BE-0151-screenshot-secret-capture-warning/BE-0151-screenshot-secret-capture-warning-ja.md)と同じ扱いです）。
  画素は、セレクタによるマスク（[BE-0171](../BE-0171-element-scoped-visual-assertions/BE-0171-element-scoped-visual-assertions-ja.md)）が
  受け持ちます。

`scenario.yaml` のスナップショットは対象から外します。これは作者が自分でチェックインした入力の
記録です。ここを置き換えると、スナップショットが実際に走ったものを再現しなくなります。この除外は、
後の「保証しないこと」に残る事項として明記します。

### 件数は残し、値は残さない

run は `Redactor` のインスタンスを多く作ります。run 本体のもの、lease ごとのもの、フックの書き手、
レポートの書き手、シナリオごとのファイル書き込み口、`with_values` の複製です。そのため、run 単位の
カウンタオブジェクトを 1 つ、run ごとに 1 回だけ作り、ロックで守ります。これを run が作るすべての
`Redactor` に渡します。`with_values` の浅いコピーも、同じカウンタを共有します。カウンタは、規則ごとに
件数を 1 つ持ちます。

`manifest.json` には `redactionRules` というオブジェクトを加え、規則名から件数への対応を記録します。
現状の `write_report` は、`manifest.json` を最初に書き、続けて `report.html`、`junit.xml`、
`ctrf.json` を書きます。これからは、manifest を `report.html`、`junit.xml`、`ctrf.json` の後に最後に
書きます。本体を先にマスクし、その後で最終的な件数から `redactionRules` を差し込みます。これにより、
件数は manifest 自身を含むすべての成果物を数えます。
manifest に、一致した文字列、位置、それを含んでいた成果物は記録しません。
一度も一致しなかった規則も `0` で載せます。これにより「規則は動いたが何も見つからなかった」と
「規則がそもそも読み込まれていない」を区別できます。清浄なはずの run で件数が 0 でなければ、
規則が広すぎないか、想定外のデータが証跡に入っていないかを確かめる合図にもなります。

### エンコードされた形

規則は、成果物に書かれたとおりのテキストに照合します。JSON としてデコードした後の文字列が対象です。
一致の URL エンコード形、HTML エンコード形、base64 形は試しません。`${secrets.*}` の値を扱う
[BE-0153](../BE-0153-encode-aware-secret-redaction/BE-0153-encode-aware-secret-redaction-ja.md)とは
扱いが違います。秘密の値は 1 つに決まるので、エンコード形を列挙できます。正規表現の一致は無限に
ありえます。すべての文字列をデコードして照合し、置き換えを再エンコードすると、規則が触れていない
バイトまで変わってしまいます。そのため、リクエスト URL の `a%40example.com` のようなアドレスは残ります。
URL に含まれるメールアドレスのクックブックの例では、この残る事項を明記し、パーセントエンコード形に
合わせた 2 つ目の規則を示します。

### 保証しないこと

- **画素。** スクリーンショットと動画には、画面に映ったものがそのまま残ります。
- **誰も規則を書いていない形。** 規則に含めなかった形式は、そのまま通ります。
- **エンコードされた一致。** 上の節のとおりです。
- **シナリオのスナップショット。** 作者自身のシナリオ原本に書いたリテラルは、`scenario.yaml` に残ります。
- **マスクのしすぎ。** 広すぎる規則は、デバッグに必要な文字まで隠します。意図より頻繁に一致している
  ことは、manifest の件数で分かります。

### 守られる主要原則

1. **判定の経路に LLM を置かない。** 規則は、モデル呼び出しを伴わない正規表現です。証跡に何が
   書かれるかに影響するだけで、ステップや run の合否には影響しません。
2. **決定性を優先する。** RE2 は入力に比例した時間で照合するので、規則が待機、再試行、
   上限のないコストを加えることはありません。
3. **アプリに依存しない。** 規則は config に書きます。ドライバや runner のコードが、メールアドレスや
   特定の国の電話番号の形を知ることはありません。

### 作業分解（`MECE`）

1. **規則のモデルとロード時の検証。** `RedactPattern` と `Redact.patterns`、RE2 への依存（対応する
   各プラットフォームの wheel を確認した上で）、名前の重複と空一致の拒否、名前をキーにした統合を
   加えます。統合では、target のエントリが同じ名前の `defaults` のエントリを置き換えます。
   `_merge_interrupts` から借りるのはこの置き換えだけで、空でリストを消す挙動は借りません。
   `patterns` は `_UNION_LISTS` に入れず、`("evidence", "redact", "patterns")` を `_NO_NULL` に
   加えます。これで、target の `patterns` が空や null でも、継承した規則は消えません。
   `_union_redact` が同じ名前の異なる正規表現に出会ったときは、
   デバイスの操作の前に、両方の target 名を示して run を失敗させます。シナリオ単位の
   `patterns` は対象外のままです。
2. **`Redactor` のパターン処理。** 文字列の葉と自由記述のテキスト向けの入口、`\n` で分割して
   1 行ずつ照合する処理、長さ 0 の一致を飛ばす処理、そして、`with_values` の複製を含むすべての
   `Redactor` が共有する、run 単位でロックで守ったカウンタオブジェクトを加えます。
3. **書き込み口と manifest の接続。** 書き込み口の構造を持つ経路とテキストの経路に処理を適用し、
   スナップショットを除外し、`report.html` と `junit.xml` の描画への入力には描画の前に処理を適用して、
   自由記述の経路のパターン処理は、描画された出力には当てません。また、`appTrace.json` を構造を持つ経路に切り替えます。run の成果物を書く
   `Redactor(None, …)` の生成箇所には、run の `patterns` の和集合だけを持つ `Redact` を渡します。
   `fields`、`labels`、`headers` は渡しません。`_union_redact(...)` の設定全体を渡すと、エントリ自身の
   スキーマのキーまでマスクしてしまうからです
   （[BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary-ja.md)。
   `pipeline.py` の `result_redactor` のコメントを参照）。対象の箇所は、`pipeline.py` の
   `write_report` の経路、`report/html.py` の既定値、`<sid>/result.json` を書く `result_redactor` です。
   共有カウンタは run ごとに 1 回作って、すべての `Redactor` に渡します。`manifest.json` は
   `report.html`、`junit.xml`、`ctrf.json` の後に最後に書きます。本体を先にマスクし、その後で
   最終的な件数から `redactionRules` を差し込みます。
4. **端から端までの証明。** `scenario.yaml` と不透明なメディア（スクリーンショット、動画）を除く、
   run ディレクトリのすべての成果物に 1 つのアドレスを仕込み、run ディレクトリを
   検索するテストを加えます。処理を外してテストが失敗することも確かめ、マスクしていない run でも
   通るテストにならないようにします。
5. **ドキュメント。** `docs/evidence.md`、`docs/configuration.md`、クックブックの例と、それぞれの
   `docs/ja/` の対訳、`docs/architecture.md` のモジュール一覧を更新します。

## 検討した代替案

- **`redact.fields` に JSON のキーを並べる。** 自由記述のテキストと、キーを作者が決められない
  データには届きません。
- **値ごとに `${secrets.*}` へ宣言する。** run の前に分かっている値には使えます。アプリが生成する値は
  扱えません。
- **export の後で証跡を加工する。** run ディレクトリ、証跡の保存先、PR のコメントが、すでに平文を
  持っています。本項目が取り除く露出は残ります。
- **Python の `re` に構文の制限かタイムアウトを付ける。** `re` にはタイムアウトがありません。
  非公開のパーサに基づく構文の許可リストは、Python のバージョンが変わると壊れます。RE2 なら保証を
  直接得られます。その代償はネイティブ依存が 1 つ増えることで、単位 1 で確認します。
- **メールと電話の規則を既定で有効にした同梱。** 規則は、あるチームにはマスクのしすぎになり、
  ほかの地域では足りなくなります。クックブックの例なら、驚きを生まずに同じ利点を得られます。
- **シナリオのスナップショットもマスクする。** スナップショットが、実際に走ったものを再現しなくなります。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [ ] 規則のモデルとロード時の検証
- [ ] `Redactor` のパターン処理
- [ ] 書き込み口と manifest の接続
- [ ] 端から端までの証明
- [ ] ドキュメント

## 参考

- [BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary-ja.md)：本項目が拡張する、run ディレクトリの書き込み口と資格情報の形の最終防御。
- [BE-0153](../BE-0153-encode-aware-secret-redaction/BE-0153-encode-aware-secret-redaction-ja.md)：既知の秘密の値を、エンコード形も含めてマスクする仕組み。
- [BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction-ja.md)：ヘッダの既定マスク。明示的な解除という前例。
- [BE-0171](../BE-0171-element-scoped-visual-assertions/BE-0171-element-scoped-visual-assertions-ja.md)：画素向けのセレクタによるマスク。
- [BE-0110](../BE-0110-evidence-store-uri/BE-0110-evidence-store-uri-ja.md)と[BE-0504](../BE-0504-pr-evidence-comment-action/BE-0504-pr-evidence-comment-action-ja.md)：証跡が CI のマシンの外へ出る経路。
