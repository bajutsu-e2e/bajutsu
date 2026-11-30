[English](BE-XXXX-web-html-id-attribute-selector.md) · **日本語**

# BE-XXXX — config で選んだ属性を使い、web の要素を HTML の id 属性で指定する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-XXXX](BE-XXXX-web-html-id-attribute-selector-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **承認済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| トピック | シナリオ記述機能 |
<!-- /BE-METADATA -->

## はじめに

この項目では、web ターゲットの `id` セレクタが読む HyperText Markup Language (HTML) の属性を、config で選べるようにします。ターゲットの config に `subject.idAttributes: [data-testid, id]` と書きます。デフォルト値は `[data-testid]` のままなので、既存の config の挙動は変わりません。

この一覧があると、`id: checkout` は `data-testid` が `checkout` の要素にも、HTML の `id` が `checkout` の要素にも一致します。`data-testid` を付けていないアプリでも、アプリを変えずにシナリオから操作できます。

曖昧さの規則は変わりません。2 つの要素が一致したときは、片方を押さずにステップが失敗します。

## 動機

既存の web アプリに Bajutsu を導入するとき、すべての要素に `data-testid` が付いていることはまれです。付けるにはプロダクトを変える必要があり、テストを書く側が最初のシナリオの前に変えられるとは限りません。一方、アプリには HTML の `id` 属性が付いています。HTML の仕様は、`id` が文書内で一意であることを求めています。この一意性は、曖昧なセレクタは失敗させるという規則とよく合います。

現在の web ドライバーは、`id` 属性を要素の検索に使いません。ほかの要素を覆っている要素を、失敗メッセージで名指しするときに使うだけです。`data-testid` を足せない作者は、`label` や `traits` に頼ることになります。この 2 つは、同じ名前が並ぶと衝突し、アクセシブル名のない要素を拾えません。

後から確かめられる成果は次のとおりです。`data-testid` を持たないアプリで、ターゲットが `idAttributes` に `id` を挙げれば、`id:` セレクタだけでタップとアサーションのシナリオが通ります。

この違いはアプリごとのものなので、config に置きます（prime directive 3）。セレクタの文法、ランナー、ほかのプラットフォームには手を入れません。

## 詳細設計

**config。** `subject.idAttributes` は属性名の一覧で、前から順に見ます。デフォルト値は `[data-testid]` です。スキーマは web ターゲットでだけこのキーを受け付けます。ほかのプラットフォームでは、受け付けるフィールドを列挙する未知キーのエラーで検証に失敗します。各要素は有効な HTML の属性名でなければなりません。空の一覧と重複は、ロード時に拒否します。

**識別子の読み取り。** 要素の記録を作るページ内のクエリは、`identifier` を次のように計算します。一覧のうち、その要素が持つ最初の属性の値です。要素の記録は `identifier` という 1 つのフィールドを保ちます。そのため、セレクタの照合、audit、カバレッジのレポートは変更なしで動きます。Playwright ドライバーは、`QUERY_JS` をパラメーター化したコピーを導出し、この一覧を渡します。BE-0466 で `ATTRIBUTE_QUERY_JS` を導出したのと同じ方法です。ドライバーが実行するすべての走査がこの一覧を受け取ります。メインのクエリ、属性を読むクエリ（`ATTRIBUTE_QUERY_JS`）、`bajutsu/common/drivers/playwright/_functions.py` の 2 つの iframe 用の走査（`_FRAME_QUERY_JS`、`_FRAME_ATTRIBUTE_QUERY_JS`）です。これで、タップ、`attribute` アサーション、iframe の中で、`id` が同じように解決されます。`QUERY_JS` と、その BajutsuKit の WebView 側の写しは変えません。Playwright のタップ経路のヒット判定（`bajutsu/common/drivers/playwright/playwright_driver.py` の `_point_hits`）は、現在 `[data-testid=…]` で対象を探します。クエリと同じく、最初に持つ属性を優先する規則を適用する必要があります。そのため、一覧の各属性の条件は、前に挙げた属性を除外します（`[id="x"]:not([data-testid])`）。下で述べる生成ロケーターと同じ形です。除外せずに属性を試すと、前の属性で別の値の識別子を持つ祖先を受け入れ、覆われたタップをヒットと報告します。後の属性を試さないと、逆に `id` で識別された要素を、覆われていると報告します。

**クエリが挙げる要素。** 現在のクエリは、`[data-testid]`、操作用のタグ、`[role]` に一致する要素を挙げます。要素に届く道は 2 つあります。タグのある要素は `QUERY_JS` のタグ付きの分岐を通ります。この分岐は `data-testid` を `identifier` に読み、タグか role を trait にし、テキストの走査の除外はどれも行いません。自分のテキストを持つがタグのない要素は、テキストの分岐を通ります。この分岐は `text: true` を設定し（そのため `_to_element` が trait を `staticText` に正規化します）、操作用の要素の中にある要素と、ラベルが最も近い挙げられた祖先と同じ要素を除き、今は `identifier: null` を固定で入れます。タグ付きのセレクタ `sel` に一覧の属性を足すと、id を持つテキスト要素がすべてタグ付きの分岐に移ります。trait は `span` になり、`<button aria-labelledby="l"><span id="l">Save</span></button>` では span も挙がって、`label: Save` が曖昧になります。この設計は `sel` に属性を足しません。代わりに、テキストの分岐に 3 つ目の記録の形を与えます。テキストの分岐が、要素の持つ最初の一覧の属性を `identifier` に読み、`text: true` は保ちます。そのため、`staticText` への正規化と 2 つの除外は今のまま働きます。どの要素も、通る分岐は変わらず、挙がる要素の集合も今と同じです。操作用のタグか `[role]` に一致する要素はタグ付きの分岐がすでに挙げており、この分岐も `data-testid` だけでなく、最初の一覧の属性を `identifier` に読みます。自分のテキストを持つ `<span id="total">` は指定できるようになり、`staticText` も保つので、オプトインしても `traits` の一致は変わりません。上の button の例では button だけが挙がり、`label: Save` は一意のままです。`<div id="actions"><button>Save</button></div>` のように、`id` を持っていても自分のテキストを持たないコンテナは挙げません。挙げると子孫のテキストがラベルになり、既存の `label: Save` が曖昧になるからです。

**1 つの要素に両方の属性があるとき。** 一覧にある 2 つの属性を、異なる値で持つ要素では、最初の属性の値が識別子になります。2 つ目の値には一致しません。こうして `identifier` を 1 つの値に保ちます。2 つ目の値が必要なシナリオは、一覧の順序を入れ替えます。

**由来の記録。** 要素の記録に、`identifier` を与えた属性の名前を表す `identifierSource` を加えます。このフィールドは、`crossOriginFrame` と同じく `Element` の TypedDict で `NotRequired` にします。そのため、iOS や Android のように規約が 1 つのバックエンドは、このフィールドを設定しません。HTML の `id` は `data-testid` とは違うので、由来を使う処理が 2 つあります。

`doctor.score` は、`id_coverage` と `namespace_conformance` を、`data-testid` 以外の属性を `identifierSource` に持つ id を除いて計算します。`identifierSource` のない id は、これまでどおり数えます。除いた id を持つ操作可能な要素は `actionable` に残り、id のない要素として数えます。そのため `with_id` を下げ、`missing_id` に載ります。クロスオリジンの要素のように取り除くことはしません。スコアは引き続き `idCoverageOk` と `idCoverageFail` のしきい値に対する `data-testid` の付与率を測り、`checkout` のような HTML の `id` が名前空間の外と数えられることもありません。`duplicates` は、すべての識別子を数え続けます。由来に関係なく、識別子が重なればセレクタは曖昧になるからです。

静的な `audit` はシナリオだけから評価するので、`id` がどの属性に一致するかを知ることができず、`id` を stable と評価し続けます。既定でない一覧を持つ web ターゲットでは、ステップのランナーが操作の前に `driver.query()` を 1 回取り、操作のセレクタを `base.resolve_unique` で解決し直します。一致した要素の `identifierSource` を、セレクタごとに `StepOutcome` の新しい対応表へ記録し、マニフェストにも載せます。この解決は記録のためだけにあります。`css` を持つセレクタは解決しません。共有の照合は `css` を拒否し（兄弟の項目 `web-css-selector-escape-hatch`）、記録する `identifierSource` もないからです。`SelectorError` は握りつぶして、そのセレクタの由来は記録しません。属性の読み取りが `SelectorError` を送出せずに返すのと同じです。そのため、操作自体が通るステップを、この解決が失敗させることはありません。スナップショットは、操作が解決する時点とは別の時点のものです。記録される由来は、その時点の要素のものであり、実際にタップした要素とは違うことがあります。Driver のプロトコルは変えず、ほかのターゲットではクエリは増えません。アサーションはすでに `_resolve_one` で解決するので、`AssertionResult` はそこから由来を受け取ります。`RepeatReport` には `findings` の一覧を加えます。`audit --repeat` は、`data-testid` 以外の属性で解決した `id` セレクタごとに、`moderate-selector` の指摘をそこへ加えます。`:r3:` のような DOM の `id` は、フレームワークがリリースのたびに作り直すことがあるからです。この指摘は、決定的かどうかの判定とは別に扱います。`repeat_diff` は決定的と判定して早く返す経路でも指摘を埋め、由来の対応表はステップのシグネチャに含めません。由来の違いが、結果の食い違いと数えられることはありません。静的な評価にはこれが見えないことを、ドキュメントに書きます。

**曖昧さ。** 1 つの `id` に 2 つの要素が一致するとき、たとえば `data-testid` で 1 つ、`id` で 1 つのときは、曖昧としてステップが失敗します。失敗の理由には、一致した数がすでに入ります。

**オーサリングの面。** カバレッジと audit は同じ記録から識別子を読むので、変更なしで新しい id を扱えます。Playwright のコードジェネレーターは、ターゲットの `idAttributes` を受け取ります。`id` と `idMatches` では、一覧の属性ごとに 1 つずつ、カンマで連ねた属性セレクタに対する `page.locator()` を出力します（たとえば `[data-testid="checkout"], [id="checkout"]:not([data-testid])`）。各項目は前に挙げた属性を除外するので、ロケーターはランナーと同じく最初に持つ属性を優先します。各属性の値は `_css_attr_value` を通し、カンマで連ねた完成後のセレクタは `_ts` を通します。そのため、`page.locator()` の引数に作者の文字列がそのまま入ることはありません。`"` や `\` を含む id でも、構文として正しいロケーターを出力します。デフォルトの一覧では `getByTestId` を保ちます。

**対象外。** CSS セレクタは別の項目です。id を優先する方針とぶつかり、固有の audit の規則も持つからです。どちらの項目も、もう一方を必要としません。

| 単位 | 内容 |
|---|---|
| 1 | config のキー、検証、デフォルト値 |
| 2 | タグ付きの分岐とテキストの分岐の両方で一覧から計算する識別子（どの要素も分岐は変わらない）、一覧に従うヒット判定、iframe を含むすべての走査で |
| 3 | Playwright のコードジェネレーターが一覧を受け取り、属性ロケーターを出力する。属性の値とセレクタをエスケープする |
| 4 | config の検証、派生させたページ内クエリへの属性一覧の受け渡し（最初に持つ属性を選ぶ処理はページ内で動くので、下の実際の Chromium でのテストで確かめます）、`doctor` の由来による採点、`audit --repeat` の由来の指摘、生成するロケーターの高速なテスト。実際の Chromium でのテスト（両方の属性、曖昧さ、`id` だけを持つ要素、`id` を持つテキスト要素で trait が変わらないこと、テキストを持たない `id` 付きコンテナが挙がらないこと、button の中のラベル用 span が挙がらないこと、`staticText` の trait セレクタが、テキストを持つ `<span id>` を今も解決すること、`data-testid="y" id="x"` を持つ祖先へのヒットが覆われていると報告されること） |
| 5 | `Element` の `identifierSource`、操作前の解決し直しと `StepOutcome` の対応表、`AssertionResult` の由来、`doctor` の由来による採点、`RepeatReport` の `findings` |
| 6 | 英語と日本語のドキュメント |

## 検討した代替案

- **プロダクトに `data-testid` を足す。** チームがマークアップを持っているなら、これが最善です。サードパーティの部品や、テスト側から触れない画面には使えません。
- **HTML の `id` を常に id として扱う。** 単純ですが、既存の web シナリオすべての解決の仕方が変わります。`id` が自動生成されるページで、これまで一致しなかったセレクタに一致し始めます。オプトインの一覧なら、今の実行は変わりません。
- **`label` や `traits` で指す。** 同じ名前が並ぶと衝突し、アクセシブル名のない要素を拾えません。安定した名前を持つ要素には、引き続きこちらが適しています。
- **`htmlId` のような新しいセレクタのフィールド。** 共有の文法に web 専用の語が入ります。config の一覧なら、文法はプラットフォームをまたいで 1 つのままです。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [ ] config のキー `subject.idAttributes`、その検証、デフォルト値
- [ ] タグ付きの分岐とテキストの分岐の両方で一覧から計算する識別子（どの要素も分岐は変わらない）、一覧に従うヒット判定、iframe を含むすべての走査で
- [ ] Playwright のコードジェネレーターが一覧を受け取り、属性ロケーターを出力する。属性の値とセレクタをエスケープする
- [ ] 高速なテストと、実際の Chromium でのテスト
- [ ] `Element`、`StepOutcome`、`AssertionResult` の `identifierSource`、`doctor` の由来による採点、`RepeatReport` の `findings`
- [ ] 英語と日本語のドキュメント

## 参考

- [BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend-ja.md)：web バックエンドです。id の規約を `data-testid` に定めました。
- 兄弟項目 `web-css-selector-escape-hatch`：CSS セレクタです。id を優先する方針とぶつかるため、分けました。
- `bajutsu/common/drivers/dom.py`：`identifier` を計算するページ内のクエリです。
- `bajutsu/common/config/schema/platform/_shared.py`：`idNamespaces` を subject に宣言している場所です。
