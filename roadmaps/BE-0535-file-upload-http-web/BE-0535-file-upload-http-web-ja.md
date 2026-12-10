[English](BE-0535-file-upload-http-web.md) · **日本語**

# BE-0535 — `http` ステップでファイルを送り、web のファイル入力にファイルを渡す

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0535](BE-0535-file-upload-http-web-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0535") |
| 実装 PR | [#2722](https://github.com/bajutsu-e2e/bajutsu/pull/2722)（単位 1 と 2）、[#2768](https://github.com/bajutsu-e2e/bajutsu/pull/2768)（単位 3 から 5） |
| トピック | シナリオ記述機能 |
| 関連 | [BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps-ja.md)、[BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend-ja.md)、[BE-0090](../BE-0090-uploaded-config-command-execution/BE-0090-uploaded-config-command-execution-ja.md)、[BE-0174](../BE-0174-scenario-ref-path-containment/BE-0174-scenario-ref-path-containment-ja.md)、[BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait-ja.md)、[BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence-ja.md) |
<!-- /BE-METADATA -->

## はじめに

現在のシナリオは、ファイルを送れません。`http` ステップが送れるのは文字列の本文だけで、web バックエンドには、ファイル入力に値を入れる手段がありません。本項目は 2 つを追加します。1 つ目は、`http` ステップがファイルの中身を送る 2 つの方法です。生のバイナリ本文（`bodyFile`）と、`multipart` フォームを加えます。2 つ目は、web 用の新しいステップ `chooseFiles` です。OS のファイル選択ダイアログを開かずに、`<input type=file>` へファイルを渡します。どちらも決まったファイルをディスクから読むだけなので、実行は決定的なままです。

## 動機

画像、音声、文書、Comma Separated Values（CSV）を受け付けるサービスは多くあります。アップロードから始まる流れ（取り込み、処理、結果の表示）は、テストの手段がありません。Application Programming Interface（API）からも、UI からも始められないからです。`http` ステップは、`body` の文字列を Unicode Transformation Format 8-bit（UTF-8）に変換して送ります。バイナリのファイルや multipart フォームは、そのままの形ではサーバーに届きません。web では、「ファイルを選んでアップロードする」画面が主要な機能の入口であることが多く、シナリオはその画面で止まります。モバイルには、システムの写真選択を操作する `selectPhotos` があります。web バックエンドは、ページに写真選択がないため、このステップに未対応のエラーを返します。

変更の効果は、2 つのシナリオが成功することで確認できます。1 つ目は、`http` ステップで音声ファイルを `audio/wav` として送るシナリオです。ステップの記録には、本文ではなく、ファイル名、サイズ、Secure Hash Algorithm 256（SHA-256）のダイジェストが残ります。2 つ目は、web のファイル入力に Portable Document Format（PDF）のファイルを渡し、アップロード後の画面まで進むシナリオです。

## 詳細設計

### `http` ステップの `bodyFile` と `multipart`

ステップは、3 つの本文の形式のうち、多くとも 1 つを取ります。2 つ以上を指定したステップは、読み込み検査で弾きます。

| 形式 | 意味 |
|---|---|
| `body` | 文字列の本文。UTF-8 に変換して送る（現在の動作） |
| `bodyFile` | 1 つのファイルのバイト列を、そのまま送る |
| `multipart` | パートの一覧。各パートは `name` と、`value` または `file` を持つ |

`multipart` の各パートは独自の `contentType` を、`file` のパートは独自の `filename` を持てます。`filename` を指定した `value` のパートは、読み込み検査が弾きます。サーバーはそのパートをファイルとして読みますが、`requestFiles` に記録が残らないためです。`filename` のデフォルトは、解決したパスではなく、書いたままの参照のベース名です。`contentType` を省いたファイルのパートは `application/octet-stream` を送り、拡張子から型を推測しません。`name`、`filename`、`contentType` には、復帰、改行、二重引用符を含められず、含む場合はステップが失敗します。これにより、`${...}` の置換でパートのヘッダーを偽造できません。

境界文字列は、ファイルのパートの SHA-256 のダイジェストだけから決めます。ダイジェストをパートの順に並べ、SHA-256 でもう一度ハッシュします。境界文字列は、固定の接頭辞と、結果の先頭 32 桁（16 進数）をつないだものです。接頭辞は短くするので、全体は multipart 形式の上限である 70 文字を超えません。`file` を持つパートがない `multipart` は空の入力をハッシュするため、境界文字列は定数になります。そのため、実行のたびに同じバイト列を送ります。`value` には置換された秘密が入りえます。境界文字列は、リクエストの `Content-Type` へマスクされずに記録されます。そのため、`value` から境界文字列を決めると、[BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence-ja.md) のハッシュの規則が避ける、推測の手がかりになります。ファイルか `value` かを問わず、どれかのパートのバイト列に境界文字列が含まれる場合は、ステップが名前を示して失敗します。含まれなければ、ステップがリクエストの `Content-Type` を設定します。`multipart` と同時に `Content-Type` ヘッダー（大文字小文字を区別せずに照合）を指定したシナリオは、読み込みに失敗します。手書きのヘッダーでは、ステップが生成する境界文字列を表せないからです。`bodyFile` では、シナリオが `headers` に `Content-Type` を書きます。ステップは、このヘッダー名も大文字小文字を区別せずに照合します。省略した場合は `application/octet-stream` を使います。

```yaml
- http: { method: POST, url: "https://api.example.test/v1/audio", bodyFile: fixtures/sample.wav,
          headers: { Content-Type: audio/wav }, status: 201, saveBody: uploaded }

- http:
    method: POST
    url: https://api.example.test/v1/documents
    multipart:
      - { name: file, file: fixtures/sample.pdf, contentType: application/pdf }
      - { name: title, value: "sample" }
    status: 201
```

ステップは、実行するたびにファイルを読みます。`timeout` による待機（[BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait-ja.md)）は、`GET` と `HEAD` に限る制約を保ちます。`timeout` を `bodyFile` か `multipart` と同時に指定したステップも、読み込み検査で弾きます。アップロードを繰り返すことはありません。

### パス

ファイルのパスは、シナリオファイルのあるディレクトリから解決します。解決した結果は、ルートの内側に収まる必要があります。シナリオの場合のルートは、スイートのルート（読み込みを始めたシナリオのディレクトリ）です。`use:` のコンポーネントと `dataFile` は、すでにこの規則に従っています（[BE-0174](../BE-0174-scenario-ref-path-containment/BE-0174-scenario-ref-path-containment-ja.md)）。新しいフィールドも、同じ検査 `contained_ref` を使います。ルートの外へ出る `..` を含むパス、ルートの外を指す絶対パス、ルートの外へ向かうシンボリックリンクは失敗します。

2 つのシナリオローダー（`load_expanded.py` と `run/cli.py`）は、同じ解決の処理を呼びます。解決は、コンポーネントとデータ行を展開した後に行います。対象は、シナリオが持つすべてのステップの一覧（`setup`、`steps`、`cleanup`、`interrupts` と、それぞれの入れ子の本体）です。シリアライズされるステップには、書いたままの参照を残します。解決したパスは、シリアライズから除くプライベート属性に持たせます。`_interp_step` は、`${...}` を含むステップをダンプから組み直すため、この属性が落ちます。`_restore_authored` の走査は、どちらのダンプにも属性がないため、戻せません。そこで、元のステップのオブジェクトから組み直したステップへ、解決したパスを入れ子を含むすべての深さで写します。そのため、実行の `scenario.yaml`、レポート、シナリオのフィンガープリントに、ホストのパスは残りません。

シナリオのフィンガープリント（`scenarioHash`）は、本項目の新しいフィールドが指すフィクスチャも対象にします。ハッシュの入力には、そうしたすべてのフィクスチャについて、書いたままの参照と SHA-256 のダイジェストをステップの順に加えます。そのため、フィクスチャを変えると新しい履歴になり、チェックアウト先を移しても履歴は変わりません。そうしたフィクスチャのないシナリオのハッシュは、現在の値のままです。`device.seedPhotos` はこの規則の対象外です。ローダーがこのフィールドを絶対パスに書き換え、その値がハッシュに入る現状は、本項目では変えません。

ハンドラーが読むのは解決したパスだけで、書いたままの参照は読みません。解決の処理を経ずにハンドラーへ届いたステップは、名前を示して失敗します。serve の補強のための再生（`/api/enrich`）がその例です。この再生は `load_scenario_file` でシナリオを読み、serve のホスト上でステップを実行します。再生のループはステップの失敗を握りつぶし、成功の応答を返します。そのため、ファイルの参照を持つシナリオは、端末を確保する前にエンドポイントが弾き、エラーでステップを示します。

基準のディレクトリは、ステップの出どころで決まります。

| ステップの出どころ | 基準のディレクトリ |
|---|---|
| シナリオファイル | シナリオファイルのディレクトリ |
| シナリオの `use:` のコンポーネントファイル | シナリオファイルのディレクトリ（そのファイルの入れ子の `use:` と同じ） |
| config の `hooks` | config ファイルのディレクトリ |
| `hooks.use` のコンポーネントファイル | そのファイルのディレクトリ |

シナリオファイル、そのコンポーネント、シナリオ自身の `hooks.use` のファイルから来たステップは、スイートのルートの内側に収まる必要があります。config が持ち込むステップは、config の `use:` の参照と同じく、config を読み込むときのルートの内側に収まる必要があります。config の `hooks` と、config が適用する `hooks.use` のファイルが、これに当たります。このルートは、Git のチェックアウト、アップロードされたバンドル、config ファイルのディレクトリのどれかです。

`hooks.use` のコンポーネントファイルが持ち込む各ステップは、そのファイルのディレクトリをプライベート属性に持ちます。データ行の展開は、各ステップをダンプから組み直します。そのため展開の処理は、元のステップの属性を、各行のステップへ写します。解決の処理は、この属性を、そのステップと入れ子のステップに使います。そのため、そうしたステップが持つ `${row.*}` も、パスの解決より前に置換されます。config のステップは、config の読み込み時に解決します。

`_component` の印は、この用途に使いません。印はコンポーネントを適用したルートからの相対パスで、ルートが場合によって異なり、レポートの表示のためにあるからです。

コンポーネントとデータ行を展開した後に、ファイルのパスに `${...}` が残ってはならず、残ったものは読み込み検査が弾きます。`${params.*}` と `${row.*}` は先に置換されます。そのため、コンポーネントやデータ駆動のシナリオでも、フィクスチャを指定できます。`${vars.*}` のように展開後も残るトークンは失敗します。これにより、すべてのパスを実行の前に検査できます。実行時のステップはスイートのルートを持たないため、後から検査しようにも比べる対象がありません。

パスの閉じ込めの規則により、アップロードされたバンドルを展開して動くホスト型の実行（[BE-0090](../BE-0090-uploaded-config-command-execution/BE-0090-uploaded-config-command-execution-ja.md)）が、バンドルに含まれないワーカー上のファイルを読むことを防ぎます。読み込み検査は、各パスが、存在して読めるファイルを指すことも求めます。そのため、存在しないフィクスチャは、実行の前に失敗します。実行中にフックが書き出すフィクスチャは対象外です。シナリオの読み込み時に、ファイルが存在している必要があるためです。実行時の読み取りに失敗した場合は、ハンドラーから例外が漏れずに、ステップが失敗します。エラーは書いたままの参照を示し、解決したパスは示しません。空の本文として送ることはありません。

### 証跡

[BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence-ja.md) は、`http` ステップのリクエストとレスポンスを、シナリオの `network.json` に 1 つの `NetworkExchange` として記録します。記録は、[BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence-ja.md) の秘匿の境界を通ります。本項目は、その記録に `requestFiles` の一覧を加えます。送ったファイルごとに、次の 4 つを記録します。

- ファイル名（パートの `filename` か、書いたままの参照のベース名。ローダーが書き戻した絶対パスは記録しません）
- バイト数
- SHA-256 のダイジェスト
- `Content-Type`

`redact_exchange` は、スクラブの対象に `requestFiles` を加え、各要素のファイル名と `Content-Type` を自由テキストとしてマスクします。パートの `filename` や `contentType` に、置換された秘密が入りうるためです。`bodyFile` の記録には、リクエストの本文を保存しません。`multipart` の記録は、エンコードした本文を `requestBody` に保存し、文字列の `body` と同じように扱います。ファイルのパートのバイト列は、置き換えの文字列にします。文字列の形式は固定で、対応する `requestFiles` の要素の番号（0 始まり）を持ちます。そのため、`value` のパートは読める形で残ります。これにより、証跡のディレクトリにファイルの複製を置かずに、実行がどのフィクスチャを送ったかを読み手が確認できます。パートの `name` が `redact.fields` のキーに当たる場合があります。このとき `redact_exchange` は、そのパートの `value`、`filename`、`contentType` を両方の記録でマスクします。JSON やフォームの本文向けのキーのパターンは、multipart のエンコードに一致しないためです。フィクスチャはシナリオの作者が書いた内容であって秘密ではないため、そのダイジェストは、[BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence-ja.md) のハッシュの規則が避ける、推測の手がかりになりません。文字列の `body` の扱いは、[BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence-ja.md) の定めに従います。`${secrets.X}` で参照した秘密の値は、[BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence-ja.md) の秘匿の境界でもマスクされます。パートの `name`、`value`、`filename`、`contentType` のどれかに `${secrets.*}` の値が入ったステップも、[BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence-ja.md) の「秘密を送ったステップ」に数えます。そのため、ステップは応答本文を `DerivedSecrets` に登録します。本項目のこの部分は [BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence-ja.md) の後に入り、記録の形式は [BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence-ja.md) のものです。

### web のステップ `chooseFiles`

```yaml
- chooseFiles: { into: { id: upload-input }, files: [fixtures/sample.pdf] }
```

`into` はセレクターで、`files` は上記と同じ規則に従うパスの一覧です。ページには、書いたままの参照のベース名でファイルが渡ります。ファイルの型は、利用者自身のアップロードと同じように、その名前の拡張子で決めます。未知の拡張子は `application/octet-stream` にします。対応には既存の `content_type_for` を使います。この関数はマシンのメディアタイプのデータベースを参照しないため、どのマシンでも同じ型になります。`http` ステップはシナリオが型を書けるので、型を推測しません。空の `files` は、読み込み検査が弾きます。空の一覧は `set_input_files` に入力の消去を指示するため、何も送らずにステップが成功してしまうからです。また、`multiple` 属性のない入力に 2 つ以上のパスを渡すと、ステップは失敗します。Playwright 自身のメッセージを出さず、入力要素を示すエラーにします。ステップは一度だけ解決し、待機はしません。アップロード用の部品が遅れて描画されるページでは、その部品と同時に現れる見える要素（装飾したボタンなど）をシナリオが待ちます。Playwright ドライバーに `choose_files` メソッドを加え、隠れたものを含む `input[type=file]` 要素だけを対象にした専用の問い合わせで、セレクターを解決します。通常のスナップショットは大きさを持たない要素を除くため、隠れた入力要素を見つけられません。問い合わせの結果にも、一意性の検査を適用します。そのうえで、一致した要素のハンドルに対して Playwright の `set_input_files` を呼びます。ファイルはパスではなく、ペイロードとして渡します。ペイロードは、書いたままの参照のベース名、対応させた型、解決したパスから読んだバイト列を持ちます。パスだけを渡すと、ページには解決後の名前と、Playwright 自身の決めた型が渡るためです。ダイアログを開かずに、ファイルを設定し、ページの `input` イベントと `change` イベントを発火します。セレクターは、隠れた入力要素にも一致できます。装飾したボタンの裏に入力要素を隠すページが多いためです。覆われた要素への操作を拒む遮蔽の判定は、このステップには適用しません。`set_input_files` はポインターのイベントを送らないからです。曖昧なセレクターは、これまでどおり直ちに失敗します（最優先原則 2）。一意性は、スナップショット全体ではなく、問い合わせが返したファイル入力の中で数えます。そのため、`tap` では曖昧なセレクターも、ここでは一意になりえます。どのファイル入力にも一致しないセレクターは、セレクターを示して「見つからない」として失敗します。

fake ドライバーは、セレクターを解決して呼び出しを記録します。これにより、高速なテストスイートがハンドラーを検査できます。ほかのドライバーは、web バックエンドの `select_photos` が返すのと同じ、未対応の操作のエラーを返します。この機能を持たないバックエンドで `chooseFiles` を使うシナリオは、事前検査が弾きます。事前検査は、`navigate` と同じく、`web:` と `app:` のブロックや `interrupts` の中にあるこのステップも見つけます。そのため、モバイルの `web:` ブロック内の `chooseFiles` は、端末を確保する前に弾かれます。

### 最優先原則との関係

| 原則 | 本項目の対応 |
|---|---|
| 判定に AI を使わない | どちらのステップも、決まったファイルを送る。応答の検査は、状態コードかアサーションのまま |
| 決定性 | 新しい待機も一時停止もない。ダイアログは開かないため、OS に依存するタイミングは入らない |
| アプリ非依存 | ステップはアプリ名を持たない。シナリオごとに変わるのは、Uniform Resource Locator（URL）、セレクター、フィクスチャのパス |

### 作業手順

| # | 作業 | 主なファイル | 完了条件 | 依存 |
|---|---|---|---|---|
| 1 | `bodyFile` と `multipart` をモデルに加え、読み込み検査とパスの閉じ込めを付ける | `http_request.py`、`scenario/load_expanded.py`、`run/cli.py`、`config/schema/hooks.py`、`scenario/hook_components.py`、`report/manifest.py`、`runner/pipeline.py`、`runner/pool.py`、`scenario/expand.py` | 本文の形式を 2 つ以上指定したステップは、読み込みに失敗する。`value` と `file` の両方を持つか、どちらも持たないパートを含むステップも失敗する。`filename` を指定した `value` のパートも失敗する。大文字小文字を問わず `Content-Type` ヘッダーを `multipart` と同時に指定した場合や、`timeout` を `bodyFile` か `multipart` と同時に指定した場合も失敗する。`..`、絶対パス、シンボリックリンクでスイートのルートの外へ出るパスは、読み込みに失敗する。存在しないファイルや読めないファイルを指すパスは、読み込みに失敗する。`${params.*}` や `${row.*}` で組んだパスは読み込めて閉じ込めの対象になり、`${vars.*}` を含むパスは失敗する。入れ子の本体、`setup`、`cleanup`、`interrupts`、config の `hooks` にあるパスも、書き換えと閉じ込めの対象になる。`hooks.use` のコンポーネントファイルにあるパスは、`${row.*}` を含む場合も、そのファイルのディレクトリから解決する。シナリオの `use:` のコンポーネントファイルにあるパスは、シナリオのディレクトリから解決する。2 つのチェックアウト先で、実行の `scenario.yaml` とシナリオのハッシュが一致する。データ駆動のシナリオでも、`hooks.use` のステップにある `${row.*}` のパスは、そのコンポーネントファイルのディレクトリから解決する。config が適用するコンポーネントは、config のルートの下で解決する。シナリオのディレクトリより上にある config ファイルの横のフィクスチャを、config の `hooks` が指しても読み込める。フィクスチャのバイト列を変えると、シナリオのハッシュが変わる。フィクスチャのないシナリオのハッシュは変わらない。作業 2 が入るまで、ハンドラーは `bodyFile` か `multipart` のステップを名前を示して失敗させ、何も送らない | なし |
| 2 | 新しい本文を送る | `handlers/http.py`、`orchestrator/substitution.py`、`serve/operations/enrich.py` | スタブサーバーが一致する本文と正しいパートを受け取る。改行か二重引用符を含むパートのヘッダーでステップが失敗する。小文字の `content-type` ヘッダーを書いた `bodyFile` のステップは、`application/octet-stream` ではなく、そのメディアタイプを送る。`contentType` を省いたファイルのパートは `application/octet-stream` を送る。境界文字列を含むパートは、名前を示して失敗する。`value` のパートだけを変えても、境界文字列は変わらない。`value` のパートだけの `multipart` の境界文字列は定数になる。境界文字列は 70 文字以内である。ルート内のシンボリックリンクを経たフィクスチャも、書いたままの参照のベース名で送る。実行時にフィクスチャを読めなければ、ステップが失敗し、理由は書いたままの参照を示して絶対パスを含まない。解決したパスを持たないステップは、ファイルを読まずに名前を示して失敗する。serve の補強のエンドポイントは、ファイルの参照を持つシナリオを、ステップを示して弾く。URL かヘッダーに `${vars.*}` か `${secrets.*}` を含むアップロードのステップも、解決したフィクスチャを読む。親の `if` や `forEach` がそうしたトークンを含む場合も同じ | 1 |
| 3 | [BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence-ja.md) の記録にファイルの証跡を加える | `handlers/http.py`、`evidence/network/network_exchange.py`、`evidence/redaction.py` | `network.json` に各ファイルの `requestFiles` が出て、そのファイル名はディレクトリのパスを含まない。ファイルが 2 つの `multipart` の置き換えの文字列は互いに異なり、要素の順に対応する。`bodyFile` の記録には `requestBody` がない。`file` と `value` のパートを持つ `multipart` の記録の `requestBody` には、置換後の値があり、ファイルのバイト列はない。`value` のパートだけの `multipart` の記録にも `requestBody` がある。`redact.fields` に名前があるパートは、値、ファイル名、型が両方の記録でマスクされる。パートの `filename` や `contentType` に入れた `${secrets.*}` の値は、`network.json` に平文で現れない。`multipart` の `value` に `${secrets.*}` を入れたステップが受け取ったトークンも、`network.json` で平文にならない | 2 と [BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence-ja.md) |
| 4 | `chooseFiles` を、機能の宣言、事前検査、Playwright ドライバーとともに加える | `scenario/models`、`scenario/load_expanded.py`、`run/cli.py`、`config/schema/hooks.py`、`scenario/hook_components.py`、`handlers/gestures.py`、`drivers/base/driver.py`、`drivers/dom.py`、`drivers/base/capability.py`、`capability/capability_preflight.py`、`drivers/tracing.py`、`playwright_driver.py`、`xcuitest_driver.py`、`xcuitest_live_driver.py`、`adb_driver.py`、`fake_driver.py`、`web_context_driver.py`、`orchestrator/substitution.py`、`serve/operations/enrich.py` | 隠れた入力要素でも `change` ハンドラーがファイルを受け取る。スイートのルートの外を指すパスや `${...}` を含むパスを `files` に書いたシナリオは、読み込みに失敗する。入れ子の本体、`setup`、`cleanup`、`interrupts`、config の `hooks` にある `files` のパスも、書き換えと閉じ込めの対象になる。存在しないファイルを指す `files` のパスは、読み込みに失敗する。`hooks.use` のコンポーネントファイルにある `files` のパスは、そのファイルのディレクトリから解決する。空の `files` と、単一ファイル用の入力への複数のパスが失敗する。2 つのファイル入力に一致するセレクターは曖昧として失敗し、ほかの要素の間でだけ曖昧なセレクターは解決する。どのファイル入力にも一致しないセレクターは、セレクターを示して「見つからない」として失敗する。fake ドライバーは呼び出しを記録し、残りのドライバーは未対応の操作のエラーを返す。この機能を持たないバックエンドと、iOS の `web:` ブロックの中では、事前検査が弾く。シリアライズした `files` の一覧は、書いたままの参照を保つ。セレクターに `${vars.*}` を含むステップや、そうしたトークンを含む親の `if` や `forEach` の中のステップも、解決したフィクスチャを読む。解決したパスを持たないステップは、ファイルを読まずに名前を示して失敗する。実行時の読み取りの失敗は、書いたままの参照を示し、絶対パスを含まない。ルート内のシンボリックリンクを経たファイルは、書いたままの参照のベース名でページに渡る。`files` のフィクスチャのバイト列を変えると、シナリオのハッシュが変わる。`.pdf` のフィクスチャは、シンボリックリンクを経た場合も、ページの `File.type` に `application/pdf` として渡る。serve の補強のエンドポイントは、`chooseFiles` を持つシナリオを、ステップを示して弾く | 1 |
| 5 | 日英の文書を更新する | `docs/scenarios.md`、`docs/dsl-grammar.md`、`docs/architecture.md`、`docs/reporting.md` | 最初の 3 つのページが、両ステップとその制限を説明している。`docs/reporting.md` が、`scenarioHash` の対象を、`scenario.yaml` と、これらのステップが指す各フィクスチャの書いたままの参照とダイジェストとして説明している | 3、4 |

### 未決事項

| 問い | 現状 |
|---|---|
| 1 つのファイルのサイズ上限 | 大きなファイルを一度に読むと、メモリを使い切る恐れがある。ハンドラーの 30 秒の `_REQUEST_TIMEOUT` はソケットのタイムアウトで、転送全体ではなく個々のソケット操作を制限する。そのため、止まらずに進むアップロードは 30 秒を超えても成功し、30 秒の停止は一般的なリクエストエラーになる。この値はシナリオから延ばせず、全体の所要時間を制限するものはない。ストリーム送信と、config での上限が候補 |
| モバイルの WebView での `chooseFiles` | `set_input_files` とは別の仕組みが要るため、本項目では扱わない |

## 検討した代替案

| 代替案 | 採らない理由 |
|---|---|
| config のライフサイクルのコマンドで `curl` を呼ぶ | 送受信がシナリオの外に出て、証跡とマスクの境界から外れる |
| `body` に base64 の文字列を入れる | サーバーが base64 を受け付けるときにしか使えない |
| ポインターでファイルダイアログを操作する | ダイアログは OS のものでページの外にあり、タイミングにも左右される |

## 進捗

> 作業の進行に合わせて更新します。チェックリストは *詳細設計* の MECE な作業分解に対応し（作業単位ごとに
> 1 項目）、ログは変更内容と時期を（古い順に）記録して PR にリンクします。

- [x] `bodyFile` と `multipart` のモデルと読み込み検査
- [x] 新しい本文の送信
- [x] [BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence-ja.md) の記録へのファイルの証跡
- [x] 機能の宣言、事前検査、Playwright ドライバーを含む `chooseFiles`
- [x] 日英の文書

ログ：

- [#2722](https://github.com/bajutsu-e2e/bajutsu/pull/2722)、2026-12-03：`http` ステップに `bodyFile` と `multipart` を加えました。読み込み時の解決と封じ込め、シナリオのハッシュ、本文の送信、エンリッチ機能での拒否も入れています。

## 参考

- [BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps-ja.md)：`http` ステップの起点
- [BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend-ja.md)：`chooseFiles` を得る web バックエンド
- [BE-0090](../BE-0090-uploaded-config-command-execution/BE-0090-uploaded-config-command-execution-ja.md)：ホスト型の実行がパスをバンドルの内側に保つ理由
- [BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check-ja.md)：バックエンドが実行できないステップを弾く事前検査
- [BE-0174](../BE-0174-scenario-ref-path-containment/BE-0174-scenario-ref-path-containment-ja.md)：`use:` と `dataFile` がすでに従う、スイートのルートへの閉じ込め
- [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait-ja.md)：リクエストを繰り返す `timeout` の待機
- [BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence-ja.md)：ファイルごとの記録を運ぶ `NetworkExchange`
