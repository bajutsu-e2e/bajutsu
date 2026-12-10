[English](BE-0525-web-css-selector-escape-hatch.md) · **日本語**

# BE-0525 — 監査対象の最後の手段として、web 専用の CSS セレクタを加える

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0525](BE-0525-web-css-selector-escape-hatch-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0525") |
| 実装 PR | [#2680](https://github.com/bajutsu-e2e/bajutsu/pull/2680) |
| トピック | シナリオ記述機能 |
<!-- /BE-METADATA -->

## はじめに

この項目では、`id` や `label`、role では要素に届かないときに使える `css` セレクタのフィールドを、web のシナリオに加えます。作者は `tap: { css: ".date-picker__day[aria-label='15']" }` のように書きます。ランナーは、標準の Cascading Style Sheets (CSS) セレクタで要素を探します。

このフィールドは `id` と並ぶ手段ではなく、最後の手段です。曖昧さの規則には従います。一致が 0 個、または 2 個以上ならステップは失敗し、理由には個数が入ります。audit は、`css` セレクタをすべて fragile と評価し、レポートに挙げます。ドキュメントは、まず `id` を使うよう案内します。

このフィールドを使えるのは、`tap`、`doubleTap`、`longPress` の 3 つの操作だけです。アサーションと待機では使えません。そのため、アサーションが確かめる要素を `css` が選ぶことはありません。`css` が実行を失敗させるのは、対象が見つからない、曖昧、または覆われているときだけです。

`cssSelector` の capability を広告しないバックエンドでは、preflight でこのフィールドを拒否します。デバイスを借りる前にわかります。この項目で広告するのは、web バックエンドだけです。

## 動機

`data-testid` も HTML の `id` も付けられない要素があります。サードパーティの日付ピッカー、地図、グラフ、リッチテキストエディタは、自分でマークアップを描画します。アイコンだけのボタンには、アクセシブル名がないことも多くあります。この場合、作者が使えるセレクタは今のところ無く、シナリオはそのステップで止まります。

別のツールからテストを移す場合も、同じ壁があります。シナリオはすでに CSS で要素を指しており、最初の実行の前に 1 つずつ id へ書き換える作業が必要になります。

後から確かめられる成果は次のとおりです。アプリを変えずに、サードパーティの部品の中の要素をタップするシナリオが書けます。そのシナリオに `bajutsu audit` をかけると、`css` セレクタが fragile として数えられます。チームは残りの件数を追い、少しずつ減らせます。

このフィールドは id を優先する方針とぶつかります。別の項目にしたのはそのためです。衝突は、コストを見えるようにして抑えます。audit が使用を数え、ドキュメントが使わないよう勧め、一意でない一致は失敗します。

## 詳細設計

**スキーマ。** `Selector` に `css` の文字列を加えます。単独で使うフィールドで、`id`、`label`、`traits`、`value`、`within` との併用は検証で失敗します。2 つのクエリ言語の積集合には、明確な意味がないからです。`index` も拒否します。何番目かで選ぶ方法は、audit がすでに fragile と呼ぶ型だからです。`css` 1 つだけが条件になります。

**`css` を受け付ける場所。** ランナーは、多くのセレクタを共有の照合関数（`base.matches`）で要素のスナップショットと照らし合わせます。スナップショットは意味のあるノードだけを持つので、照合関数は CSS を評価できません。`css` を受け付けるのは、ドライバーが 1 つの点へ解決する `tap`、`doubleTap`、`longPress` です。検査は許可リストで行います。ほかの場所の `css` は、ステップとフィールドを挙げてロード時に失敗します。対象は、ほかのすべての操作のセレクタ（`type`、`scroll`、`swipe`、`drag`、`selectOption` など）、すべてのアサーション、`wait`、`if`、`forEach`、`extract`、`within`、`startWhen` などの config のセレクタです。`base.matches` も、`css` のキーを見たら `SelectorError` のサブクラスの例外を送出します。この一覧から漏れた経路でも、すべての要素に一致せずに失敗させるためです。

**標準の CSS だけ。** ドライバーは、ページ自身の `querySelectorAll` でこのフィールドを解決します。そのため、動かせるのは標準の CSS だけです。Playwright の拡張（`:has-text`、`text=`、`>>`、`xpath=`）は、ロード時に、その構文を名指しするメッセージで失敗します。ブラウザが不正と判断したセレクタは、ブラウザの理由を添えてステップが失敗します。

**解決。** ドライバーは、一致した要素の個数と、最初の矩形を返します。数えるのは、要素のクエリと同じく `display: none` でも `visibility: hidden` でもなく、さらに要素のクエリより厳しく、幅も高さも 0 より大きい要素だけです。これで、個数が Playwright の `visible` とそろいます（コード生成の段落を参照）。隠れた複製が一致を曖昧にすることも、対象になることもありません。一致が 1 個なら先へ進みます。2 個以上ならその場でステップが失敗し、0 個なら下で述べる探索を上限時間まで続けます。どちらの失敗でも、理由には個数とセレクタの文字列が入ります。要素のクエリは意味のあるノードだけを挙げるので、`css` の一致がその一覧に載るとは限りません。そのため、タップは、一致した要素の矩形に対して [BE-0349](../BE-0349-tap-target-hittability-check/BE-0349-tap-target-hittability-check-ja.md) のヒット確認を通して動きます。確認では、解決したのと同じページ内のスクリプトで、ヒットした要素を一致したノード自身と比べます（`target.contains(hit)`）。`identifier` を持たない要素が今使う、矩形とラベルによる代替の判定は使いません。アイコンだけの対象にはラベルがなく、矩形だけでは同じ大きさで重なる要素も通してしまうからです。ランナーのタップの復旧（`bajutsu/common/orchestrator/actions/handlers/gestures.py` の `_tap_with_recovery`）は要素のスナップショットで対象を解決し直すので、`css` セレクタでは動きません。その代わりを、次の段落で述べる上限付きの探索が担います。

**対象を待つ。** `wait` は `css` の対象を指定できないので、タップが自分の対象を待ちます。ドライバーは、見える要素がちょうど 1 つ一致し、その要素が [BE-0349](../BE-0349-tap-target-hittability-check/BE-0349-tap-target-hittability-check-ja.md) のヒット確認を通るまで、または上限時間が過ぎるまで、探索を繰り返します。消えかけのトーストのような覆いは、`id` のタップでのスクロールと再試行の復旧と同じく、タップを失敗させずに遅らせます。上限は、ステップの任意の `timeout`（秒）で決めます。既定値は 10 秒、上限は 60 秒です。`tap` と `doubleTap` はそれ自体が `Selector` で、`longPress` は `sel` に `Selector` を持つので、`timeout` は `Selector` のフィールドにします。スキーマは `timeout` を `css` と一緒のときだけ受け付けます。`Selector._non_empty` は `timeout` を条件に数えないので、`tap: { timeout: 5 }` は検証で失敗します。`timeout` は `base.Selector` に入れません。そのため、どのバックエンドの照合にも、audit の説明にも現れません。`as_selector()` は `timeout` を落とします。ランナーはシナリオのモデルから `timeout` を読み、キーワード引数 `timeout: float | None = None` として `Driver.tap`、`Driver.double_tap`、`Driver.long_press` に渡します。これは protocol 全体のシグネチャの変更なので、どのバックエンドもこの引数を受け取ります。使うのは web ドライバーだけです。ほかのバックエンドには、preflight が `css` を拒否するので `css` のセレクタは届かず、引数は無視します。一致が 0 個のときは、まだ描画されていない可能性があるので待ち続けます。見える一致が 2 個以上になったら、曖昧さの規則に従って、その場でステップが失敗します。上限時間が過ぎたときは、最後の探索の個数を理由に添えて失敗します。一致が 1 個のまま覆われ続けたときは、最後の覆いを名指しする `ElementNotTappable` で失敗します。これは条件待ちなので、`css` のタップの前に `sleep` を置く必要はありません。

**探索の範囲。** `querySelectorAll` は、shadow root にも `<iframe>` にも入りません。最初の版は、最上位のドキュメントだけを探します。どちらかが必要なセレクタは、0 個の一致で失敗します。ドキュメントにもそう書きます。

**capability と preflight。** 新しい `cssSelector` の capability は、[BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion-ja.md) が `elementAttribute` で定めた型に従います。広告するのは web バックエンドだけです。iOS や Android で `css` を使うシナリオは、プラットフォーム名を挙げて preflight で失敗します。この判定は、プラットフォームではなく capability で決めます。iOS や Android の WebView の中にも DOM はあります（[BE-0037](../BE-0037-webview-hybrid-support/BE-0037-webview-hybrid-support-ja.md)）が、この項目では対象外にします。後でその文脈に `cssSelector` を広告させる変更は capability の追加で済み、判定の仕組みは変わりません。

**audit。** tier を決める関数は、`css` を持つセレクタを fragile の tier に置きます。レポートには、シナリオごとの `css` の使用数を加えます。

**コード生成。** Playwright のジェネレーターは `page.locator(<css>).filter({ visible: true })` を出力します。セレクタの文字列は、そのまま埋め込まず、ほかのロケーターと同じ単一引用符の文字列リテラル用のエスケープ（`bajutsu/codegen/playwright.py` の `_ts`）を通します。作者のセレクタには `[aria-label='15']` のように `'` がよく入り、gate は生成したテストのコードを構文解析しないからです。`.filter({ visible: true })` を付けるのは、Playwright の strict モードが、ランナーの数えない隠れた一致まで数えるからです。これで、隠れた複製があっても失敗しません。生成されたロケーターとランナーには 2 つの違いがあります。この項目は 2 つ目を埋めます。Playwright の CSS エンジンは open な shadow root の中まで届きますが、ランナーのエンジンは届きません。そのため、生成されたロケーターのほうが多くの要素に一致することがあります。Playwright の `visible` は幅と高さがどちらも 0 より大きいことを求めますが、要素のクエリは両方が 0 のときだけ要素を除きます。この 2 つ目の差を埋めるため、`css` の解決は個数を数えるときに、幅と高さがどちらも 0 より大きい要素だけを数えます。これで、ランナーと出力するロケーターが「見える」の定義をそろえます。ドキュメントでは shadow root の違いを明記します。XCUITest と UI Automator のジェネレーターは、fail-loudly の規則に沿って例外を送出します。

| 単位 | 内容 |
|---|---|
| 1 | `css` フィールド、排他の検査、受け付ける場所、拡張のロード時の拒否、`base.matches` での `SelectorError` のサブクラスの例外 |
| 2 | 3 つの点操作の Driver プロトコルのキーワード引数 `timeout`、上限付きの探索によるドライバーでの解決、失敗理由の個数、探索の中での一致したノードに対するヒット確認 |
| 3 | capability と preflight |
| 4 | audit の tier とシナリオごとの件数 |
| 5 | Playwright のコード生成と、ほかのプラットフォームでの例外 |
| 6 | 高速なテスト（排他と許可リストによる拒否、`timeout` の規則、`base.matches` の例外、preflight の判定、audit の tier と件数、出力するロケーター）、探索とヒット確認の実際の Chromium でのテスト、英語と日本語のドキュメント |

## 検討した代替案

- **プロダクトに `data-testid` を足す。** チームがマークアップを持っているなら最善です。サードパーティの部品には使えません。
- **`label` や `traits` で指す。** アイコンだけのボタンを拾えず、同じ名前が並ぶと衝突します。
- **Playwright のセレクタエンジンをすべて許す。** `:has-text`、`text=`、`xpath=` を許すと、見えるテキストや構造にシナリオが依存します。決定性の audit は、それを評価できません。標準の CSS なら、面を小さく保てます。
- **すべてのセレクタの場所で `css` を受け付ける。** アサーションと待機のために、すべてのセレクタが通るドライバー側の解決経路が必要になります。最後の手段のためのフィールドに、backend に依存しないコアまで手を入れることになります。壊れやすいセレクタが合否を決めることにもなります。
- **XPath を許す。** 小さなレイアウト変更で壊れます。ほとんどの場面は CSS で足ります。
- **HTML の `id` の項目と 1 つにまとめる。** 2 つはリスクが違います。`id` の一覧は、id を優先する方針を守れる config の選択です。`css` のフィールドは、壊れやすい経路を加えます。項目を分ければ、レビューする人は片方を承認し、もう片方を見送れます。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] `css` フィールド、排他の検査、受け付ける場所、拡張のロード時の拒否、`base.matches` での `SelectorError` のサブクラスの例外
- [x] 3 つの点操作の Driver プロトコルのキーワード引数 `timeout`、上限付きの探索によるドライバーでの解決、失敗理由の個数、探索の中での一致したノードに対するヒット確認
- [x] capability と preflight
- [x] audit の tier とシナリオごとの件数
- [x] Playwright のコード生成と、ほかのプラットフォームでの例外
- [x] 高速なテスト、探索とヒット確認の実際の Chromium でのテスト、英語と日本語のドキュメント

ログ：

- 提案しました。
- [#2680](https://github.com/bajutsu-e2e/bajutsu/pull/2680)、2026-12-01：6 つの単位をすべて 1 つの変更で実装。現在のコードに合わせて、設計の記述から次の 4 点を変更。
  - 受け付ける位置の制限を型で表現。新しいサブクラス `PointSelector` だけが `css` と `timeout` を持ち、通常の `Selector` はどちらのキーも拒否。新しいアクションやアサーションも、一覧を更新せずに `css` を拒否。
  - runner がドライバへ `timeout=` を渡すのは `css` セレクタのときだけ。スキーマが `timeout` を `css` と一緒のときだけ許すため。
  - 読み込み時の検査で、名前の挙がった 4 つ以外の Playwright 構文も拒否。対象は `css=`、`id=`、`internal:` のエンジン指定、先頭の `//`、`:visible` などの疑似クラス。引用符で囲んだ属性値は検査の対象外。
  - 中心がビューポートの外にある対象では、ステップを失敗させる扱いに変更。`id` の tap の既存の判定は当たりとみなすが、そこへのクリックは何にも届かず、`css` の対象は `scroll` ステップでも指定できないため。メッセージには、覆い、`pointer-events: none`、ビューポートの外のどれだったかを記載。

## 参考

- [BE-0037](../BE-0037-webview-hybrid-support/BE-0037-webview-hybrid-support-ja.md)：WebView の項目です。設計では CSS セレクタに触れていますが、文法は `id` / `label` / `traits` のままです。
- [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit-ja.md)：セレクタの安定性を評価する、決定性の audit です。
- [BE-0349](../BE-0349-tap-target-hittability-check/BE-0349-tap-target-hittability-check-ja.md)：タップが再利用する、タップ可能性の確認です。
- [BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion-ja.md)：web 限定の機能を capability と preflight の要件の背後に置いた前例です。
- 兄弟項目 `web-html-id-attribute-selector`：config で選ぶ id の属性です。このフィールドより先に試すものです。
- `bajutsu/analysis/audit/_functions.py`：安定性の段階を決める `_tier` です。
