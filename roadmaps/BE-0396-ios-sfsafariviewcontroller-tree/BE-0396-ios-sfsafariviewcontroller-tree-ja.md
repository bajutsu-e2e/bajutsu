[English](BE-0396-ios-sfsafariviewcontroller-tree.md) · **日本語**

# BE-0396 — SFSafariViewController の要素ツリーを、それを描くプロセスから読む

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0396](BE-0396-ios-sfsafariviewcontroller-tree-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0396") |
| 実装 PR | [#1742](https://github.com/bajutsu-e2e/bajutsu/pull/1742) |
| トピック | プラットフォーム対応 |
| 関連 | [BE-0037](../BE-0037-webview-hybrid-support/BE-0037-webview-hybrid-support-ja.md)、[BE-0105](../BE-0105-xcuitest-single-snapshot-query/BE-0105-xcuitest-single-snapshot-query-ja.md)、[BE-0316](../BE-0316-ios-permission-alert-step/BE-0316-ios-permission-alert-step-ja.md)、[BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend-ja.md) |
<!-- /BE-METADATA -->

## はじめに

`SFSafariViewController` は、ログインページや利用規約、ヘルプ記事を表示するために iOS アプリが開く
アプリ内ブラウザです。Apple はこの画面を別プロセス（`com.apple.SafariViewService`）で描いています。
そして iOS 26 からは、XCUITest ランナーがテスト対象アプリに対して取るアクセシビリティの
スナップショットが、そのプロセス境界で打ち切られるようになりました。

そのため、アプリ内ブラウザを開いたシナリオには空の画面しか見えません。ページの内容もブラウザのクロームも現れず、待つ対象もタップする対象もありません。このフローはまったく駆動できない状態でした。

この項目の貢献は 2 つあります。1 つは、ブラウザのサブツリーを、それを所有するプロセスの
アプリケーションハンドルから読むことです。
[BE-0316](../BE-0316-ios-permission-alert-step/BE-0316-ios-permission-alert-step-ja.md) が
SpringBoard の権限プロンプトをすでに読んでいるのと同じやり方で読み、そのサブツリーを `/elements` の
応答に合流させます。これによって、ブラウザのコントロールも描画済みのページも、ふつうの要素として
シナリオに届きます。もう 1 つは、iOS のバージョン間で名前が異なる唯一のクロームを正規化することです。
これで 1 つのシナリオファイルが両方のバージョンで動きます。プロトコルの変更もホスト側の変更も
ありません。ランナーが返すツリーは 1 本のままで、既存のアクションとアサーションはそのまま
ブラウザの要素に効きます。

## 動機

問題は「XCUITest からブラウザが見えないこと」ではありません。ランナーが使っている**唯一の取得経路**が、
プロセス境界を越えなくなったことです。ローカルのページを `SFSafariViewController` で開くプローブ
アプリを使い、Xcode 26.6 で実測しました。

| 取得経路 | iOS 18.6 | iOS 26.5 |
|---|---|---|
| `app.snapshot()`（ランナーのクエリ。[BE-0105](../BE-0105-xcuitest-single-snapshot-query/BE-0105-xcuitest-single-snapshot-query-ja.md)） | ブラウザのサブツリー全体 | **remote view の境界で打ち切られる** |
| `app.debugDescription` | ブラウザのサブツリー全体 | ブラウザのサブツリー全体 |
| `XCUIApplication(bundleIdentifier: "com.apple.SafariViewService").snapshot()` | ブラウザのサブツリー全体 | ブラウザのサブツリー全体 |

[BE-0105](../BE-0105-xcuitest-single-snapshot-query/BE-0105-xcuitest-single-snapshot-query-ja.md) は、
属性ごとに XCUITest の往復を繰り返す代わりに、画面ごとに `app.snapshot()` を 1 回だけ取る形へ
クエリを変えました。1 画面あたりおよそ 600 往復を 1 往復に減らしたわけで、これを手放す選択肢は
ありません。したがってブラウザのツリーは別の場所から取る必要があります。そしてサービス自身の
ハンドルは、両方の iOS バージョンで、1 往復で、アプリと同じ座標系のまま、完全なツリーを返します。

設計を決めた事実がさらに 2 つあります。1 つ目は、ブラウザが描画済みのページを Document Object
Model（DOM）ではなくアクセシビリティツリーとして公開することです。ページの見出しやリンク、ボタンは、
表示テキストで指定できるふつうの要素として届きます。
[BE-0037](../BE-0037-webview-hybrid-support/BE-0037-webview-hybrid-support-ja.md) のアプリ内
`WKWebView` ブリッジは、アプリ自身の web view の中で JavaScript を実行して DOM に届きますが、
別プロセスへ同じように届く手段はありません。ブラウザについては、ページがすでにツリーに載っている
ので、その必要もありません。2 つ目は、`XCUIElement.tap()` がブラウザ自身のクロームでは黙って
落とされることです。解決済みでヒット可能な Close ボタンをタップしてもブラウザは閉じません。一方で、
同じ呼び出しがページの内容には効きます。要素の frame の中心座標をタップすれば、どちらにも届きます。

貢献が届いたかどうかは、showcase 自身のシナリオを走らせれば後からでもわかります。このシナリオは、
ブラウザの中に描かれた見出しを待ち、そのページのボタンをクリックしてクリックの効果を待ち、
ブラウザの終了コントロールから抜けます。この変更の前は、同じシナリオが iOS 26 で見出しを待ったまま
タイムアウトします。変更の後は、その 1 ファイルが iOS 18.6 と iOS 26.5 の両方で、SwiftUI と UIKit の
showcase アプリの両方に対して通ります。

## 詳細設計

### ユニット 1：ブラウザのツリーを、それを所有するプロセスから読む

`XcuitestElementProvider` に、[BE-0316](../BE-0316-ios-permission-alert-step/BE-0316-ios-permission-alert-step-ja.md) が追加した SpringBoard のハンドルと並べて、
`com.apple.SafariViewService` 用のハンドルを遅延生成で持たせます。`queryElements()` はまずその
ハンドルの `state` を見ます。この確認の実測コストは 0.00 ms で、同じクエリがすでに払っている
`app.snapshot()` の 4.18 ms に対して無視できます。ブラウザを一度も開かない実行への影響は
ありません。サービスがフォアグラウンドにないときのクエリは、これまでとまったく同じです。

サービスがフォアグラウンドにあるときは、アプリのツリーにブラウザのツリーを足したものを返します。
ただしアプリ自身のスナップショットには修復が 1 つ要ります。iOS 18 までは、アプリのスナップショットが
ブラウザのサブツリーを丸ごとミラーします。そのままではブラウザの要素をすべて二重に報告し、
セレクタが曖昧だと判定されてしまいます。

そこで `flattenSnapshot` に `prune` 述語を持たせ、アプリ側の
走査ではブラウザの `BrowserView…` ノードを根とするサブツリーを落とします。刈られた子も自分の
インデックスは消費するので、兄弟のポジションパスは変わらず、後のアクチュエーションはそこから
同じ要素を再導出できます。

サービスのツリーから読んだ要素は、再導出もアクチュエーションも同じサービスに対して行う必要が
あります。`ElementRoot`（`.app` / `.safariViewService`）をすべての `PositionPathBacking` に
記録しました。回復経路はポジションパスの降下と識別子によるフラットクエリの 2 つで、どちらも
backing の指すアプリケーションハンドルに対して走ります。これがないと、iOS 26 ではブラウザの要素を
アプリ側のハンドルで解決しようとして、健全に生きているコントロールを stale と報告してしまいます。

### ユニット 2：ブラウザの要素は、その要素自身の座標でアクチュエートする

`tap` はアクチュエーション対象を 1 か所で選びます。アプリ内の要素なら要素そのもの、ブラウザの要素なら
その要素の実時点の frame の中心座標です。`XCUIElement` と `XCUICoordinate` はどちらも `tap()` /
`doubleTap()` / `press(forDuration:)` を持ちます。小さな `Tappable` プロトコルを挟めば、タップ回数と
長押し時間の分岐は 1 つのままで済みます。frame はスナップショットからではなく実時点で読むため、
まだアニメーション中のブラウザも、その時点の位置でタップされます。既存のヒット可能性のガードは
変えていません。ガードは従来どおり先に走るので、覆われたコントロールは確認なしにタップされることなく
拒否されます。

### ユニット 3：ブラウザのクロームを iOS バージョン間で正規化する

両方のランタイムで実測したところ、2 つのバージョンが共有するコントロールについて、ブラウザは同一の
識別子を報告します。`URL`、`BackButton`、`ShareButton`、`ReloadButton`、`OpenInSafariButton`、
`PageFormatMenuButton` は、いずれもそのまま通用します。差は 2 つ残ります。iOS 26 は終了コントロールを
`Close` として識別しますが、iOS 18 は識別子をまったく与えず、ラベル `Done` しか持ちません。また
iOS 18 には `ForwardButton` がありますが、iOS 26 にはありません。

`normalizeBrowserChrome` は前者を修復し、後者には手を触れません。終了コントロールを iOS 26 が
すでに使っている識別子で報告するので、`id: Close` が両方のバージョンで通ります。独自の名前を
発明せずプラットフォーム自身の名前を採るのは、`bajutsu/drivers/base.py` の `OS_BACK_BUTTON` に
ならった判断です。そこでも iOS の規約である `BackButton` が、そのままプラットフォーム横断の語彙に
なっています。

認識はテキストではなく構造で行います。終了コントロールとは、`TopBrowserBar` の直下に
あって自分の識別子を持たない唯一のボタンです。ラベルで判定すると、`Done` も `Close` も報告しない
日本語ロケールの端末で壊れます。識別子を持たないボタンがそのバーに 2 つ以上あるときは、修復を
行いません。将来の iOS が 2 つ目を足したときに、そのどちらかが、シナリオがブラウザを離れるために
タップするコントロールへ黙ってすり替わってはいけないからです。

変わるのは報告される識別子だけです。要素の backing はそのまま通すので、ランナーは従来どおり、
プラットフォームが実際に報告する内容でコントロールを再導出しアクチュエートします。ラベルにも
手を触れません。ラベルはスクリーンリーダーが読み上げるローカライズ済みの文字列であり、`Done` を
`Close` に書き換えれば、ツリーとそこから採取した証跡が画面と食い違うからです。存在しない
`ForwardButton` は報告のしようがないので、シナリオがそれに依存してはいけません。

### ユニット 4：showcase のフィクスチャと専用レーン

showcase の Permissions タブは、意図的なプロセス外 UI をすでに担当しています。その System セクションも、
アプリ内クエリでは見えないデバイス状態をすでにミラーしています。アプリ内ブラウザはそこに加わり、
SwiftUI アプリと UIKit アプリで同じ識別子を公開します。`sys.openBrowser` は
`SHOWCASE_BROWSER_URL` をブラウザで開きます。`sys.browser.value` は、アプリ自身がブラウザについて
観測できる唯一の事実をミラーします。その事実とは、`SFSafariViewControllerDelegate` が報告する
ページ読み込みの完了です。

`scenarios/browser.yaml` はこのフローを端から端まで駆動します。ブラウザの中に描かれた見出しを待ち、
ブラウザ自身のアドレス欄をアサートします。続いてページのボタンをクリックし、クリックの効果を待ちます。
最後に `id: Close` で閉じ、アプリ自身の画面が戻ってからアプリ側のミラーを読みます。読み込むページは
`demos/showcase/browser/` から、シナリオ専用のレーン `make -C demos/showcase e2e-browser` が配信します。
アサート対象が実サイトの内容ではなく固定の内容になるためです。レーンはサーバの応答をポーリングして
待ち、固定の sleep を置きません。ランナー自身の規律に合わせた形で、1 つのファイルを両方のツールキットに
対して走らせます。

シナリオには `browser` タグを付け、フィクスチャのページを配信しない discovery の
レーンからは除外しました。`visual` や `systemalert` をすでに除外しているのと同じ「このファイルは専用の
レーンを持つ」という理由です。ページは開発マシンのループバック経由で配信するので、このレーンは
Simulator 専用です。

## 検討した代替案

- **`app.debugDescription` を解析する。** どちらのバージョンでもプロセス境界を越えますが、これは
  安定性の契約を持たないデバッグ用の文字列です。解析すれば、今後の Xcode の整形の変化がそのまま
  実行経路に載ります。
- **スナップショットではなく要素ごとにクエリする。** `app.buttons` や `app.staticTexts` も境界を
  越えます。しかしその方法でツリーを組み立てるのは、[BE-0105](../BE-0105-xcuitest-single-snapshot-query/BE-0105-xcuitest-single-snapshot-query-ja.md) が取り除いたおよそ 600 往復のコストを
  払い直すことです。画面ごとにそれを払えば、スイート全体が体感する退行になります。
- **[BE-0316](../BE-0316-ios-permission-alert-step/BE-0316-ios-permission-alert-step-ja.md) がシステムアラートに与えたような専用エンドポイントを設ける。** 権限プロンプトは
  シナリオを中断するモーダルのシステム UI なので、別扱いにするのが正しい設計です。ブラウザは
  アプリ自身のフローの一部で、シナリオはリンクをタップし、ページを読み、戻ってきます。したがって
  ブラウザの要素は `/elements` に属し、そこでは既存のアクションとアサーションがすでにそのまま効きます。
  専用エンドポイントは OpenAPI の変更とホスト側のクライアント、新しいシナリオ表面を要求しますが、
  表現力は増えません。
- **スクリーンショットと光学文字認識（OCR）。** どこでも動きますが、ピクセルと認識結果に依存する
  判定は、`run` のゲートが立脚する決定的で機械検証可能なアサーションではありません。その経路に
  モデルを載せることは、prime directive 1 が禁じています。
- **識別子だけでなくラベルも正規化する。** 却下しました。ラベルは画面が読み上げる文字列であり、
  正規化した `Close` は採取した証跡と矛盾します。しかもローカライズされた端末は `Done` も `Close` も
  報告しないので、結局どこへも通用しません。
- **アプリ側のデリゲートの通知だけを報告する。** `SFSafariViewControllerDelegate` はページが
  読み込まれたかどうかをアプリに伝えるので、シナリオはそれだけをアサートできます。
  しかしそれが証明するのは読み込みであってページの表示内容ではなく、何も操作できません。showcase は
  この通知を `sys.browser.value` として残しますが、ツリーの代わりではなく、ツリーの傍らにある事実
  1 つとして扱います。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] ユニット 1 — `com.apple.SafariViewService` からブラウザのツリーを読み、アプリ側のミラーを
  刈り、すべての backing に要素ルートを記録する。
- [x] ユニット 2 — ブラウザのクロームが受け付け、`XCUIElement.tap()` では届かない、要素自身の
  座標でのアクチュエーションを行う。
- [x] ユニット 3 — 終了コントロールの識別子を、ラベルに触れずに構造で認識して iOS バージョン間で
  正規化する。
- [x] ユニット 4 — 両ツールキットの showcase 画面、`scenarios/browser.yaml`、そのフィクスチャページと
  `e2e-browser` レーン、および日英両方の SPEC / README の更新。

ログは次のとおりです。

- 2026-08-25：4 つのユニットをまとめて実装しました。検証は Xcode 26.6 で、iOS 18.6（iPhone 16
  Pro）と iOS 26.5（iPhone 17 Pro）に対して行いました。`make -C demos/showcase e2e-browser` は
  両方のランタイムで、SwiftUI と UIKit の showcase アプリの両方について通ります。provider の
  変更を戻すと同じシナリオが iOS 26 で失敗します。この対照によって、変更が偶然ではなく実際に効いて
  いることがわかります。

## 参考

- `BajutsuKit/Sources/BajutsuRunner/BrowserChrome.swift`：クロームの正規化と、その鍵になる識別子。
  バージョンごとの実測差をコメントに残してあります。
- `BajutsuKit/Sources/BajutsuRunner/PositionPath.swift`：`ElementRoot` と、`flattenSnapshot` の
  `prune` 述語。
- `BajutsuKit/Runner/Sources/XcuitestElementProvider.swift`：合流したクエリと、ルートを見た解決と
  アクチュエーション。
- `demos/showcase/SPEC.ja.md` §5.4 — `sys.openBrowser` と `sys.browser.value` の showcase 側の契約。
- [BE-0037](../BE-0037-webview-hybrid-support/BE-0037-webview-hybrid-support-ja.md)：アプリ自身の
  プロセス内で DOM に届く、アプリ内 `WKWebView` ブリッジ。
- [BE-0105](../BE-0105-xcuitest-single-snapshot-query/BE-0105-xcuitest-single-snapshot-query-ja.md)：
  この項目が 2 つ目のアプリケーションハンドルへ広げた、`snapshot()` 1 回のクエリ。
- [BE-0316](../BE-0316-ios-permission-alert-step/BE-0316-ios-permission-alert-step-ja.md)：この項目の
  2 つ目のハンドルが手本にした SpringBoard のハンドル。
- [BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend-ja.md)：provider を所有する常駐の
  XCUITest ランナー。
