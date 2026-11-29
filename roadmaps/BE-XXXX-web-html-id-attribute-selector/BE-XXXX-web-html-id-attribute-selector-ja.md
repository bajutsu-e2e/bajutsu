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

変更後に確かめられることがあります。`data-testid` を持たないアプリで、ターゲットが `idAttributes` に `id` を挙げれば、`id:` セレクタだけでタップとアサーションのシナリオが通ります。

この違いはアプリごとのものなので、config に置きます（prime directive 3）。セレクタの文法、ランナー、ほかのプラットフォームには手を入れません。

## 詳細設計

**config。** `subject.idAttributes` は属性名の一覧で、前から順に見ます。デフォルト値は `[data-testid]` です。スキーマは web ターゲットでだけこのキーを受け付けます。ほかのプラットフォームでは、受け付けるフィールドを列挙する未知キーのエラーで検証に失敗します。各要素は有効な HTML の属性名でなければなりません。空の一覧と重複は、ロード時に拒否します。

**識別子の読み取り。** 要素の記録を作るページ内のクエリは、`identifier` を次のように計算します。一覧のうち、その要素が持つ最初の属性の値です。要素の記録は `identifier` という 1 つのフィールドを保ちます。そのため、セレクタの照合、audit、カバレッジのレポートは変更なしで動きます。Playwright ドライバーは、`QUERY_JS` をパラメーター化したコピーを導出し、この一覧を渡します。BE-0466 で `ATTRIBUTE_QUERY_JS` を導出したのと同じ方法です。ドライバーが実行するすべての走査がこの一覧を受け取ります。メインのクエリ、属性を読むクエリ（`ATTRIBUTE_QUERY_JS`）、`bajutsu/common/drivers/playwright/_functions.py` の 2 つの iframe 用の走査（`_FRAME_QUERY_JS`、`_FRAME_ATTRIBUTE_QUERY_JS`）です。これで、タップ、`attribute` アサーション、iframe の中で、`id` が同じように解決されます。`QUERY_JS` と、その BajutsuKit の WebView 側の写しは変えません。Playwright のタップ経路のヒット判定（`bajutsu/common/drivers/playwright/playwright_driver.py` の `_point_hits`）は、現在 `[data-testid=…]` で対象を探します。一覧の属性を同じ順序で試す必要があります。そうしないと、`id` で識別された要素が、覆われていないのに覆われていると報告されます。

**クエリが挙げる要素。** 現在のクエリは、`[data-testid]`、操作用のタグ、`[role]` に一致する要素を挙げます。一覧に属性が入っているときは、その属性を持つ要素も挙げます。ただし、条件が 1 つあります。要素が自分でテキストノードを持つか、操作用のタグか `[role]` に一致することです。自分のテキストを持つ `<span id="total">` は指定できるようになり、現在の `staticText` への正規化も保ちます。そのため、オプトインしても `traits` の一致は変わりません。こうした要素にも、テキストの走査に今ある除外が働きます。操作用の要素の中にある要素と、ラベルが最も近い挙げられた祖先と同じ要素は挙げません。そのため `<button aria-labelledby="l"><span id="l">Save</span></button>` では button だけが挙がり、`label: Save` は一意のままです。`<div id="actions"><button>Save</button></div>` のように、`id` を持っていても自分のテキストを持たないコンテナは挙げません。挙げると子孫のテキストがラベルになり、既存の `label: Save` が曖昧になるからです。

**1 つの要素に両方の属性があるとき。** 一覧にある 2 つの属性を、異なる値で持つ要素では、最初の属性の値が識別子になります。2 つ目の値には一致しません。こうして `identifier` を 1 つの値に保ちます。2 つ目の値が必要なシナリオは、一覧の順序を入れ替えます。

**曖昧さ。** 1 つの `id` に 2 つの要素が一致するとき、たとえば `data-testid` で 1 つ、`id` で 1 つのときは、曖昧としてステップが失敗します。失敗の理由には、一致した数がすでに入ります。

**オーサリングの面。** カバレッジと audit は同じ記録から識別子を読むので、変更なしで新しい id を扱えます。Playwright のコードジェネレーターは、ターゲットの `idAttributes` を受け取ります。`id` と `idMatches` では、一覧の属性ごとに 1 つずつ、カンマで連ねた属性セレクタに対する `page.locator()` を出力します（たとえば `[data-testid="checkout"], [id="checkout"]:not([data-testid])`）。各項目は前に挙げた属性を除外するので、ロケーターはランナーと同じく最初に持つ属性を優先します。デフォルトの一覧では `getByTestId` を保ちます。

**対象外。** CSS セレクタは別の項目です。id を優先する方針とぶつかり、固有の audit の規則も持つからです。どちらの項目も、もう一方を必要としません。

| 単位 | 内容 |
|---|---|
| 1 | config のキー、検証、デフォルト値 |
| 2 | 一覧から計算する識別子、広げたクエリの集合、一覧に従うヒット判定、iframe を含むすべての走査で |
| 3 | Playwright のコードジェネレーターが一覧を受け取り、属性ロケーターを出力する |
| 4 | 実際の Chromium でのテスト（両方の属性、曖昧さ、`id` だけを持つ要素、`id` を持つテキスト要素で trait が変わらないこと、テキストを持たない `id` 付きコンテナが挙がらないこと、button の中のラベル用 span が挙がらないこと） |
| 5 | 英語と日本語のドキュメント |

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
- [ ] 一覧から計算する識別子、広げたクエリの集合、一覧に従うヒット判定、iframe を含むすべての走査で
- [ ] Playwright のコードジェネレーターが一覧を受け取り、属性ロケーターを出力する
- [ ] 実際の Chromium でのテスト
- [ ] 英語と日本語のドキュメント

## 参考

- [BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend-ja.md)：web バックエンドです。id の規約を `data-testid` に定めました。
- 兄弟項目 `web-css-selector-escape-hatch`：CSS セレクタです。id を優先する方針とぶつかるため、分けました。
- `bajutsu/common/drivers/dom.py`：`identifier` を計算するページ内のクエリです。
- `bajutsu/common/config/schema/platform/_shared.py`：`idNamespaces` を subject に宣言している場所です。
