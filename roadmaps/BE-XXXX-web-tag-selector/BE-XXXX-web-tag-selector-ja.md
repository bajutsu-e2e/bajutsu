[English](BE-XXXX-web-tag-selector.md) · **日本語**

# BE-XXXX — HTML のタグ名で web の要素を選ぶ tag セレクタフィールドを足す

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-XXXX](BE-XXXX-web-tag-selector-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **承認済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| トピック | シナリオ記述機能 |
<!-- /BE-METADATA -->

## はじめに

この項目は、web シナリオのセレクタに `tag` フィールドを足します。値には、HyperText Markup Language (HTML) の要素名（`nav`、`dialog`、`h2` など）を書きます。Mozilla Developer Network (MDN) の要素リファレンスにある要素は、可視であれば、カスタム要素も含めて対象にできます。例は `assert: { exists: { tag: h2, within: { tag: dialog }, label: Confirm } }` です。

`tag` は、ほかのセレクタフィールドのすべてと組み合わせられます。曖昧なセレクタは、これまでどおりステップをエラーで止めます。決定性の監査は、`tag` のセレクタを `traits` と同じ段に格付けします。web 以外のプラットフォームで `tag` を使うシナリオは、デバイスを借りる前のプリフライトで失敗します。

## 動機

web シナリオは今、要素を次の 3 つのフィールドで指します。

- `id`
- `label`
- `traits`

`id` の値は `data-testid` 属性から取ります。`driver.idAttributes` に挙げた属性を使うこともできます。ところが多くのページでは、構造を担う要素がこれらを持っていません。たとえば `<dialog>`、`<nav>`、`<table>`、見出しです。

ページ照会が列挙する要素は、決まった集合です。テスト id、ロール、固有のテキストのいずれかを持つ要素と、フォーム部品が入ります。そのため、何も付いていない `<dialog>` や `<table>` はスナップショットに現れず、`id`、`label`、`traits` のどのセレクタも届きません。

既存の `css` セレクタなら、そうした要素に届きます。ただし 2 つの点で足りません。1 つ目は、`css` が単独でしか書けないことです。`label`、`within`、`index` を並べられません。2 つ目は、監査が `css` の使用を、`nav` のようにページの安定した部分を指す場合でも、1 件ずつ不安定と数えることです。タグ名は要素が何であるかを表すので、見た目の変更で変わることはまれです。

出荷後に確かめられることは次のとおりです。ダイアログに `data-testid` と `id` のどちらも付いていないページで、シナリオが次の操作を、アプリを変えずに行えます。

- ダイアログの `h2` が `Confirm` であることを検証する
- `within: { tag: dialog }` でダイアログ内の `button` をタップする

監査レポートは、`tag` のセレクタを不安定ではなく中程度として挙げます。web のデモページとそのシナリオが、web のエンドツーエンド（E2E）レーンで通ります。同じシナリオが iOS のプリフライトで失敗することも、ネガティブテストで確かめます。

## 詳細設計

### 文法と検証

`Selector` に、省略可能な文字列 `tag` を足します。値は、英字で始まり、英字、数字、ハイフンからなる要素名です。`my-widget` のようなカスタム要素も有効です。Scalable Vector Graphics (SVG) の `svg` のような要素も同じです。比較は、HTML が要素名に対して行うのと同じく、大文字小文字を区別しません。ほかの値は、ローダーが読み込み時に拒否します。

`tag` は、`index` と `within` を含むほかのフィールドと組み合わせられます。`within` のセレクタも、それ自身の `tag` を持てます。`css` は単独で書くという規則を保つので、`css` と並べた `tag` は読み込みに失敗します。`tag` は 1 つで 1 フィールドと数えます。`tag` だけのセレクタも有効です。

### タグ付きスナップショット

ページ照会が列挙する要素の集合は変えません。`tag` セレクタを含まないステップは、これまでどおりページ照会を使います。`tag` を含むステップには、新しいタグ付き照会を使います。

タグ付き照会は、[BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion-ja.md) の `ATTRIBUTE_QUERY_JS` と同じように、ページ照会から派生させます。ページ照会が列挙する要素は、すべて列挙します。そのほかに、文書内の可視の要素も列挙します。可視とは、ボックスの幅と高さがどちらも 0 より大きいことです。`display: none` や `visibility: hidden` の要素は、可視ではありません。走査する文書は、ページ照会と同じです。

列挙した各要素に、小文字の要素名を値とする `tag` フィールドを足します。`Element` の TypedDict では、`crossOriginFrame` と同じく `NotRequired` にします。ほかのバックエンドは、このフィールドを設定しません。タグ付き照会だけが足した要素（ページ照会は列挙しない要素）には、さらに `tagOnly: true` を付けます。

足した要素のフィールドは、タグを持つ要素に対するページ照会の規則に従います。`identifier` は、列挙した id 属性のうち、要素が持つ最初のものの値です。`label` は `aria-label` で、なければ描画されたテキストを整えて 200 文字で切ったものです。`role` と値のフィールドも、同じ規則です。

### 一致の規則

`tag` フィールドを持つセレクタは、`tag` が値と等しい要素に一致します。セレクタのほかのフィールドは、これまでどおり一致を判定します。`tag` フィールドを持たないセレクタは、`tagOnly` の要素に一致しません。そのため、タグ付きスナップショットが、`tag` を持たないセレクタの一致を変えることはありません。

たとえばセレクタ `{ label: Save, within: { tag: dialog } }` を考えます。その `label` フィールドが見る候補は、これまでと同じです。曖昧さの扱いも変わりません。一致が 0 件か 2 件以上なら、セレクタ名を示すエラーでステップを止めます。

### セレクタが現れるすべての場所

ランナーは、次のいずれかが `tag` セレクタを含むとき、ドライバーにタグ付きスナップショットを求めます。

- ステップ
- アサーションのブロック
- `wait`
- 条件

セレクタは、`within` フィールドの中など、どこにあってもかまいません。ランナーは、ツリーをポーリングするたびに、タグ付きスナップショットもあわせて求めます。評価器は、結果をほかのスナップショットと同様に受け取ります。そのため、1 つのブロックのアサーションは、すべて同じ 1 つのページ状態を判定します。次の場所にも同じ規則を適用します。

- `if` と `interrupts` の条件
- `forEach` と `extract`
- `scroll`、`drag`、`swipe`

[BE-0542](../BE-0542-web-css-selector-escape-hatch/BE-0542-web-css-selector-escape-hatch-ja.md) が `css` について挙げた 7 か所のうち 6 か所は、ポーリングしたスナップショットを読みます。追加の規則なしに、タグ付きのものを受け取れます。例外は `attribute` アサーションです。`read_attributes` が自分でページを走査するからです（[BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion-ja.md)）。読み取りのセレクタが `tag` を含むときは、その走査をタグ付き照会から派生させます。すると読み取りは、同じ要素と `tag` フィールドを見ます。

ルーティングが漏らした場所は、何にも一致せず、`negate`、`count: 0`、`until: gone` を黙って通してしまいます。そこで共有の `matches` は、`tag` セレクタが `tag` フィールドのない要素に出会うと、プログラミングエラーを送出します。このエラーは、[BE-0542](../BE-0542-web-css-selector-escape-hatch/BE-0542-web-css-selector-escape-hatch-ja.md) が `css` に対して行ったとおり、`SelectorError` と `ValueError` の外に置きます。

`forEach` は、各一致に識別子が必要です。`as` 変数が識別子を保持するためです。そこでの `tag` セレクタは、識別子を持つ要素を絞り込むものとし、識別子のない一致はステップをエラーで止めます。`visual` アサーションの `element` フィールドと `exclude` のマスクも、`tag` を受け付けます。ブロック内のほかのセレクタと同じスナップショットに対して解決します。

設定キー `subject.startWhen` と `hooks.interrupts` もセレクタを取ります。ケイパビリティを持たないプラットフォームでは、設定の読み込みが、そこでの `tag` を拒否します。web では、`startWhen` が `tag` を含むとき、準備完了の待機がタグ付きスナップショットをポーリングします。待機は `tag` を要素ごとの条件と数えるので、要素数を数える方式に戻ることはありません。

### ケイパビリティとプリフライト

新しい `tagSelector` ケイパビリティが、タグ付き照会に印を付けます。宣言するのは web バックエンドだけです。プリフライトは、`within` を含むすべてのセレクタ位置を走査します。`setup`、`cleanup`、`expect` のブロックも走査します。ケイパビリティを持たないバックエンドでは、プリフライトがシナリオを止め、プラットフォーム名を示します。

### 監査とレポート

`tag` だけのセレクタは、`traits` と同じく中程度に格付けします。`id` も持つセレクタは、より強い格付けを保ちます。`index` も持つセレクタは、fragile のままです。レポートには finding の種別 `tag-selector` を足します。チームは、実行をまたいで使用数を数えられます。ドキュメントは、`id` を第一のフィールドと説明します。`tag` は、要素を絞り込む手段、または id を持たない要素に届く手段として説明します。

### Codegen

Playwright の codegen は、`tag` セレクタをタグ名の CSS ロケータとして出力します。`id` フィールドは、同じロケータの属性セレクタとして連結します。`label` と `within` の組のように、ロケータの形で書けない組み合わせもあります。その場合、出力側は印付きの `// TODO` を書きます。XCUITest と UI Automator の出力側は、`tag` が web 専用だと示す印付きの `// TODO` を書きます。`css`、`navigate`、`attribute` については、すでに同じ扱いです。各出力側にユニットテストを書きます。

### 対象外

次は対象外です。

- shadow Document Object Model (DOM) の貫通
- ページ照会が走査しない iframe
- iOS と Android での tag
- 名前空間の接頭辞を持つタグ名

WebView のコンテキスト（[BE-0037](../BE-0037-webview-hybrid-support/BE-0037-webview-hybrid-support-ja.md)）は、独自のセレクタ文法を保ちます。

### ドキュメントとテスト

`docs/reference/scenario/` のセレクタのページが、このフィールドを説明します。`bajutsu/scenario_author_skill/references/` にあるそのコピーも、同時に更新します。ずれるとテストが失敗するからです。`tag` の一致が、可視のすべての要素に及ぶことも書きます。ユニットテストは、文法、一致の規則、`tagOnly` の絞り込みを確かめます。セレクタを取る各場所も確かめます。`tag` を持たないセレクタが `tagOnly` の要素を無視することは、ネガティブテストで確かめます。`make docs-reference` で、`docs/reference/generated/` の出力を再生成します。

## 検討した代替案

- **`css: nav` を使う。**
  `css` は単独でしか書けず、`label` や `within` を並べられない。監査も fragile と格付けする。`css` は、タグでは指せないものに対する最後の手段のままにする。
- **`traits` を広げてタグ名を含める。**
  web バックエンドは、対応づけのないタグを、すでに trait として報告している。ただし、ページ照会が列挙する要素で、`role` 属性を持たないものに限る。対応づけで `a` が `link` に変わるタグもある。trait を広げると、既存の `traits` セレクタが web のすべての要素で何に一致するかが変わる。タグ名には、iOS や Android に対応するものもない。
- **すべてのステップでページ照会を広げる。**
  毎回すべての要素を列挙すると、web の実行がすべて遅くなる。`label` セレクタが見る要素も変わる。タグ付き照会なら、費用を払うのは求めたステップだけである。
- **`id` の中に `role:` や `tag:` の接頭辞を置く。**
  接頭辞は、1 つのフィールドに 2 つの意味を持たせる。`idMatches` もその両方を引き継ぐ。別のフィールドにすれば、監査とスキーマが明快なままである。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [ ] `tag` フィールド、その検証、`css` との排他
- [ ] `tagSelector` ケイパビリティ、プリフライトの検査、web バックエンドのタグ付き照会
- [ ] `Element` の `tag` と `tagOnly` フィールド、一致の規則
- [ ] セレクタを取るすべての場所へのタグ付きスナップショットの振り分け
- [ ] web 以外での `subject.startWhen` と `hooks.interrupts` の設定拒否
- [ ] 監査の格付けと `tag-selector` の finding
- [ ] Codegen：Playwright のロケータと、他の出力側の印付き `// TODO`
- [ ] ドキュメント、テスト、ネガティブテスト付きのデモシナリオ

## 参考

[BE-0542](../BE-0542-web-css-selector-escape-hatch/BE-0542-web-css-selector-escape-hatch-ja.md)：`css` セレクタ。セレクタが現れるすべての位置への振り分けを、この項目が再利用します。

[BE-0543](../BE-0543-web-id-attribute-selector-config/BE-0543-web-id-attribute-selector-config-ja.md)：足した要素の識別子が従う、id 属性のリスト。

[BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion-ja.md)：ページ照会から派生した属性照会。この項目が派生のしかたを写します。

[BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit-ja.md)：セレクタを格付けする監査。

[BE-0037](../BE-0037-webview-hybrid-support/BE-0037-webview-hybrid-support-ja.md)：WebView の設計。独自のセレクタ文法を保ちます。

[BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend-ja.md)：web バックエンドと、正規化したスナップショットによる解決。
