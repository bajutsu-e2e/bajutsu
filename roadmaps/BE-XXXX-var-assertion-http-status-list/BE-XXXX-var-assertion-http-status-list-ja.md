[English](BE-XXXX-var-assertion-http-status-list.md) · **日本語**

# BE-XXXX — 変数の値を検査する assertion を足し、http ステップの状態コードを複数指定できるようにする

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-XXXX](BE-XXXX-var-assertion-http-status-list-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **承認済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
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

この変更の後は、`var` assertion が通らなかったとき、満たされなかった条件が `reason` に出ます。`reason` には、見えた値も載ります。見つからなかった語、含まれていた禁止語、パスの実際の値のいずれかです。この変更の効果は、次の 2 点で確かめられます。再実行しなくても、理由から原因がわかります。`eval` で本文を守っていたシナリオが、`var` assertion として意図のわかる形になります。

## 詳細設計

### `var` assertion の種類

`var` は、`value` や `clipboard` と並ぶ assertion の種類として加わります。先行のステップが書いた変数を読みます。書き手は、`saveBody` や `parseJson` のように変数を設定するステップなら何でも構いません。デバイスは要らないので、どのバックエンドでも動きます。

```yaml
- http: { url: "https://api.example.test/v1/items/${vars.id}", status: [200, 304], saveBody: item }
- assert:
    - var: { name: item, contains: ['"state":"ready"'], excludes: ['"error"'] }
    - var: { name: item, json: { path: owner.id, equals: "${vars.user_id}" } }
    - var: { name: title, matches: '^Report \d{4}-\d{2}$', normalize: nfkc }
```

`var` の項目には、`name` と、1 つ以上の条件が要ります。書かれた条件は、すべて満たされる必要があります。

| 条件 | 意味 |
|---|---|
| `contains` | 文字列のリスト。各要素が値に含まれる |
| `excludes` | 文字列のリスト。どの要素も値に含まれない |
| `matches` | 値のどこかに一致する正規表現 |
| `json` | `path` と、`equals`、`exists`、`notExists`、`matches` のいずれか 1 つ |
| `normalize` | `none`、`casefold`、`nfkc`、またはその組み合わせ。書いたときだけ有効 |

`json` 条件は、値を JavaScript Object Notation（JSON）として解析します。パスの文法は [BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step-ja.md) のものです。オブジェクトのキーと 0 始まりの `[n]` 添字を使い、`a.b[0].c` のように書きます。`equals` はスカラー値を取ります。文字列はそのまま比べます。数値、真偽値、`null` は、JSON での表記で比べます。パスの先がオブジェクトか配列のときは `equals` に一致せず、理由にその旨が出ます。`json` の中の `matches` は、スカラー値の文字列に正規表現を当てます。

`normalize` は、値と期待する各文字列を同じ方法で書き換えてから比べます。全角と半角の違いや、大文字と小文字の違いを、1 つのシナリオで吸収できます。`json` の中では、パスの先のスカラー値と `equals` に適用します。解析前の文字列とパスには適用しません。`matches` のパターンは、書いたとおりに使います。

次の場合、assertion は通りません。それぞれに固有の理由が付きます。

- 条件が満たされない場合
- 変数が未設定の場合（`name` の綴り間違いで、空文字列に対する `excludes` が通ってはならないため）
- `json` 条件が、JSON ではない文字列に当たった場合
- `json` のパスが解決しない場合（`notExists` は除く）

引数には `${vars.*}` と `${secrets.*}` のトークンを書けます。ランナーは評価の前に置換します。`eval` や `parseJson` と同じく、汎用の置換は `var` の項目を書いたままの形で残し、評価器が自分でトークンを置換します。この扱いは、置換の2つの経路の両方で成り立ちます。`assert` ステップは `_interp_step` を通ります。シナリオの `expect` と、`if` や `interrupts` の条件は `_interp_asserts` を通ります。そのため、検査のエラーが置換後の値を引用することはありません。束縛のないトークンは、`eval` と同じく、トークン名を示して assertion を終わらせます。`var` は、一度だけ読む種類（`_READ_ONCE_KINDS`）に加わります。変数はステップでしか変わらないので、ツリーを読み直しても、通らない `var` の項目は通るようになりません。そのため、assertion のポーリングは待機の下限まで待たずに、すぐ終わります。

### reason に出す内容

`reason` には、満たされなかった条件ごとに、その条件と、条件を満たさなかった値を示します。`detail` には、変数の名前と、検査した条件を示します。

```text
var item: contains '"state":"ready"' not found; value starts '{"state":"pending","owner":…'
var item: json owner.id expected '42', found '17'
```

変数が秘密のとき、つまり実行中に秘密として登録された変数の場合（シナリオごとの `secret_vars`。[BE-0472](../BE-0472-eval-step-value-operations/BE-0472-eval-step-value-operations-ja.md)）、reason は満たされなかった条件だけを示し、値は引用しません。`eval` と `parseJson` の両ステップは、秘密かどうかにかかわらず値を引用しません。この場合はマスクでは守れません。マスクは登録された値の全体を置き換えますが、抜粋やパスの値は、その一部にすぎないためです。

応答本文も秘密を含みえます。認証付きの呼び出しは、トークンや個人情報を返すことがよくあります。そこで `http` ステップは、リクエストが秘密を使ったとき、`saveBody` の変数に「引用しない」印を付けます。秘密とは、`${secrets.*}` のトークンか秘密の変数です。Uniform Resource Locator（URL）、ヘッダー、本文のどこに現れても対象になります。印の付いた変数の値は、`var` の reason に引用しません。印の付いた変数をリクエストに使った場合も、秘密を使ったものとして数えます。そのため、ログインで得たトークンを送る次の `http` 呼び出しにも印が付きます。印が伝わるのは `http` ステップから `http` ステップへだけです。`parseJson` で取り出したトークンには印が付かず、そのトークンを送った呼び出しの応答は引用されえます。後の `http` ステップが秘密を使わずに同じ名前へ書くと、印は外れます。

この印は、意図して `secret_vars` とは分けています。`secret_vars` に入った変数を `parseJson` や `eval` が読むと、書き出す値がすべて秘密として登録されます。`1` や `true` のような短い値まで登録されると、以後のレポートで一致する部分文字列がすべてマスクされます。印にはそうした波及がありません。効くのは `var` の reason だけで、本文から取り出した値の扱いは変わりません。今の `saveBody` は、何の印も付けません。保存した本文をレポートに引用する機能は、本項目が初めてです。

抜粋には長さの上限があり、切ったときは省略記号で終わります。上限があるので、大きな応答本文が `result.json` やレポートに入りません。

評価器は、シナリオの変数を、解決済みの値として受け取ります。値は、`clipboard` と同じく、実行ごとの評価コンテキストに載せます（[BE-0250](../BE-0250-assertions-package-eval-context/BE-0250-assertions-package-eval-context-ja.md)）。ランナーの各層に新しい引数を通す必要はありません。秘密の変数の名前の集合も、同じコンテキストに載せます。

### `http` ステップの状態コードの一覧

`status` は、整数 1 つか、空でない整数のリストを取ります。応答の状態コードが、挙げたどれかに等しければ、ステップは通ります。

```yaml
- http: { method: POST, url: "${secrets.API}/users", body: "{...}", status: [200, 409] }
```

`timeout`（[BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait-ja.md)）を併用すると、繰り返しは、状態コードが一覧に入る最初の応答で終わります。期限に達したときは、最後に見た状態コードと、期待した一覧を報告します。空のリストは、シナリオの読み込みエラーです。100 から 599 の範囲外の状態コードも、リストか整数 1 つかを問わず読み込みエラーです。範囲内の整数 1 つは、意味が変わりません。新たに読み込めなくなるシナリオは、サーバーが返さない状態コードを指定しており、これまでも通ることはありませんでした。

### 別の種類にする理由

既存の種類は、UI 要素、ページの通信、デバイスのペーストボードを読みます。名前と項目は、その読み取り元を前提にしています。`value` に変数を読ませると、1 つの名前が 2 つの意味を持ちます。新しい `var` の種類なら、読み取り元がキーからわかります。

### 作業の分解

各単位は、テストできる状態で終わります。順序は次のとおりです。

1. `VarMatch` モデル、assertion の `var` キー、読み込み時の検査、`_READ_ONCE_KINDS` への登録
2. 評価器。評価コンテキスト上の変数、トークンの置換、各条件、`normalize`、2つの置換経路で `var` の項目を書いたまま残す処理、秘密の変数の値を引用しない reason、抜粋の長さの上限
3. `http` ステップの `status` の一覧と、`timeout` による待機。秘密を使ったリクエストの `saveBody` の変数に、引用しない印を付ける処理も含める
4. 日英の文書。`eval` の代用手段を `var` assertion に書き換えた例を含める

## 検討した代替案

| 代替案 | 採らない理由 |
|---|---|
| `eval` の `regex` の代用を続ける | 「含まない」に先読みが要り、報告に値が出ない |
| `responseSchema` の `const` や `pattern` を使う | 対象がページの通信で、部分文字列の検査が長くなる |
| 存在しないパスでの `parseJson` のエラーを使う | 値の有無はわかるが、中身は検査できない |
| `value` が変数も読めるようにする | 1 つの種類が 2 つの読み取り元を持ち、UI 要素の語感が誤解を招く |
| `request` に応答側の条件をここで足す | `http` ステップの交換が、`request` の読む証跡に入らない |

最後の行は、まだ決めていない範囲を示します。`request` の種類に `responseBodyContains` と `responseJson` を足せば、ページ自身の通信の応答本文を検査できます。その応答本文は、すでに取得されています。この後続の対応は、本項目の条件の語彙を再利用します。`http` ステップの交換が証跡に入った時点で決めます。

## 進捗

> 作業の進行に合わせて更新します。チェックリストは *詳細設計* の MECE な作業分解に対応し（作業単位ごとに
> 1 項目）、ログは変更内容と時期を（古い順に）記録して PR にリンクします。

- [ ] `VarMatch` モデル、assertion の `var` キー、読み込み時の検査、`_READ_ONCE_KINDS` への登録
- [ ] 評価器。変数、トークンの置換、各条件、`normalize`、秘密の変数の値を引用しない reason、抜粋の上限
- [ ] `http` ステップの `status` の一覧、`timeout` による待機、`saveBody` の印
- [ ] 日英の文書と、`eval` から移行する例

## 参考

- [BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps-ja.md)：`status` が一覧を取るようになる `http` ステップ
- [BE-0048](../BE-0048-behavioral-protocol-assertions/BE-0048-behavioral-protocol-assertions-ja.md)：本項目と並ぶ `request` と `responseSchema` の種類
- [BE-0440](../BE-0440-http-step-field-extraction/BE-0440-http-step-field-extraction-ja.md)：`parseJson` が引き継ぐパスの文法
- [BE-0463](../BE-0463-network-expect-dict-matchers/BE-0463-network-expect-dict-matchers-ja.md)：ネットワーク assertion のキーと値の照合
- [BE-0472](../BE-0472-eval-step-value-operations/BE-0472-eval-step-value-operations-ja.md)：`eval` の代用手段と、秘密のマスク
- [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait-ja.md)：状態コードの一覧が加わる `timeout` の待機
- [BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step-ja.md)：JSON のパスの文法
