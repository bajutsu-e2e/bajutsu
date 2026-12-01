[English](BE-0539-regex-evidence-masking.md) · **日本語**

# BE-0539 — 利用者が定義した正規表現で証跡をマスクする

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0539](BE-0539-regex-evidence-masking-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0539") |
| 実装 PR | [#2702](https://github.com/bajutsu-e2e/bajutsu/pull/2702) |
| トピック | Security hardening |
| 関連 | [BE-0032](../BE-0032-secret-variables/BE-0032-secret-variables-ja.md), [BE-0110](../BE-0110-evidence-store-uri/BE-0110-evidence-store-uri-ja.md), [BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction-ja.md), [BE-0151](../BE-0151-screenshot-secret-capture-warning/BE-0151-screenshot-secret-capture-warning-ja.md), [BE-0153](../BE-0153-encode-aware-secret-redaction/BE-0153-encode-aware-secret-redaction-ja.md), [BE-0171](../BE-0171-element-scoped-visual-assertions/BE-0171-element-scoped-visual-assertions-ja.md), [BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary-ja.md), [BE-0428](../BE-0428-multi-target-scenario-execution/BE-0428-multi-target-scenario-execution-ja.md), [BE-0504](../BE-0504-pr-evidence-comment-action/BE-0504-pr-evidence-comment-action-ja.md) |
<!-- /BE-METADATA -->

## はじめに

Bajutsu は、名前、値、資格情報としての形がわかる秘密を、証跡からマスクします。一方で、形そのものが識別子に
なる個人情報はマスクできません。メールアドレス、電話番号、会員番号がその例です。

本項目は `redact.patterns` というリストを加えます。各エントリは、名前、正規表現、置き換えの文字列を持ちます。
run ディレクトリの書き込み口は、書き出すテキストにすべてのエントリを適用します。run の manifest には、
エントリごとの一致回数を残し、一致した文字列は残しません。

規則には RE2 の意味論を使います。RE2 は入力の長さに比例した時間で照合します。そのため、規則が run の所要時間を
予測できないものにすることはありません。規則は決定的なままで、判定の経路にも入りません。

## 動機

ステージング環境のデータには、本物に似た氏名、メールアドレス、電話番号がよく入っています。その値は、次の
証跡に平文で残ります。

- `network.json` の本文
- `elements.json` のラベル
- 失敗したステップの `reason`
- フックのログ

証跡は、継続的インテグレーション（CI）を実行するマシンの外にも出ていきます。行き先は次の 3 つです。

- 証跡の保存先（[BE-0110](../BE-0110-evidence-store-uri/BE-0110-evidence-store-uri-ja.md)）
- PR のコメント（[BE-0504](../BE-0504-pr-evidence-comment-action/BE-0504-pr-evidence-comment-action-ja.md)）
- export した `.zip`

組織によっては、個人情報を社外へ出す前のマスクを規程で求めます。そうした組織は、現状の Bajutsu では証跡についてその規程を満たせません。

既存の仕組みは、どれも事前にわかっているものを手がかりにします。いずれも「メールアドレスの形をしたもの
すべて」を表現できません。

| 仕組み | 手がかり | 届かない対象 |
|---|---|---|
| `redact.fields` | JSON のキー名 | 自由記述のチャット本文やエラーメッセージに入ったアドレス |
| `${secrets.*}`（[BE-0032](../BE-0032-secret-variables/BE-0032-secret-variables-ja.md)） | run に教えた値 | 教えていない値 |
| 資格情報の形の最終防御（[BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary-ja.md)） | 決まった種類のトークン | ほかのすべての形 |

export の後で証跡を加工しても解決しません。その時点で、run ディレクトリ、保存先、PR のコメントが、すでに
平文を持っているからです。

**出荷後に確かめられること。** メールアドレスの規則を書いた config で、シナリオを 1 本実行します。次に、
既知のアドレスを run ディレクトリから検索します。次のファイルのどこにも、アドレスは見つかりません。

- `network.json` と `elements.json`
- `report.html`
- フックのログ

検索の対象から、`scenario.yaml` と不透明なメディア（スクリーンショット、動画）は除きます。「保証しないこと」の
ほかの限界も当てはまります。`manifest.json` には、
メールアドレスの規則の一致回数が出ます。その値は 0 より大きくなります。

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

各エントリのキーは次の 3 つです。

| キー | 内容 |
|---|---|
| `name` | エラーと manifest で規則を識別する名前です。統合後のリスト内で一意にします。 |
| `regex` | RE2 の式です。処理は入力を `\n` で分割して 1 行ずつ照合するので、規則が行をまたぐことはありません。 |
| `replace` | 文字列そのもので、省略時は `[masked:<name>]` です。グループ参照は展開しません。展開を許すと、一致した文字列を書き戻せるからです。 |

`patterns` は、config の層をまたいで名前をキーに統合します。target は、`regex` と `replace` が同じ場合に限り、
`defaults` と同じ名前を使えます。同じ定義のエントリは 1 つにまとめます。定義が異なる場合は、規則の名前を示して
ロードを失敗させます。そのため、ほかの `redact` のリストと同じく、target は規則を追加できても、チーム全体の
規則を弱められません。

ほかの `redact` のリストは、単純な文字列の和集合です。`bajutsu/common/config/schema/_merge.py` の
`_UNION_LISTS` に並んでいます。`patterns` を `_UNION_LISTS` へ加えるだけでは、名前をキーとする統合は
実現しません。

`_UNION_LISTS` のリストは `_NO_NULL` でも守られているので、target は追加できても消せません。`patterns` にも
同じ保護を与えます。

| target の `patterns` | 結果 |
|---|---|
| 空のリスト | 継承した規則がそのまま残ります。 |
| null | ロードが失敗します。 |

null でロードが失敗するのは、`("evidence", "redact", "patterns")` を `_NO_NULL` に加えるためです。統合の処理は、
このパスの null に対して継承した規則を返さず、エラーを送出します。

run レベルの成果物は、target をまたぐ和集合 `_union_redact`
（[BE-0428](../BE-0428-multi-target-scenario-execution/BE-0428-multi-target-scenario-execution-ja.md)、
`bajutsu/common/runner/pipeline.py`）を使います。2 つの target が、同じ名前で異なる `regex` か `replace` を宣言したとします。
その場合、run はデバイスを操作する前に失敗し、両方の target 名を示します。

`FileSink` が書く lease ごとの証跡（`elements.json` やデバイスのログなど）は、その lease の target の
config を使います。ある target が宣言した規則は、ほかの target の lease には届きません。

シナリオ単位の `patterns` は対象外です。シナリオの `redact` は、現状どの `Redactor` にも届きません。そのため、
統合の対象は config だけです。`Scenario.redact` は同じ `Redact` モデルを使います。新しいフィールドは、
シナリオでも検証を通るのに何もマスクしません。そこで、シナリオのローダは `redact.patterns` を、ファイル名を
示すエラーで拒否します。

規則は、利用者が明示的に有効にするものです。Bajutsu はデフォルトのパターンを同梱しません。デフォルトの
メール規則は、デバッグに必要なアドレスまで書き換えます。国ごとに違う電話番号の規則をデフォルトにすると、
ほかの地域では誤りになります。代わりに、そのままコピーして使える例をクックブックに載せます。

### ロード時の検証と線形時間

config のローダは、各規則をコンパイルします。式が不正なら、規則の名前を示してロードを失敗させます。RE2 が
線形時間で照合できない構文も拒否します。後方参照、先読み、後読みが該当します。

Python の `re` には、照合のタイムアウトがありません。`(a+)+$` のようなパターンは、悪意のある文字列で
書き込み口を止める可能性があります。RE2 でコンパイルすれば、この問題を run の最中ではなくロード時に
閉じられます。

空文字列に一致する式も拒否します。文字と文字の間すべてに置き換えを挿入してしまうからです。ただし、
ロード時の検査でわかるのは、式そのものが空文字列に一致する場合だけです。`\b` のように位置によって生じる
長さ 0 の一致は、ロード時には判別できません。そのため置換の処理は、実行時にも長さ 0 の一致を飛ばします。
実際の保証は、この実行時の処理が与えます。

依存を増やすかどうかは、単位 1 で確定させます。CI と対応する開発機の各プラットフォームに、`google-re2` の
wheel があることを確かめます。代替案は「検討した代替案」に記します。

### 規則を適用する場所

規則は、run ディレクトリの書き込み口
（[BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary-ja.md)）の内側で
動きます。run の redactor をすでに持つ書き手は、自分で呼ぶ必要がありません。`pipeline.py` の次の 2 か所の
生成箇所は、現状は規則を持ちません。

| 生成箇所 | 現状の生成内容 | 書き出すもの |
|---|---|---|
| `bajutsu/common/runner/pipeline.py` | `RunArtifactWriter(run_dir, Redactor(None, values=secret_values))` | run レベルの成果物 |
| `pipeline.py` の `result_redactor` | 規則を持たない `Redactor` | `<sid>/result.json`（ステップの `reason` と `detail`） |

run レベルの成果物とは、`scenario.yaml`、`manifest.json`、`junit.xml`、`report.html`、`ctrf.json` です。
単位 3 で、この 2 か所に規則を渡します。書き込み口の各経路には、成果物の妥当性を保てる位置でパターンの
処理を加えます。

`bajutsu/common/report/html.py` の `write_report` のフォールバックも `Redactor(None)` を作ります。この
フォールバックを使うのはオフラインの再描画（`rebake`）で、再描画は config を持ちません。再描画が読む保存済みの
manifest は、文字列の葉がマスク済みです。一方で、再描画は処理の対象外である `scenario.yaml` も読みます。
この限界は「保証しないこと」に挙げます。

`report.html` と `junit.xml` は、現状は描画済みのテキストとして `write_text` から書き込み口に届きます。
そのため、`html_report` と `junit_xml` が描画する前の、すべての入力に処理を適用します。対象は次の入力です。

- 結果、定義、ソース、ソースのファイル名
- `description` と `source_name`
- 対象外（not-applicable）の各レコードの文字列（`reason` を含む）
- run の provenance から導く通知、フックのフェーズ、ビルドの識別行

自由記述の経路のパターン処理は、`scenario.yaml` と同じく `report.html`、`junit.xml` を飛ばします。crawl が書く
再現シナリオ（`crashes/*.yaml` と `flows/*.yaml`）も飛ばします。再現シナリオも `write_text` で書き込み口に
届きます。入力した値やラベルをマスクすると、再現シナリオが crawl の操作を再生できなくなります。

crawl の `screenmap.html` も `report.html` と同じ扱いです。描画への入力に処理を適用し、画面の
フィンガープリントは飛ばします。フィンガープリントをマスクすると、ページから `screens/<fingerprint>.png` への
参照が切れます。

**構造を持つ成果物。** 対象は次のとおりです。

- `network.json`、`elements.json`、`appTrace.json`
- screen map と変数の記録
- `report.html` と `junit.xml` の描画への入力

シリアライズやテンプレートへの埋め込みの前に、各文字列の葉に規則を適用します。正規表現は周囲の引用符、
括弧、マークアップを見ないので、規則が成果物を壊すことはありません。ただし、JSON のリクエスト本文のように、葉がそれ自体で文書を持つことが
あります。本文の引用符をまたぐ規則は、本文をパースできない状態にします。そのため、クックブックの例は `"`、
`&`、`=` を一致の対象から外します。`replace` は Jinja がエスケープします。
そのため、規則がマークアップやインラインのスクリプトに一致することもありません。ヘッダの値、本文、
要素のラベルと値は、いずれも文字列の葉です。ステップの `reason` と `detail` も同様です。

パターンの処理は、各入力に対して最後に動かします。秘密の値の処理と資格情報の形の最終防御を、先にその入力へ
適用します。規則がトークンの一部を先に書き換えると、トークンの形が崩れます。その場合、最終防御はそのトークンを
見つけられず、残りの文字が成果物に残ります。文字列の葉では、葉そのものに最終防御を適用します。書き込み口の
最終防御がシリアライズ後のテキストを見る時点では、間に合わないからです。

パターンの処理は、run を探す、突き合わせる、再生するために Bajutsu が読み戻す文字列を飛ばします。対象は次の
とおりです。

- すべての JSON のキー
- run ID、ステップ ID、成果物の名前とパス
- デバイス名、target 名、ハッシュ、座標
- 状態、種別、タイムスタンプ、バージョン、ビルド番号
- run の履歴のラベル、ビジュアルのベースライン名
- crawl の画面のフィンガープリント、要素の `traits`
- シナリオ名

シナリオ名は、オフラインの再描画と `serve` の履歴が値の一致で突き合わせます。
マスク済みの run を `serve` への取り込み、`approve`、`flakiness` が読めることは、ユニットテストで確かめます。

`mask_derived_text` も、成果物のパスとデバイス名は処理の対象から外しています。
飛ばさないと、`\b\d{8}\b` のような会員番号の規則が、`20261201-093000` のような
run ID を書き換えます。その run を `serve` に取り込むと、manifest が別の run を指すため、取り込みが失敗します。

現状の `redact_exchange` と `redact_elements` は、決まったフィールドだけを処理します。パターンの処理は、
通信記録と要素のすべての文字列の葉に届けます。ただし、要素の `identifier` と `traits` は飛ばします。通信記録の `path` は
対象で、現状の関数はこれを処理していません。`bajutsu coverage` は、`elements.json` の `identifier` から画面の
フィンガープリントを作り直します。識別子をマスクすると、訪れた画面が crawl の map と一致しなくなります。

`appTrace.json` は JSON 文書ですが、現状は自由記述の経路で処理されています。単位 3 で、構造を持つ経路に
切り替えます。`appTrace.json` は、書き込み口が確保したパスに、外部のレコーダが書き込みます。そのため、
`scrub_reserved` の構造版が書き込み口に必要です。構造版は、ファイルを読み戻してパースします。パースできない
ファイルは、マスクせずに出荷するのではなく、自由記述の経路で処理します。読み取れないファイルは、現状の
`scrub_reserved` の規則どおり成果物から外します。

`crawl --continue` と `--resume-src` は、crawl の screen map に記録した操作をデバイス上で再生します。
そのため、パターンの処理は、map の各操作の `target`、`label`、`value`、`fields` を飛ばします。マスクした
セレクタは、デバイス上で解決できません。`_replay_value` がダミーを導き直すのは、`[REDACTED]` の置き換え
文字列に限られます。map のそれ以外の文字列の葉には、画面のフィンガープリントを除いて処理を適用します。飛ばす欄にも、既存の `redact` の規則は
現状どおり適用します。

**自由記述の成果物。** 対象はフックのログとデバイスのログです。資格情報の形の最終防御と同じ位置で、テキストに
規則を適用します。現状、run ディレクトリに 1 行ずつストリームで書く処理はありません。フックのログは
`write_text` で丸ごとコピーします。デバイスのログは、`reserve` と `scrub_reserved` で丸ごと処理します。
そのため、処理は入力を `\n` で分割し、文字列の葉と同じく 1 行ずつ照合します。分割しないと、RE2 の `\s` や
否定文字クラスが改行に一致してしまいます。

`serve` のワーカーは、run ディレクトリに `console.log` も書きます。このファイルは run が出力した内容で、
ステップの `reason` も含みます。現状、その書き手は規則を持ちません。そこで run は、各行を組み立てる前に、
出力するアプリのテキストへパターンの処理を適用します。行全体には適用しません。`serve` は、`_RUN_ID_RE` で
最後の `PASS` または `FAIL` の行から run ID を読みます。Model Context Protocol (MCP) の `bajutsu_run` ツールは、同じ行から manifest の
パスを読みます。行全体に適用すると、`\b\d{8}\b` のような規則が、その中の run ID を書き換えます。

run ディレクトリの外にも、失敗したシナリオの `failure` の文字列を読む処理が 2 つあります。run 完了時の
webhook（[BE-0099](../BE-0099-webhook-run-notifications/BE-0099-webhook-run-notifications-ja.md)）は、
失敗の要約にこの文字列を載せて送ります。CI のジョブの中では、`github_actions.emit` がジョブのサマリの
ファイルに書き足します。run は、`notify.emit` と `github_actions.emit` が読む前に、この文字列にもパターンの
処理を適用します。

**不透明なバイト列。** スクリーンショットと動画には、規則を適用しません。この限界は、
[BE-0151](../BE-0151-screenshot-secret-capture-warning/BE-0151-screenshot-secret-capture-warning-ja.md)と
同じく明記します。画素は、セレクタによるマスク
（[BE-0171](../BE-0171-element-scoped-visual-assertions/BE-0171-element-scoped-visual-assertions-ja.md)）が
受け持ちます。

`scenario.yaml` のスナップショットは対象から外します。作者が自分でチェックインした入力の記録だからです。
置き換えると、スナップショットが実際に走ったものを再現しなくなります。この除外は「保証しないこと」にも
挙げます。

### AI の authoring 経路

規則は `Redact` に載るので、`Redactor(eff.redact)` を作る処理はすべて規則を受け取ります。AI の経路は、
`bajutsu/cli/_shared.py` の `_ai_redactor` でこれを作ります。規則がマスクするのは、モデルに送るテキストです。
書き出すステップの文字列は変えません。

マスクしたラベルを指すセレクタは、そのままではデバイス上で解決できません。そこで AI の経路は、異なる値ごとに
番号を付けた置き換え文字列（`[masked:email#1]` など）を使い、`replace` は使いません。置き換え文字列と実際の値の
対応表は、メモリに保持します。モデルが返したステップは、実行や書き出しの前に実際の値へ戻します。対応表は、
証跡へ書き出さず、モデルへの送信もしません。

`bajutsu/crawl/repro.py` の `_text` と `bajutsu/record/capture.py` の記録の処理は、ステップの文字列を
書き出します。どちらもパターンの処理を適用しません。書き出したシナリオは、人が書いたシナリオと同じく
実際の値を持ちます。これらの経路での一致は、manifest の件数に含めません。

### 件数は残し、値は残さない

run は、次のように多くの `Redactor` のインスタンスを作ります。

- run 本体のものと、lease ごとのもの
- フックの書き手と、レポートの書き手
- シナリオごとのファイル書き込み口
- `with_values` の複製

そこで、ロックで守ったカウンタオブジェクトを、run ごとに 1 つだけ作ります。作る場所は `bajutsu/run/cli.py` で、
フックのセッションが書き手を作る前です。カウンタは、run のために `Redactor` を作るすべての箇所に渡します。
lease ごとの `FileSink` を作る `device_pool` と、各実行経路がその箇所です。単一エンジンの経路は
`run_and_report` に入ります。`beforeRun` が失敗した run を報告する `_fail_before_scenarios` も、
`run_and_report` に入ります。残る 2 つの経路は、`run_matrix_and_report` と `report_run_matrix` に入ります。
`with_values` の浅いコピーも、同じカウンタを共有します。カウンタは、規則ごとに件数を 1 つ持ちます。

`manifest.json` には `redactionRules` というオブジェクトを加え、規則名から件数への対応を記録します。現状の
`write_report` は、`manifest.json` を最初に書き、続けて `report.html`、`junit.xml`、`ctrf.json` を書きます。
この最初の書き込みは残します。描画がエラーを送出した run にも、manifest が残るようにするためです。

最初の書き込みにも、その時点までの件数で `redactionRules` を含めます。描画が失敗した run の manifest でも、
読み込まれた規則がすべて載ります。書き込み口は、ほかの 3 ファイルの後で、最終的な件数を入れて manifest を
書き直します。書き直しにはマスク済みの本体を再利用するので、同じ一致を二重に数えません。
どちらの書き込みでも、`redactionRules` は本体をマスクした後に差し込みます。そのため、規則が件数を書き換える
ことはありません。件数は、run の書き込み口が
書くすべての成果物を、manifest 自身も含めて数えます。出力した内容での一致は数えません。

manifest に、一致した文字列、位置、それを含んでいた成果物は記録しません。一度も一致しなかった規則は `0` で
載せます。これにより「規則は動いたが何も見つからなかった」と「規則がそもそも読み込まれていない」を区別
できます。清浄なはずの run で件数が 0 でない場合は、確認の合図になります。規則が広すぎるか、想定外のデータが
証跡に入った可能性があります。

### エンコードされた形

規則は、成果物に書かれたとおりのテキストに照合します。照合の対象は、JSON としてデコードした後の文字列です。
一致のパーセントエンコード形、HTML エスケープ形、base64 形は試しません。`${secrets.*}` の値
（[BE-0153](../BE-0153-encode-aware-secret-redaction/BE-0153-encode-aware-secret-redaction-ja.md)）とは
扱いが違います。秘密の値は 1 つに決まるので、エンコード形を列挙できるからです。

正規表現の一致は、無限にありえます。すべての文字列をデコードして照合し、置き換えを再エンコードすると、
規則が触れていないバイトまで変わってしまいます。そのため、リクエストの Uniform Resource Locator（URL）に含まれる `a%40example.com` のようなアドレスは残ります。クックブックには、URL に含まれるメールアドレスの例を
載せます。この例では、残る事項を明記し、パーセントエンコード形に合わせた 2 つ目の規則を示します。

### 保証しないこと

| 対象 | 残るもの |
|---|---|
| 画素 | スクリーンショットと動画には、画面に映ったものがそのまま残ります。 |
| 規則のない形 | どの規則にも含まれない形式は、そのまま通ります。 |
| エンコードされた一致 | 「エンコードされた形」のとおりです。 |
| シナリオのスナップショット | 作者自身のシナリオ原本に書いたリテラルは、`scenario.yaml` に残ります。オフラインの再描画は、そのリテラルを新しい `report.html` に写します。 |
| 書き出すシナリオとモデルに送る画像 | 書き出すステップは実際の値を持ちます。モデルに送るスクリーンショットはマスクされません。 |
| triage の提案 | `triage` はマスク済みの証跡を読むので、提案には対応表で戻せない置き換え文字列が残ることがあります。 |
| crawl の操作 | screen map の操作は、`target`、`label`、`value`、`fields` に実際の値を持ちます。crawl の `crashes/*.yaml` と `flows/*.yaml` も、実際の値を持ちます。 |
| 要素の識別子 | `coverage` が読み戻すので、`identifier` は実際の値を持ちます。 |
| Bajutsu が読み戻す文字列 | 処理が飛ばす文字列は実際の値を持ちます。シナリオ名に含めたアドレスは、その例です。 |
| エンドポイントのカバレッジ | `bajutsu coverage --runs` は、保存した `network.json` に `request` のマッチャーを照合します。マスクした部分を指すマッチャーは、未観測と表示されます。 |
| マスクのしすぎ | 広すぎる規則は、デバッグに必要な文字まで隠します。意図より頻繁に一致する規則には、manifest の件数で気付けます。 |

### 守られる主要原則

| 原則 | 本項目での扱い |
|---|---|
| 判定の経路にLarge Language Model (LLM)を置かない | 規則は、モデル呼び出しを伴わない正規表現です。影響するのは証跡の内容で、ステップや run の合否には影響しません。 |
| 決定性を優先する | RE2 は入力に比例した時間で照合します。規則が待機、再試行、上限のないコストを加えることはありません。 |
| アプリに依存しない | 規則は config に書きます。ドライバや runner のコードが、メールアドレスや特定の国の電話番号の形を知ることはありません。 |

### 作業分解（`MECE`）

1. **規則のモデルとロード時の検証**
   - `RedactPattern` と `Redact.patterns` の追加
   - RE2 への依存の追加（対応する各プラットフォームの wheel を確認したうえで）
   - 名前の重複と空一致の拒否
   - 名前をキーにした統合の追加（同じ定義のエントリは 1 つに集約）
   - `defaults` と同じ名前で `regex` か `replace` が異なる場合は、規則の名前を示してロード失敗（テストで確認）
   - `patterns` は `_UNION_LISTS` に入れず、`("evidence", "redact", "patterns")` を `_NO_NULL` に追加
   - target の `patterns` が空なら継承した規則を維持し、null ならロード失敗
   - `_union_redact` で同名の規則の `regex` か `replace` が異なれば、デバイス操作の前に両方の target 名を示して失敗
   - シナリオの `redact.patterns` は、ロード時にエラーで拒否
2. **`Redactor` のパターン処理**
   - 文字列の葉と自由記述のテキスト向けの入口の追加
   - `\n` で分割した 1 行ずつの照合と、長さ 0 の一致の読み飛ばし
   - `with_values` の複製を含むすべての `Redactor` が共有する、ロック付きのカウンタの追加
   - `Redactor.active` の判定への `patterns` の追加
   - 追加の理由：現状の `redact_structure` は、`active` が偽なら入力をそのまま返すため
   - 通信記録の `path` を含む、すべての文字列の葉への適用（要素の `identifier` は除外）
   - `coverage --crawl` が訪れた画面と一致することのテスト
   - 同じ入力に対する、秘密の値の処理と資格情報の形の最終防御の後での、パターン処理の実行
   - 「規則を適用する場所」に挙げた、Bajutsu が読み戻す文字列の除外
   - `serve` への取り込み、`approve`、`flakiness` がマスク済みの run を読めることのテスト
3. **書き込み口と manifest の接続**
   - 書き込み口の構造を持つ経路とテキストの経路への適用と、スナップショットと crawl の再現シナリオの除外
   - 「規則を適用する場所」に挙げた描画へのすべての入力への適用（`screenmap.html` の入力を含む。描画後の出力には自由記述の処理を当てない）
   - `appTrace.json` を構造を持つ経路に切り替え、`scrub_reserved` の構造版（読み戻してパースする処理）と、
     自由記述へのフォールバックを追加
   - `pipeline.py` の 2 か所の生成箇所への、run の `patterns` の和集合だけを持つ `Redact` の受け渡し
   - `Redact` からの `fields`、`labels`、`headers` の除外
   - 理由の参照先は、`pipeline.py` の `result_redactor` のコメントと
     [BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary-ja.md)
   - `bajutsu/run/cli.py` で、フックの書き手より前に共有カウンタを 1 回だけ作成
   - フックの書き手と `FileSink` を含む、すべての `Redactor` へのカウンタの受け渡し
   - run の出力のうちアプリのテキストへのパターン処理の適用（行全体には非適用）
   - `serve` が判定の行から run ID を読めることのテスト
   - webhook と CI のジョブのサマリが読む前の、各結果の `failure` へのパターン処理の適用
   - `manifest.json` の最初の書き込みは、その時点までの件数の `redactionRules` を含めて維持
   - `report.html`、`junit.xml`、`ctrf.json` の後での、最終的な件数による manifest の書き直し
   - 両方の書き込みで、本体のマスクの後に行う `redactionRules` の差し込み
   - AI の経路で、番号付きの置き換え文字列の生成と、モデルが返すステップの値の復元（テストで確認）
   - `record` と crawl の再現シナリオが書き出すステップの文字列は、パターン処理の対象外（テストで確認）
   - screen map の操作の `target`、`label`、`value`、`fields` の除外（`--continue` の再生をテストで確認）
4. **端から端までの証明**
   - run ディレクトリのすべての成果物に 1 つのアドレスを仕込むテストの追加
   - `scenario.yaml` と不透明なメディア（スクリーンショット、動画）は対象外
   - run ディレクトリ内のアドレスの検索
   - 処理を外すとテストが失敗することの確認（マスクしていない run で通るテストにしないため）
5. **ドキュメント**
   - `docs/evidence.md`、`docs/configuration.md`、クックブックの例の更新
   - それぞれの `docs/ja/` の対訳と、`docs/architecture.md` のモジュール一覧の更新

## 検討した代替案

| 代替案 | 採らない理由 |
|---|---|
| `redact.fields` に JSON のキーを並べる | 自由記述のテキストと、キーを作者が決められないデータには届きません。 |
| 値ごとに `${secrets.*}` へ宣言する | run の前にわかっている値には使えます。アプリが生成する値は扱えません。 |
| export の後で証跡を加工する | run ディレクトリ、保存先、PR のコメントが、すでに平文を持っています。 |
| Python の `re` に構文の制限かタイムアウトを付ける | `re` にはタイムアウトがありません。非公開のパーサに基づく許可リストは、Python のバージョンが変わると壊れます。RE2 なら、ネイティブ依存が 1 つ増える代償で保証を得られます。依存は単位 1 で確認します。 |
| メールと電話の規則を、デフォルトで有効にして同梱する | あるチームにはマスクのしすぎになり、ほかの地域では足りなくなります。クックブックの例なら、驚きを生まずに同じ利点を得られます。 |
| シナリオのスナップショットもマスクする | スナップショットが、実際に走ったものを再現しなくなります。 |

## 進捗

> 開発の進行に合わせて、常に最新の状態に保ってください。チェックリストは「詳細設計」の MECE な作業分解に
> 対応し、作業の単位ごとに 1 つ置きます。ログには、変更内容と時期を古い順に、PR へのリンクとともに
> 記録します。

- [x] 規則のモデルとロード時の検証
- [x] `Redactor` のパターン処理
- [x] 書き込み口と manifest の接続
- [x] 端から端までの証明
- [x] ドキュメント

ログ：[#2702](https://github.com/bajutsu-e2e/bajutsu/pull/2702) として、2026-12-01 に5つの作業単位をすべて実装しました。`redact.patterns` は読み込み時に RE2 の検査を受け、
書き込み口で適用されます。一致件数は `manifest.json`（`schemaVersion` 23）に記録します。上の設計と
異なる点が3つあります。1つめに、クロールの画面マップは、操作の説明とキーもそのまま残します。`--continue` が
これらの文字列で照合するためです。2つめに、webhook が読み戻す `sourceName` は manifest にそのまま残します。
3つめに、空の `replace` は拒否します。画面の指紋が、欄に値があるかどうかを読むためです。

## 参考

| 項目 | 本項目との関係 |
|---|---|
| [BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary-ja.md) | 本項目が拡張する、run ディレクトリの書き込み口と資格情報の形の最終防御 |
| [BE-0153](../BE-0153-encode-aware-secret-redaction/BE-0153-encode-aware-secret-redaction-ja.md) | 既知の秘密の値を、エンコード形も含めてマスクする仕組み |
| [BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction-ja.md) | ヘッダのデフォルトのマスク（明示的な解除という前例） |
| [BE-0171](../BE-0171-element-scoped-visual-assertions/BE-0171-element-scoped-visual-assertions-ja.md) | 画素向けのセレクタによるマスク |
| [BE-0110](../BE-0110-evidence-store-uri/BE-0110-evidence-store-uri-ja.md) | 証跡が CI のマシンの外へ出る経路の 1 つ |
| [BE-0504](../BE-0504-pr-evidence-comment-action/BE-0504-pr-evidence-comment-action-ja.md) | 同じく、証跡が外へ出る経路の 1 つ |
