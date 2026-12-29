[English](BE-0542-web-css-selector-escape-hatch.md) · **日本語**

# BE-0542 — 決定性の監査が数える CSS セレクタの抜け道を web シナリオに足す

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0542](BE-0542-web-css-selector-escape-hatch-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0542") |
| 実装 PR | [#2721](https://github.com/bajutsu-e2e/bajutsu/pull/2721)（単位 1〜3）、[#2734](https://github.com/bajutsu-e2e/bajutsu/pull/2734)（単位 4〜8）、[#3359](https://github.com/bajutsu-e2e/bajutsu/pull/3359)（修正：`extract` の中の `css`） |
| トピック | シナリオ記述機能 |
<!-- /BE-METADATA -->

## はじめに

この項目は、web シナリオに `css` というセレクタのフィールドを足します。値は、標準の Cascading Style Sheets (CSS) セレクタを 1 つ書いた文字列です。例は `css: ".date-picker__day[aria-label='15']"` です。このセレクタは、最後の手段として使う抜け道です。要素を 1 つに決める必要があるステップは、一致がちょうど 1 つでなければ失敗します。

決定性の監査は、シナリオの `css` セレクタをすべて不安定な書き方として数えます。そのため、チームは使用数を追えます。web 以外のプラットフォームで `css` を使うシナリオは、デバイスを借りる前のプリフライトで失敗します。

## 動機

web シナリオは、要素を `id`、`label`、`traits` で指せます。ただし、3 つのどれも使えない要素があります。サードパーティの日付ピッカー、地図、グラフ、エディタは、内部の要素を `data-testid` とアクセシブル名のどちらも無しで描画します。チームはそこに足せません。他のツールからテストを移すチームは、CSS セレクタも持ち込みます。最初の実行の前にそれぞれをテスト id へ書き換えるのは、移行を遅くします。

要素を指す第一の方法は、これからも `id` です。テスト id はスタイルの変更に耐えますが、CSS セレクタは耐えません。そのため、抜け道は目立ち、数えられる形でなければなりません。`css` を受け入れるのは、曖昧さの規則と監査が歯止めになる条件のもとだけです。

出荷後に確かめられることは次のとおりです。id、label、区別できるロールのどれも持たない要素を、`css` セレクタ 1 つで、アプリを変えずに操作できます。監査レポートは `css` の使用を 1 件ずつ不安定なセレクタとして挙げ、チームが id に置き換えると件数が減ります。id を持たない要素を操作する web のデモシナリオが、web のエンドツーエンド（E2E）レーンで通ります。

## 詳細設計

### 文法と検証

`css` は `Selector` の文字列フィールドです。`css` を持つセレクタは、`index` を含む他のフィールドを持てません。CSS セレクタは、それだけで必要なことを言い尽くしているからです。シナリオのローダーがこの規則を強制します。ローダーは、セレクタの `within` フィールドの中に置いた `css` も拒否します。`within` はスナップショットに対して解決するので、CSS の文字列を評価できないからです。

```yaml
- tap: { css: ".date-picker__day[aria-label='15']" }
- wait: { for: { css: "#chart canvas" }, timeout: 10 }
- assert:
    - exists: { sel: { css: "#chart canvas" } }
```

### web バックエンドでの解決

web ドライバーは、すべてのセレクタを正規化したスナップショットに対して解決します。ランナーは CSS を解釈しません。そのため `css` セレクタは、ドライバーの中で解決します。新しいドライバーのメソッドは、ページ自身の `document.querySelectorAll` にその文字列を渡し、一致した要素を返します。

メソッドは各一致を、ページのクエリがタグ付きの要素に使うフィールドの規則で、正規化した `Element` に組み立てます。`identifier` は、要素が持つ最初の id 属性の値です。id 属性はデフォルトでは `data-testid` で、姉妹の項目でリストを設定できるようになります。`role` は `role` 属性かタグ名、`label` は `aria-label`、なければ要素の `innerText` です。テキストはページのクエリと同じく、前後の空白を除いて 200 文字で切ります。値と状態のフィールドも同じ規則に従います。ページのクエリが要素を集めるときの絞り込みは適用しません。そのため、ページのクエリが集めない `<canvas>` や属性のない `<div>` にも一致できます。

組み立てた要素なので、タップは他の要素と同じ座標の経路とヒットテストを通ります。メソッドは、ページのクエリと同じ可視性の条件も適用します。`display: none`、`visibility: hidden`、大きさが 0 の要素は、一致に含めません。そのため、`css` セレクタへの `wait` も、他のセレクタと同じく、表示された要素を待ちます。

新しい `cssSelector` ケイパビリティが、このメソッドを示します。広告するのは web バックエンドだけです。他のプラットフォームでの使用は、ケイパビリティの検査によって、デバイスを借りる前のプリフライトで失敗します。検査は、`setup`、`cleanup`、`expect`、ステップ、`if` と `forEach` の本体をたどります。`web:` と `app:` のブロックと、`interrupts` の条件と復旧ステップもたどります。ステップが読むのは、ページのトップレベルの文書です。shadow root と、同一オリジンかクロスオリジンかを問わずすべての iframe は、この項目の対象外です。

操作するステップでは、一致が 0 個または複数なら失敗します。失敗の理由には、CSS の文字列と一致数を書きます。最初の一致をタップすることはありません。`value` や `enabled` のように要素を 1 つ読むアサーションも、同じように失敗します。

ドライバーのメソッド自体は、すべての一致を返します。そのため `negate` 付きの `exists` と `count` のアサーションは、0 個以上の一致数をそのまま読めます。`wait` も今の規則のままで、一致する要素の有無を調べます。

### 標準の CSS だけを許す

ドライバーは、Playwright のロケータエンジンではなく、ブラウザー自身の `querySelectorAll` で文字列を評価します。`:has-text`、`text=`、`>>` のような Playwright 独自の拡張は、ブラウザーが拒否します。失敗の理由には、文字列と構文エラーを書きます。メソッドはこの構文エラーをページの中で捕まえ、セレクタのエラーとして返します。そのため、書き間違いはステップの失敗になります。[BE-0464](../BE-0464-web-navigate-step/BE-0464-web-navigate-step-ja.md) の `navigate` で宛先のアドレスを誤ったときと同じです。ブラウザーの障害として扱う経路には届かないので、実行がデバイスの障害で止まることはありません。この項目は、ツールに CSS のパーサーを足しません。

### セレクタが現れるすべての場所

セレクタを取る場所は、セレクタの `within` フィールドを除いて、すべて `css` を受け付けます。どの場所もスナップショットに対しては解決せず、ドライバーのメソッドで解決します。ステップと `wait` は、このメソッドを自分で呼びます。

アサーションの評価側が受け取るのは、ポーリングで得た要素の一覧で、ドライバーは受け取りません。そのため、評価の途中でドライバーを呼びません。代わりにランナーが、ツリーをポーリングするたびに、ブロック内の `css` セレクタを 1 回の呼び出しで解決します。一致した要素は、[BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion-ja.md) が `attribute` の読み取り結果を渡すのと同じ形で評価側へ渡します。これにより、1 つのブロックの `attribute` 以外の `css` アサーションは、すべて同じページの状態を判定します。`if` と `interrupts` の条件にも、同じ方法で一致を渡します。

次の 7 か所には、それぞれの規則があります。

**`forEach`**：今と同じくすべての一致を順に処理し、一致が 0 個なら 1 回も繰り返しません。メソッドは、最初の繰り返しの前に 1 回だけ呼びます。各一致には、今と同じく identifier が必要です。`vars.<as>` に入るのがその identifier だからです。中のステップは identifier で要素を指し、ほかに指す手段はありません。そのため `forEach` の `css` セレクタは、すでに id を持つ要素を絞り込む用途になります。identifier のない一致があれば、CSS の文字列を示すエラーでステップが失敗します。

**`extract`**：一致はちょうど 1 つ必要で、その要素からプロパティを読みます。メソッドは、ステップが読むツリーと同じ時点で呼びます。

**`scroll`**：`to` と、`scroll` 自身の `within` フィールドについて、1 回スクロールするたびにメソッドを呼び直します。`to` の一致が 0 個ならスクロールを続けます。`to` が複数に一致するか、`within` の一致がちょうど 1 つでなければ、ステップは失敗します。

**`drag`**：一致はちょうど 1 つ必要で、その要素の枠から始点と終点を決めます。`on` を指定した方向指定の `swipe` も同じです。

**`wait` の `until: gone`**：ポーリングのたびにメソッドを呼び、一致がなくなった時点で成立します。

**`visual` の `exclude` の `SelectorRegion`**：ブロックの他の一致と一緒に解決します。一致が 0 個なら何も隠さず、1 個ならその枠を隠し、複数ならアサーションが失敗します。

**`attribute` アサーション**：`read_attributes` が、属性を読むページの呼び出しの中で `css` を解決します（[BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion-ja.md)）。一致はちょうど 1 つ必要です。

config の `subject.startWhen` もセレクタを取ります。今の準備完了の待機は、未知のキーを無視して、要素数を数える判定に切り替えます。web では、この待機がドライバーのメソッドで `css` を解決し、一致があれば成立します。ほかのプラットフォームでは、config のロードが `css` を拒否します。そうしたターゲットの `hooks.interrupts` に書いた `css` も、config のロードで拒否します。プリフライトはシナリオだけを読むからです。[BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion-ja.md) も、同じ理由で `attribute` をそこで拒否しています。

ステップ、`wait`、アサーション、`if` と `interrupts` の条件、7 か所を、テストで確かめます。web の `startWhen` と、ほかのプラットフォームでの拒否もテストします。共有の `matches` も `css` のキーで例外を出すので、見落とした場所はエラーで止まります。例外は、`SelectorError` と `ValueError` のどちらでもない、プログラムの誤りを示す型にします。一部の呼び出し元は、この 2 つを不一致や一時的な失敗として扱い、誤りを隠してしまうからです。今の `matches` は未知のキーを無視するため、そのような場所の `css` セレクタはすべての要素に一致してしまいます。

### 監査とレポート

監査は、`css` を持つセレクタを fragile の階層に置き、`css-selector` という専用の指摘の種類を付けます。今の監査がたどるのはステップと `expect` だけで、その中でも読まないフィールドがあります。たどる範囲を、`setup`、`cleanup`、`interrupts` の条件と復旧ステップに広げます。テキスト編集のステップ、`selectOption`、`web:` と `app:` のブロックもたどります。`visual.element` と、`visual` の `exclude` のマスクも対象にします。広げた範囲を使うのは `css-selector` の指摘だけです。他のセレクタの評価、安定度、カバレッジマップ（[BE-0050](../BE-0050-e2e-coverage-map/BE-0050-e2e-coverage-map-ja.md)）は、今と変わりません。監査は config を読まないので、`subject.startWhen` の `css` は件数に含みません。監査レポートとそのサマリーがこの指摘を数えるので、チームは実行をまたいで件数を追えます。ドキュメントでは、`css` を最後の手段として説明し、`id` を案内します。

### Codegen

Playwright の codegen は、`css` セレクタを `page.locator(...)` として出力します。文字列は TypeScript 向けにエスケープします。生成したテストは、実行と食い違うことがあります。Playwright の CSS エンジンは、開いた shadow root の中も探し、隠れた要素も数えるからです。この違いはドキュメントに書きます。今の codegen には `css` の分岐がないので、原因を `idMatches` と誤って書いた `// TODO` を出力してしまいます。XCUITest と UI Automator の出力側は、`css` が web 専用だと示す `// TODO` を書きます。プリフライトが web 以外で拒否する `navigate` と `attribute` にも、今は同じように `// TODO` を書いています。各出力側を、ユニットテストで確かめます。

### 対象外

XPath、shadow Document Object Model (DOM) の貫通、iframe、`within` の中の `css`、iOS と Android での `css` は、対象外です。WebView のコンテキスト（[BE-0037](../BE-0037-webview-hybrid-support/BE-0037-webview-hybrid-support-ja.md)）は、独自のセレクタの文法を保ちます。

## 検討した代替案

**XPath も許す。** 壊れやすく、CSS でほとんどの場面を賄えます。

**Playwright のセレクタエンジンを使い、`:has-text` や `text=` も許す。** エンジンは、共有の解決の中核を迂回して一致を判定します。web バックエンドは、これを意図して避けています。

**`id` 属性の config の項目と一緒にする。** あちらは、既存の id の規則の中での設定の切り替えです。こちらは、新しい種類のセレクタと、方針の例外を足します。リスクが違い、片方だけを先に出せます。

**製品側に `data-testid` を足す。** 最善で、ドキュメントでもそう書きます。ただし、サードパーティの部品には届きません。

**`label` や `traits` で指す。** アクセシブル名のない要素や、同じ名前が並ぶ行は、曖昧なままです。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] `css` フィールド、排他の規則、`within` の中での禁止
- [x] `cssSelector` ケイパビリティ、プリフライトでのプラットフォーム検査、web バックエンドのドライバーメソッド
- [x] ステップ、`wait`、アサーションでの振り分けと、それぞれのテスト
- [x] 個別の規則を持つ 7 か所での振り分けと、`matches` の `css` ガード
- [x] `subject.startWhen` の web での解決と、ほかのプラットフォームでの config ロード時の拒否（`hooks.interrupts` も含む）
- [x] fragile 階層の指摘 `css-selector` と、レポートでの集計
- [x] Codegen：`css` 用の Playwright ロケータと、他の出力側での `// TODO`
- [x] 両言語のドキュメントとデモシナリオ

ログ：

- 提案。
- [#2721](https://github.com/bajutsu-e2e/bajutsu/pull/2721)、2026-12-02：単位 1〜3 を出荷しました。[BE-0525](../BE-0525-web-css-selector-escape-hatch/BE-0525-web-css-selector-escape-hatch-ja.md) の後のツリーに合わせて、設計の文面から 3 点を変えています。
  - `css` を持つのは `ElementSelector` で、[BE-0525](../BE-0525-web-css-selector-escape-hatch/BE-0525-web-css-selector-escape-hatch-ja.md) の `PointSelector` は `timeout` だけを持ちます。通常の `Selector` は引き続き `css` を拒否するので、位置が `css` を受け付けるには、その型を宣言します。
  - ポイント操作は、[BE-0525](../BE-0525-web-css-selector-escape-hatch/BE-0525-web-css-selector-escape-hatch-ja.md) の `timeout` と当たり判定つきのポーリングをそのまま使います。`css` のテキスト入力対象や `selectOption`、`pinch`、`rotate` も、同じポーリングを使い回します。
  - 「見える」の条件は、幅と高さがともに 0 より大きいことです。これは [BE-0525](../BE-0525-web-css-selector-escape-hatch/BE-0525-web-css-selector-escape-hatch-ja.md) の規則で、要素クエリの条件より厳しくなっています。
- [#2734](https://github.com/bajutsu-e2e/bajutsu/pull/2734)、2026-12-03：単位 4〜8 を出荷し、この項目を完了しました。設計の文面から 4 点を変えています。
  - `clear` も `css` を受け付けます。`delete` と同じテキスト入力の対象だからです。`visual.element`、`setPickerValue`、`handleSystemAlert`、`web:` ブロックの `within` は、通常の `Selector` のままです。
  - `CssSelectorUnsupported` は `RuntimeError` で、`SelectorError` と `ValueError` のどちらにも属しません。
  - `fake` プラットフォームは `cssSelector` を宣言しないので、`fake` ターゲットは設定の読み込み時に、`startWhen` と `hooks.interrupts` の `css` を拒否します。
  - `css-selector` の finding の報告と集計は、型付きの走査 1 つに任せました。2 つ目の走査を段階評価の走査と相殺すると、ある出現を隠したり重複させたりするためです。
- [#3359](https://github.com/bajutsu-e2e/bajutsu/pull/3359)、2026-12-28：`extract` の中の `css` セレクタにあった 2 つの不具合を直しました。どちらも #2734 の後に積んだコミットで、マージされないまま残っていたものです。extract は、settle のポーリングが合意した値ではなく、再度問い合わせた時点でページが持っていた値を束縛していました。また `find_css` が `extract` のマッピングをたどっておらず、プリフライトと config のロード、codegen がそこにある `css` セレクタを見落としていました。

## 参考

[BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend-ja.md)：web バックエンドと、正規化したスナップショットによる解決。

[BE-0037](../BE-0037-webview-hybrid-support/BE-0037-webview-hybrid-support-ja.md)：WebView の設計。セレクタの文法は `id`、`label`、`traits` のままです。

[BE-0525](../BE-0525-web-css-selector-escape-hatch/BE-0525-web-css-selector-escape-hatch-ja.md)：`tap` / `doubleTap` / `longPress` 向けに出荷済みの `css` フィールド。この項目はそれを広げます。

[BE-0050](../BE-0050-e2e-coverage-map/BE-0050-e2e-coverage-map-ja.md)：監査とセレクタの走査を共有するカバレッジマップ。

[BE-0464](../BE-0464-web-navigate-step/BE-0464-web-navigate-step-ja.md)：`navigate` の誤ったアドレスをステップの失敗にした先例。

[BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit-ja.md)：セレクタを評価する監査。

[BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion-ja.md)：ケイパビリティの背後に web 専用のドライバーメソッドを置いた先例。

web ターゲットが id として扱う HTML 属性を選べるようにする、姉妹の項目。
