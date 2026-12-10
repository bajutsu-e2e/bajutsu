[English](BE-0541-var-assertion-http-status-list.md) · **日本語**

# BE-0541 — 変数の値を検査する assertion を足し、http ステップの状態コードを複数指定できるようにする

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0541](BE-0541-var-assertion-http-status-list-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0541") |
| 実装 PR | [#2711](https://github.com/bajutsu-e2e/bajutsu/pull/2711) |
| トピック | 検証とカバレッジ |
| 関連 | [BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps-ja.md)、[BE-0048](../BE-0048-behavioral-protocol-assertions/BE-0048-behavioral-protocol-assertions-ja.md)、[BE-0440](../BE-0440-http-step-field-extraction/BE-0440-http-step-field-extraction-ja.md)、[BE-0463](../BE-0463-network-expect-dict-matchers/BE-0463-network-expect-dict-matchers-ja.md)、[BE-0472](../BE-0472-eval-step-value-operations/BE-0472-eval-step-value-operations-ja.md)、[BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait-ja.md)、[BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step-ja.md) |
<!-- /BE-METADATA -->

## はじめに

シナリオは `http` ステップで Web サービスを呼び出し、応答本文を変数に保存できます。しかし、その値を検査する assertion が今はありません。本項目は `var` という assertion の種類を追加します。変数の文字列を `contains`、`excludes`、`matches`、`json` のパス比較で検査します。あわせて、`http` ステップの `status` に、許容する状態コードの一覧を書けるようにします。

## 動機

Web サービスの呼び出しで合否の根拠になるのは、今のところ状態コードだけです。`200` が返っても本文が空のままなら、そのテストは通ります。誤ったエラーコードを持つ `4xx` も通ります。異常系のテストが確かめたいのは本文です。エラーコード、固定のメッセージ、含まれてはならない項目がそれにあたります。画面から `extract` で取り出した値と、サービスが返した値を突き合わせることもできません。

代用手段は、`saveBody` で本文を保存し、`eval` ステップの `regex` 操作に通す方法です。一致しなければシナリオが止まります（[BE-0472](../BE-0472-eval-step-value-operations/BE-0472-eval-step-value-operations-ja.md)）。この方法には 3 つの問題があります。

- 「含まない」の検査に、否定先読みが要ること
- `eval` のエラーが引数と値を引用しない設計で、何が見つからなかったのかが報告に出ないこと
- 検査なのに値の変換に見え、シナリオの意図が読み取りにくいこと

前処理のステップにも、関連する不足があります。リソースを作る呼び出しは、`200` か `409`（すでに存在する）のどちらを返しても、前提は満たされます。ところが `status` は整数を 1 つしか受け付けません。

この変更の後は、`var` assertion が通らなかったとき、満たされなかった条件が `reason` に出ます。`reason` には、見えた値も載ります。見つからなかった語、含まれていた禁止語、パスの実際の値のいずれかです。秘密の変数と印の付いた変数は例外です（*reason に出す内容* を参照）。この変更の効果は、次の 2 点で確かめられます。再実行しなくても、理由から原因がわかります。`eval` で本文を守っていたシナリオが、`var` assertion として意図のわかる形になります。

## 詳細設計

### `var` assertion の種類

`var` は、`value` や `clipboard` と並ぶ assertion の種類として加わります。先行のステップが書いた変数を読みます。書き手は、`saveBody` や `parseJson` のように変数を設定するステップなら何でも構いません。デバイスは要らないので、どのバックエンドでも動きます。

```yaml
- http: { url: "https://api.example.test/v1/items/${vars.id}", status: 200, saveBody: item }
- assert:
    - var: { name: item, contains: ['"state":"ready"'], excludes: ['"error"'] }
    - var: { name: item, json: { path: owner.id, equals: "${vars.user_id}" } }
    - var: { name: title, matches: '^Report \d{4}-\d{2}$', normalize: nfkc }
```

`var` の項目には、`name` と、次の表の条件が 1 つ以上要ります。書かれた条件は、すべて満たされる必要があります。

| 条件 | 意味 |
|---|---|
| `contains` | 文字列のリスト。各要素が値に含まれる |
| `excludes` | 文字列のリスト。どの要素も値に含まれない |
| `matches` | 値のどこかに一致する正規表現 |
| `json` | `path` と、`equals`、`exists`、`notExists`、`matches` のいずれか 1 つ |

`normalize` は条件ではなく、比較の方法を変える指定です。`normalize` だけで条件のない項目は、シナリオの読み込みエラーにします。何も検査せずに通る `var` の項目は作れません。空の `contains` や `excludes` のリスト、および 4 つの演算子をちょうど 1 つ持たない `json` 条件も、読み込みエラーです。`exists` と `notExists` が取る値は `true` だけです。`contains` や `excludes` の要素が空文字列の場合と、`matches` のパターンが空の場合も、読み込みエラーです。これは、最上位でも `json` の中でも同じです。これらの引数がトークンの置換で空文字列になったときは、実行時に assertion を失敗させ、トークン名を示します。`equals` は空文字列でも構いません。`name` は変数名そのもので、トークンは書けません。`name` に `${...}` のトークンがあると読み込みエラーです。

| 指定 | 意味 |
|---|---|
| `normalize` | `none`、`casefold`、`nfkc`、または `nfkc` と `casefold` のリスト。リストは `nfkc`、`casefold` の順に適用。空のリストと、`none` を含むリストは読み込みエラー。書いたときだけ有効 |

`json` 条件は、値を JavaScript Object Notation（JSON）として解析します。パスの文法は [BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step-ja.md) のものです。オブジェクトのキーと 0 始まりの `[n]` 添字を使い、`a.b[0].c` のように書きます。`equals` はスカラー値を取ります。文字列はそのまま比べます。数値、真偽値、`null` は、JSON での表記で比べます。YAML で `equals` に書いた数値や真偽値も、JSON での表記で読みます。そのため、`equals: true` と `equals: "true"` は同じ検査で、`equals: "null"` は JSON の `null` に一致します。YAML の `null` を `equals` に書くと読み込みエラーです。数値は `parseJson` が保存する形で読むので、本文の `1.50` は `1.5` になります。比較は型を区別しません。JSON の `"42"` と `42` は、どちらも `"42"` に等しくなります。パスの先がオブジェクトか配列のときは `equals` と `matches` のどちらにも一致せず、理由にその旨が出ます。`json` の中の `matches` は、スカラー値の文字列に正規表現を当てます。

`var` のパスは `parseJson` の文法に合わせます。`json` 条件は、`parseJson` ステップと同じ取り出しをその場で行います。パスの文法と入力の上限は `bajutsu/common/scenario/` へ移します。[BE-0534](../BE-0534-http-step-body-wait/BE-0534-http-step-body-wait-ja.md) も、同じ場所へのパーサーの移動を計画しています。先に実装する項目が移します。`parseJson` と `eval` のステップと assertion のパッケージは、移した先から読むので、循環 import は起きません。パスと上限は、どこでも同じ意味になります。`request` の種類は、[BE-0463](../BE-0463-network-expect-dict-matchers/BE-0463-network-expect-dict-matchers-ja.md) の入れ子のマップを使い続けます。2 つの文法は種類ごとに共存し、どちらかがもう一方を置き換えることはありません。ドットを含むキーを `var` のパスに書けない点は、`parseJson` と同じ制約です。

`normalize` は、値と期待する各文字列を同じ方法で書き換えてから比べます。全角と半角の違いや、大文字と小文字の違いを、1 つのシナリオで吸収できます。`json` の中では、パスの先のスカラー値と `equals` に適用します。解析前の文字列とパスには適用しません。`matches` のパターンのうち、書いた部分はそのまま使います。そのため、`casefold` と、大文字との一致を求めるパターンを組み合わせると、決して一致しません。大文字と小文字を区別しないときは、パターンの先頭に `(?i)` を書きます。

次の場合、assertion は通りません。それぞれに固有の理由が付きます。

- 条件が満たされない場合
- 変数が未設定の場合（`name` の綴り間違いで、空文字列に対する `excludes` が通ってはならないため）
- `json` 条件が、JSON ではない文字列に当たった場合
- 変数の文字列が `parseJson` の入力上限（`MAX_CHARS`）を超える場合（すべての条件が対象。上限は `eval` と `parseJson` がすでに共有している値）
- `json` のパスが解決しない場合（`notExists` は除く）
- `json` のパスが、トークンの置換後に空か不正な形式となる場合、または置換値がパスの要素 1 つ分にならない場合（存在しないキーではなく書き誤りなので、`notExists` を含むすべての演算子が対象）
- 引数のトークンに束縛がない場合
- `contains`、`excludes`、`matches` の引数が置換で空文字列になる場合
- `matches` のパターンが、トークンの置換後に正規表現として不正となる場合

引数には `${vars.*}` と `${secrets.*}` のトークンを書けます。`eval` や `parseJson` と同じく、汎用の置換は `var` の項目を書いたままの形で残し、評価器が自分でトークンを置換します。この扱いは、置換の 2 つの経路の両方で成り立ちます。`assert` ステップは `_interp_step` を通ります。シナリオの `expect` と、`if` や `interrupts` の条件は `_interp_asserts` を通ります。

どちらの経路も `_AUTHORED_ACTIONS` の表は使えません。表が項目を戻すのは、キーが固定の 1 組と一致する場合です。`var` の項目のキーは、書いた条件で変わります。そこで、assertion がある場所では、その `var` キーを戻します。assertion の外にある `var` という名前のキーの扱いは、今までどおりです。`_interp_asserts` には戻す処理が今はないので、追加します。

評価器は、トークンを自分で置換します。そのため、検査のエラーが置換後の値を引用することはありません。束縛のないトークンがあると、assertion は失敗します。`eval` のエラーと同じく、reason はトークン名を示します。

2 つの引数は、単純な差し込みでは足りません。`matches` のパターンでは、最上位でも `json` の中でも、評価器が置換する値をエスケープします。置換した値は、`contains` や `excludes` と同じく文字どおりに一致します。`1.50` のような値がワイルドカードとして働くことも、`.*` という値が何にでも一致することもありません。置換した値は、期待する文字列と同じく、エスケープの前に `normalize` で書き換えます。`json` のパスでは、置換する値はパスの要素 1 つ分に限り、`.`、`[`、`]` を含められません。これは `parseJson` と同じ規則です。`parseJson` の補助関数は、不正な形式のパス、この規則に反する置換値、解決しないパスのいずれにも、同じ種類のエラーを送出します。評価器はこれらを区別し、`notExists` が通るのは、正しい形式のパスが解決しない場合だけにします。

`var` は、一度だけ読む種類（`_READ_ONCE_KINDS`）に加わります。変数はステップでしか変わらないので、ツリーを読み直しても、通らない `var` の項目は通るようになりません。そのため、assertion のポーリングは待機の下限まで待たずに、すぐ終わります。

### reason に出す内容

`reason` には、満たされなかった条件ごとに、その条件と、条件を満たさなかった値を示します。`detail` には、変数の名前と、検査した条件を示します。

```text
var item: contains "\"state\":\"ready\"" not found; value starts "{\"state\":\"pending\",\"owner\":…
var item: json owner.id expected "42", found "17"
```

変数が秘密のとき、つまり実行中に秘密として登録された変数の場合（シナリオごとの `secret_vars`。[BE-0472](../BE-0472-eval-step-value-operations/BE-0472-eval-step-value-operations-ja.md)）、reason は満たされなかった条件だけを示し、値は引用しません。`eval` と `parseJson` の両ステップは、入力が秘密に由来するとき、書き出す変数を秘密として登録します。さらにこの 2 つのステップは、秘密かどうかにかかわらず値を引用しません。`var` の reason は、マスクでは守れません。マスクは登録された値の全体を置き換えますが、抜粋やパスの値は、その一部にすぎないためです。そのため、秘密の変数の値は、マスクするのではなく載せません。

応答本文も秘密を含みえます。認証付きの呼び出しは、トークンや個人情報を返すことがよくあります。そこで `http` ステップは、リクエストが秘密を使ったとき、`saveBody` の変数に「引用しない」印を付けます。秘密を使ったとは、リクエストに `${secrets.*}` のトークン、秘密の変数、印の付いた変数のいずれかがあることです。Uniform Resource Locator（URL）、ヘッダー、本文のどこに現れても対象になります。印の付いた変数の値は、`var` の reason に引用しません。引数のトークンが `${secrets.*}`、秘密の変数、印の付いた変数のいずれかを指す場合も同じです。このとき reason と `detail` はその値ではなく、書いたままのトークン（`${vars.login_token}`）を示します。

印は値にも付いて回ります。印の付いた変数を読んだ `eval` や `parseJson` のステップは、書き出すすべての変数に印を付けます。`count` を通る入力も含め、すべての入力が対象です。たとえば、ログインの応答を印の付いた変数に保存し、`parseJson` でトークンを取り出す場合を考えます。取り出したトークンには印が付きます。そのトークンを送る `http` 呼び出しも、保存した本文に印を付けます。

ほかに 3 つのステップが、アクセス権を与えうる値を書きます。そのため、書き出す変数には常に印を付けます。`email` ステップは、メッセージから取り出した変数に印を付けます。`totp` と `otp` のステップは、コードを持つ変数に印を付けます。この印には、秘密の入力は要りません。印の付いた値を送るリクエストは、上の規則どおり、保存した本文にも印を付けます。

後の `http`、`eval`、`parseJson` のステップが同じ名前に書くと、印は外れます。ただし、ステップが完了し、入力に秘密も印の付いた値もない場合に限ります。それ以外の書き手は、印を残します。

印には代償があります。ユーザー ID のように、認証付きの応答から取り出した値も引用されません。失敗の理由には、満たされなかった条件だけが出ます。メッセージから取り出したコードも同じです。本項目はこの代償を受け入れます。

印の集合は、`secret_vars` と同じくシナリオごとの `DerivedSecrets` に置き、実行全体では共有しません。キーは変数名だけです。並行するワーカーは、複数のシナリオを同時に実行します。実行全体で 1 つの集合にすると、別々のシナリオにある同じ名前の変数の印が混ざります。

この印は、意図して `secret_vars` とは分けています。`secret_vars` はマスクを伴います。`secret_vars` に入った変数を `parseJson` や `eval` が読むと、書き出す値がすべて秘密として登録されます。`1` や `true` のような短い値まで登録されると、以後のレポートで一致する部分文字列がすべてマスクされます。印は同じ 2 つのステップを通って広がりますが、何もマスクしません。効くのは `var` の reason と `detail` だけで、本文から取り出した値のマスクは今のままです。今の `saveBody` は、何の印も付けません。保存した本文をレポートに引用する機能は、本項目が初めてです。

抜粋には、assertion のパッケージの切り詰め処理（`_shown` と `_SHOWN_CHARS`。[BE-0463](../BE-0463-network-expect-dict-matchers/BE-0463-network-expect-dict-matchers-ja.md)）を再利用します。上限と引用の形式が、すべての種類で 1 つになります。上限があるので、大きな応答本文が `result.json` やレポートに入りません。

評価コンテキストは、各評価箇所が評価の時点で、実行中の束縛から埋めます。評価箇所は、`assert` ステップ、`expect`、`_run_if`、割り込みの判定の 4 つです。`expect` では、対象ごとのグループのコンテキストそれぞれに束縛を入れます。別の対象を指すグループは、その対象のコンテキストで評価されるためです（[BE-0428](../BE-0428-multi-target-scenario-execution/BE-0428-multi-target-scenario-execution-ja.md)）。`clipboard` のフィールドは、すでにブロックごとの置き換えでこの形をとっています（[BE-0250](../BE-0250-assertions-package-eval-context/BE-0250-assertions-package-eval-context-ja.md)）。実行の開始時に 1 回だけ作った写しでは、後で `saveBody` が書いた値を読めません。束縛には `vars.*` と `secrets.*` の両方の名前空間が入り、`var` の引数はどちらも指せます。assertion のパッケージのコンテキストに秘密の値を載せるのは、本項目が初めてです。秘密の変数の名前の集合と、引用しない印の付いた変数の集合も、同じコンテキストに載せます。

`_run_if` と割り込みの判定は、今は空のコンテキストを作ります。どちらも変更しないと、そこに書いた `var` の条件は、いつも未設定の変数を読みます。

### `http` ステップの状態コードの一覧

`status` は、整数 1 つか、空でない整数のリストを取ります。応答の状態コードが、挙げたどれかに等しければ、ステップは通ります。

```yaml
- http: { method: POST, url: "${secrets.API}/users", body: "{...}", status: [200, 409] }
```

`timeout`（[BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait-ja.md)）を併用すると、繰り返しは、状態コードが一覧に入る最初の応答で終わります。期限に達したときは、最後に見た状態コードと、期待した一覧を報告します。待機を使えるのは、今までどおり `GET` か `HEAD` だけです。ほかのメソッドを繰り返すと、データが 2 回作られうるためです。上の `POST` の例では、一覧は使えますが、待機は使えません。空のリストは、シナリオの読み込みエラーです。100 から 599 の範囲外の状態コードも、リストか整数 1 つかを問わず読み込みエラーです。範囲内の整数 1 つは、意味が変わりません。新たに読み込めなくなるのは、HTTP が定める範囲の外の状態コードを指定したシナリオです。標準外のサーバーは 600 から 999 のコードを返しうるので、そうしたシナリオがこれまで通っていた可能性はあります。本項目はこの非互換を受け入れます。範囲外の状態コードは、意図した一致より誤記である可能性のほうがはるかに高いためです。

### `http` ステップを扱う他の提案

承認済みの 3 項目が、同じステップを変更します。本項目は、次のように組み合わさります。

| 項目 | 組み合わせ方 |
|---|---|
| [BE-0522](../BE-0522-parallel-http-requests/BE-0522-parallel-http-requests-ja.md) | `parallel` の子は、状態コードを問わず `saveBody` を書く。印の規則はこの書き込みにも適用 |
| [BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence-ja.md) | 秘密を使ったリクエストの本文全体をマスクする。印は、マスクが届かない抜粋を担当 |
| [BE-0534](../BE-0534-http-step-body-wait/BE-0534-http-step-body-wait-ja.md) | `status` の成功判定は、一覧を「含まれるか」として読む。`until` と `failOn` は本文の条件のまま |

### 別の種類にする理由

既存の種類は、UI 要素、ページの通信、デバイスのペーストボードを読みます。名前と項目は、その読み取り元を前提にしています。`value` に変数を読ませると、1 つの名前が 2 つの意味を持ちます。新しい `var` の種類なら、読み取り元がキーからわかります。

### 作業の分解

各単位は、テストできる状態で終わります。順序は次のとおりです。

**単位 1**：`VarMatch` モデルと、assertion の `var` キーを足します。読み込み時の検査と、`_READ_ONCE_KINDS` への登録も含めます。`_EVALUATORS` の `var` の項目もここで足し、単位 2 で中身を埋めるまでは必ず失敗させます。種類の一覧はモデルから導かれ、`_EVALUATORS` との一致をテストが確かめているためです。

**単位 2**：評価器です。評価コンテキスト上の変数、トークンの置換、各条件、`normalize` を扱います。2 つの置換経路で、`var` の項目を書いたまま残します。4 つの評価箇所が、実行中の束縛から評価コンテキストを埋めるようにします。`expect` では、対象ごとのグループすべてを埋めます。秘密の変数の値を引用しない reason、抜粋の長さの上限、置換後に空文字列となる引数の実行時の検査も含めます。`matches` のエスケープと、不正なパターンやパスの実行時の検査も含めます。秘密を使ったリクエストが `saveBody` で作った変数には、引用しない印を付けます。印を `eval` と `parseJson` の出力へ引き継ぐ処理と、入力の上限も含めます。パスの文法と上限を `bajutsu/common/scenario/` へ移す作業も含めます。`email`、`totp`、`otp` のステップが書く変数に印を付ける処理も含めます。これにより、秘密を使ったリクエストの応答本文を reason が引用できる状態で終わる単位はなくなります。

**単位 3**：`http` ステップの `status` の一覧と、`timeout` による待機です。整数 1 つと一覧の両方に、100 から 599 の範囲の検査も含めます。

**単位 4**：日英の文書です。`eval` の代用手段を `var` assertion に書き換えた例を含めます。

## 検討した代替案

| 代替案 | 採らない理由 |
|---|---|
| `eval` の `regex` の代用を続ける | 「含まない」に先読みが要り、報告に値が出ない |
| `responseSchema` の `const` や `pattern` を使う | 対象がページの通信で、部分文字列の検査が長くなる |
| 存在しないパスでの `parseJson` のエラーを使う | 値の有無はわかるが、中身は検査できない |
| `value` が変数も読めるようにする | 1 つの種類が 2 つの読み取り元を持ち、UI 要素の語感が誤解を招く |
| `request` に応答側の条件をここで足す | `http` ステップの交換が、`request` の読む証跡に入らない |

最後の行は、まだ決めていない範囲を示します。`request` の種類に `responseBodyContains` と `responseJson` を足せば、ページ自身の通信の応答本文を検査できます。その応答本文は、すでに取得されています。この後続の対応は、本項目の条件の名前を再利用し、JSON のパスには [BE-0463](../BE-0463-network-expect-dict-matchers/BE-0463-network-expect-dict-matchers-ja.md) の入れ子のマップを使います。`http` ステップの交換が証跡に入った時点で決めます。

## 進捗

> 作業の進行に合わせて更新します。チェックリストは *詳細設計* の MECE な作業分解に対応し（作業単位ごとに
> 1 項目）、ログは変更内容と時期を（古い順に）記録して PR にリンクします。

- [x] `VarMatch` モデル、assertion の `var` キー、読み込み時の検査、`_READ_ONCE_KINDS` への登録
- [x] 評価器。変数、トークンの置換、各条件、`normalize`、秘密の変数の値を引用しない reason、抜粋の上限、引用しない印
- [x] `http` ステップの `status` の一覧、`timeout` による待機、範囲の検査
- [x] 日英の文書と、`eval` から移行する例

ログ：

- [#2711](https://github.com/bajutsu-e2e/bajutsu/pull/2711)：`var` アサーションと評価器、引用しない印、共有の `json_path` モジュールを追加し、`http.status` に一覧を書けるようにしました。設計に加えて 1 点を決めました。引数が秘密や印の付いたトークンを指す場合、`var` の reason は値の抜粋も出しません。そうした値を途中で切った抜粋は、値全体を対象とするマスクをすり抜けるためです。

## 参考

- [BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps-ja.md)：`status` が一覧を取るようになる `http` ステップ
- [BE-0048](../BE-0048-behavioral-protocol-assertions/BE-0048-behavioral-protocol-assertions-ja.md)：本項目と並ぶ `request` と `responseSchema` の種類
- [BE-0440](../BE-0440-http-step-field-extraction/BE-0440-http-step-field-extraction-ja.md)：`parseJson` が引き継ぐパスの文法
- [BE-0463](../BE-0463-network-expect-dict-matchers/BE-0463-network-expect-dict-matchers-ja.md)：ネットワーク assertion のキーと値の照合
- [BE-0472](../BE-0472-eval-step-value-operations/BE-0472-eval-step-value-operations-ja.md)：`eval` の代用手段と、秘密のマスク
- [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait-ja.md)：状態コードの一覧が加わる `timeout` の待機
- [BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step-ja.md)：JSON のパスの文法
