[English](BE-0523-web-tap-through-owning-label.md) · **日本語**

# BE-0523 — web バックエンドで、対象に関連付けられた label へのタップを当たりとみなす

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0523](BE-0523-web-tap-through-owning-label-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0523") |
| 実装 PR | [#2677](https://github.com/bajutsu-e2e/bajutsu/pull/2677) |
| トピック | Driver & backend architecture |
| 関連 | [BE-0349](../BE-0349-tap-target-hittability-check/BE-0349-tap-target-hittability-check-ja.md), [BE-0373](../BE-0373-xcuitest-refused-tap-descendant-redirect/BE-0373-xcuitest-refused-tap-descendant-redirect-ja.md) |
<!-- /BE-METADATA -->

## はじめに

web バックエンドの `tap` は、解決した要素の中心をクリックします。クリックの前に、その点が要素に当たるかを確かめます。コンポーネントライブラリは、ネイティブの `input` を装飾した `label` の裏に隠すことがあります。ユーザーは `label` を押して操作できますが、確認がシナリオを止めます。

本項目は、そのような `input` を role と名前で指定し、タップできるようにします。要素ツリーは `input` に `label` の名前を付け、確認は `label` への当たりを受け入れます。クリックは `label` に届き、ブラウザーが入力要素へ転送します。置き換えは操作の記録に残します。無関係な要素に覆われた対象は、今までどおり `ElementNotTappable` で止まります。

## 動機

[BE-0349](../BE-0349-tap-target-hittability-check/BE-0349-tap-target-hittability-check-ja.md) は、`tap`、`double_tap`、`long_press` に確認を足しました。別の要素が対象の中心を覆うと、3 つの操作は `ElementNotTappable` で止まります。この規則は、ユーザーが押せないボタンをシナリオが通過することを防ぎます。同時に、コンポーネントライブラリがチェックボックスとラジオに使う作りも止めてしまいます。

ライブラリは、意味付けとフォーカスのためにネイティブの `input` を残します。よくある作りの 1 つは、`input` を透明にし、装飾した `label` を上に描くものです。ユーザーが `label` を押すと、入力要素が切り替わります。

今の web の要素ツリーでは、作者はこの `input` を指定しにくい状態です。要素ツリーは、要素の名前を `aria-label` か要素自身の文字列から取ります。そのため、`label` だけで名前が付いた `input` は名前を持ちません。trait はタグから決まるので、ラジオは `textField` として読まれます。同じページにこうしたラジオが 2 つあると、role と名前では区別できません。

`input` に `data-testid` を付けても、タップは止まります。クリック点が `label` に当たるからです。web ドライバーの確認 `_point_hits` は覆いを報告し、ステップはエラーで止まります。回避策は 2 つありますが、どちらもよい方法ではありません。

- `label` を直接指定する方法：アクセシブル名のない `label` や、同じ文言の `label` が並ぶ場合に使えない
- 座標でのタップに切り替える方法：セレクターと確認を同時に手放す

この停止は誤検知です。ブラウザーは、`label` へのクリックを、その入力要素へのクリックとして定義しています。したがって `label` は、ユーザーにとって意味のある覆いではありません。確認はこの事実を認めるべきです。記録には、`label` を通して押したことを残すべきです。

出荷後に確かめられることは具体的です。シナリオは、コンポーネントライブラリの装飾されたラジオボタンを、role と名前でタップできます。そのステップの操作の記録には、`label` を指す `substitution` トークンが残ります。モーダルの背景の裏にあるボタンは、これまでどおり `ElementNotTappable` で止まります。本当に覆われた対象の振る舞いは変わりません。

## 詳細設計

### 対象範囲は web バックエンドと label に絞る

この問題が起きるのは Playwright バックエンドだけです。`tap` が計算した座標をクリックするため、見た目の層が点と入力要素の間に入ることがあります。XCUITest バックエンドはハンドルを操作します。拒否された容器の扱いは、[BE-0373](../BE-0373-xcuitest-refused-tap-descendant-redirect/BE-0373-xcuitest-refused-tap-descendant-redirect-ja.md) がすでに扱っています。Android バックエンドには同じ作りがありません。

受け入れる当たりは、対象に関連付けられた `label` 要素の 1 種類です。この関連付けは、ブラウザーが正確に定義しています。`HTMLLabelElement.control` は、`for` 属性と、包んでいる `label` の両方を解決します。`label` と、操作できない子孫へのクリックは、その入力要素を起動します。`label` の中のリンクやボタンのような、操作できる子孫へのクリックは違います。その要素自身の動作を起こし、ブラウザーは転送しません。

最初のたたき台は、対象の祖先への当たりも受け入れていました。本項目では受け入れません。クリックを祖先から子孫へ転送するブラウザーの規則はありません。祖先へのクリックは、祖先のハンドラーを動かしますが、対象のハンドラーには届きません。受け入れると、対象に何も起こさない操作でシナリオが通過します。この誤った合格は、[BE-0349](../BE-0349-tap-target-hittability-check/BE-0349-tap-target-hittability-check-ja.md) が防ごうとするものです。祖先は、必要とする作りが計測で見つかるまで含めません。

本項目が扱うのは、この作りのうち、透明な `input` が `label` の下にある形だけです。`input` を画面外に動かしたり、`label` から離れた 1 ピクセルに切り詰めたりするライブラリもあります。その場合、クリック点は `input` 自身の中心で、`label` の上にはありません。今の確認は画面外の点を当たりと読みます。クリックはそのままどこにも届きません。この形に、`label` の中心を狙うような別の設計が要るかは、後述の計測で判断します。

### 要素ツリーで、label の付いた入力要素に名前を付ける

web の要素ツリーを読む `QUERY_JS`（`bajutsu/common/drivers/dom.py`）は、ネイティブの入力要素について 2 点を変えます。

- **名前**：優先順を、`aria-label`、関連付けられた最初の `label` の文字列、要素自身の文字列の順にする。関連付けられた `label` は、`label` を付けられるすべての要素が持つ `el.labels` から得る。`<input>`、`<select>`、`<textarea>` のどれにも同じ規則が届く
- **trait**：`role` 属性のない `checkbox` 型と `radio` 型の `input` は、型を role として報告する。既存の対応表が、Accessible Rich Internet Applications (ARIA) の `role=radio` と同じく `switch` の trait に変換する

これで、シナリオは `tap: { label: "Express shipping", traits: [switch] }` と書けます。ここでは trait が欠かせません。文字列を持つ `label` は、同じ名前を持つ文字列の要素として、要素ツリーにも現れるからです。名前だけでは曖昧になります。原則 2 により、その曖昧さは推測されずエラーになります。

この変更は、タップの経路だけでなく、すべての web シナリオに影響します。`textField` と読まれていたチェックボックスとラジオは、変更後に `switch` と読まれます。関連付けられた `label` を持つネイティブの入力要素は、その `label` の名前を持ちます。テキスト欄、`<select>`、`<textarea>` も含みます。`label` の文字列の要素を名前だけで指定していたセレクターは、入力要素にも一致します。そのため曖昧さのエラーになり、trait か識別子を足す必要があります。古い trait で指定していたシナリオは、セレクターの更新が必要です。新しい名前の規則と trait の変更は、`docs/drivers.md` に記録します。

この読み取りを共有する場所が、ほかに 2 つあります。`BajutsuKit/Sources/BajutsuKit/BajutsuWebView.swift` は、`QUERY_JS` の写しを `queryJS` として持ちます。`tests/test_dom_query_js_sync.py` は 2 つの写しがバイト単位で一致することを確かめ、`make test` で実行されます。Swift 側の写しも同じプルリクエストで変えます。そうすれば、ハイブリッド WebView のブリッジは、Playwright バックエンドと同じ要素にページを対応させ続けます。このブリッジは、`dom.py` の `parse_dom` と役割の対応表で記録を解釈します。そのため、trait と名前の変更は、web シナリオだけでなく iOS のハイブリッド WebView の要素ツリーにも届きます。

### 確認の変更

`_point_hits` は、当たった要素の祖先を順にたどり、対象を探します。ここに、受け入れる経路を 1 つ足します。当たった要素かその祖先が `label` であるとします。その `label` の `control` が対象なら、当たりとみなします。ただし、当たった要素自身か、当たった要素と `label` の間の要素が、対象以外の操作できる要素である場合は受け入れません。操作できる要素とは、`a`、`button`、`input`、`select`、`textarea`、またはウィジェットの `role` を持つ要素です。ブラウザーがそのクリックを転送しないため、今までどおり覆いとして報告します。対象の識別は、今の確認と同じ方法を使います。`data-testid` か、rect とアクセシブル名の一致です。比べる名前は新しい優先順に従うので、確認と要素ツリーは入力要素を同じ名前で呼びます。`_hit_result.py` には、`label` を通した当たりを示すフィールドを足します。

`tap`、`double_tap`、`long_press`、`select_option` は、`_center_checked` を通して確認に届きます。4 つの操作は同時に変わります。`select_option` には、もう 1 つ変更が要ります。確認の後、当たった要素に対して `closest('select')` で `<select>` を探しますが、`label` への当たりでは見つかりません。関連付けられた `label` を通した当たりでは、`label.control` から `<select>` を取ります。`is_tappable` も `_point_hits` を呼ぶので、操作と結果が一致します。`label` へのダブルタップは、ユーザーのダブルクリックと同じく、入力要素を 2 回切り替えます。`disabled` 属性を持つ入力要素は、転送されたクリックを無視します。今の確認はこの状態を見ていないため、本項目の対象外です。

### 操作の記録

ステップは `substitution: owningLabel` を記録します。これは、ドライバーの `actuation` パッケージにある `SUBSTITUTIONS` タプルへの、新しい要素です。トークンは固定の文字列で、シナリオが書いた文字列ではありません。そのため原則 3 を守ります。レポートのバッジと `trace` の時系列の `↷` 印は、置き換えのトークンをすでに表示できます。`docs/evidence.md` には、`soleHittableDescendant` の隣に新しい値を載せます。

新しいトークンに `schemaVersion` の更新が要るかは、実装時に決めます。バージョン 7 が最初のトークンをどう扱ったかと比べて判断します。

### フィクスチャーと計測

主なコンポーネントライブラリが、これらの入力要素をどう組むかは、まだ計測していません。最初の作業は、その計測です。Material、Bootstrap、ヘッドレスコンポーネント系から、1 つずつ選びます。各ライブラリが `input` をどう隠すかと、隠れた `input` の上で `elementFromPoint` が返す要素を記録します。結果から、`label` の規則で足りるかを判断します。

この作業で作るフィクスチャーは、ドライバー適合性のケースにします。

- 正のケース：`label` の下にあるラジオ。
- 負のケース：モーダルの背景の裏にあるボタン。
- 負のケース：別の入力要素の `label` に覆われた `input`。
- 正のケース：`label` の下にある `<select>` を、`select_option` で操作する。
- 負のケース：`label` の中心が、`label` 内のリンクに当たるチェックボックス。

## 検討した代替案

**理由の記入を必須にした `force`。** ステップは `tap: { label: ..., force: { reason: ... } }` のように、`force` に理由を添えて書きます。実行時は、Document Object Model (DOM) 上のクリックを送り、当たりの確認を飛ばします。[BE-0349](../BE-0349-tap-target-hittability-check/BE-0349-tap-target-hittability-check-ja.md) が意図して止める覆われたボタンも通します。そのため、レポートの目立つ印と `audit` の集計が要ります。本項目では見送ります。計測で `label` の規則が届かない作りを見つけたら、その根拠を使って別項目で `force` を設計します。

**対象の祖先への当たりをすべて受け入れる。** 上で退けました。祖先へのクリックは対象に届かないため、合格が誤りになります。

**シナリオで `label` を指定する。** `label` のアクセシブル名が一意な場合に成り立ちます。ただし、ユーザーが頼る role と名前から、シナリオが離れます。

**覆いが消えるまで待つ。** `wait until: { gone }` は、トーストやツールチップを解消できます。構造的な覆いは消えないため、待ちでは解けません。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 主なコンポーネントライブラリで、隠れた `input` 上の当たりの連鎖を計測する。
- [x] label の付いた入力要素に `label` の名前を付け、チェックボックスとラジオを `switch` として報告する。`QUERY_JS` の変更を、同期テストが一致を保つ `BajutsuKit` の `queryJS` にも写す。
- [x] `_point_hits` で、関連付けられた `label` への当たりを受け入れ、新しい結果フィールドを足す。
- [x] `select_option` で、`label.control` から `<select>` を解決する。
- [x] `owningLabel` の置き換えトークンを足し、web ドライバーから記録する。
- [x] ドライバー適合性のフィクスチャーを、正 2 件と負 3 件で足す。
- [x] `docs/drivers.md`、`docs/evidence.md`、`docs/ja/` の対応ページを更新する。

ログを次に記します。

Material 系、ユーティリティクラス系、ヘッドレスコンポーネント系から 1 つずつ選んだライブラリの公開デモページで、隠れた control の中心点を計測しました。

Material 系のライブラリは、包む `label` の中で、アイコンの上に透明な `input` を重ねます。点は `input` 自身に当たるので、確認はもともと通っていました。足りなかったのは名前です。要素ツリーはこのラジオに名前を付けず、`textField` の trait を与えていました。

ユーティリティクラス系のフレームワークのトグルボタンは、`input` を大きさのない形に切り抜き、兄弟の `label for` をその上に置きます。点は `label` に当たり、その `label` は `input` の祖先ではありません。`label` の規則が対象とするのは、この組み方です。

ヘッドレスコンポーネント系のライブラリは、`role=radio` を持つ `button` を描き、`label for` で名前を付けます。点はボタン自身に当たります。`button` も `el.labels` にその `label` を並べるので、要素ツリーはボタンにその `label` の名前を付けるようになりました。

計測したライブラリには、`input` を画面外へ動かすものはありませんでした。そのため `label` の規則で足り、画面外へ動かす組み方に別の設計は要りません。

[#2677](https://github.com/bajutsu-e2e/bajutsu/pull/2677) で 7 つの単位をすべて実装しました。要素ツリーのスクリプトとその `BajutsuKit` の写しは、control に最初の `label` の名前を付け、チェックボックスとラジオを `switch` として報告します。`_point_hits` は、対象自身の `label` を通したヒットを受け入れ、その結果に印を付けます。`select_option` は `label` の control から `<select>` を取ります。新しい `owningLabel` トークンが、アクチュエーション記録で置き換えを示します。web の適合性テストは、正例 2 件と負例 3 件を固定します。ドキュメントは、命名の規則とトークンを説明します。

新しいトークン値に `schemaVersion` の更新は要りません。フィールドを足したのはバージョン 7 で、読み手は一覧にないトークンを不透明な文字列として表示するからです。

## 参考

- [BE-0349](../BE-0349-tap-target-hittability-check/BE-0349-tap-target-hittability-check-ja.md)：本項目が 1 つの場合に限って緩める、押せるかの確認。
- [BE-0373](../BE-0373-xcuitest-refused-tap-descendant-redirect/BE-0373-xcuitest-refused-tap-descendant-redirect-ja.md)：XCUITest バックエンドで `substitution` の記録を導入した項目。
- [HTMLLabelElement.control](https://developer.mozilla.org/ja/docs/Web/API/HTMLLabelElement/control)：`label` と入力要素の関連付けについての、ブラウザーの定義。
