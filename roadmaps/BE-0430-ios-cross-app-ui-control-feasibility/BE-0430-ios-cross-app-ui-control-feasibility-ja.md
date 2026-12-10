[English](BE-0430-ios-cross-app-ui-control-feasibility.md) · **日本語**

# BE-0430 — シナリオから指定アプリを起動してUIを操作できるようにする（iOS）

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0430](BE-0430-ios-cross-app-ui-control-feasibility-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0430") |
| 実装 PR | [#2021](https://github.com/bajutsu-e2e/bajutsu/pull/2021) |
| トピック | Platform support |
<!-- /BE-METADATA -->

## はじめに

この項目は、[シナリオ](../../docs/reference/glossary.md)から、テスト対象アプリが一度も起動していないアプリをバンドルIDで起動し、
そのアプリ自身のUIを操作できるようにします。シナリオは、YAML（YAML Ain't Markup Language）で
記述します。操作の中身は、アクセシビリティツリーの読み取り、タップ、文字入力、アサーションです。
テスト対象アプリを操作するときと同じ書き方になります。

これを可能にするのが、新しいステップです。下では`app: { bundleId, steps }`という形に素描します。
形は、[BE-0037](../BE-0037-webview-hybrid-support/BE-0037-webview-hybrid-support-ja.md)がWebViewの
文書オブジェクトモデルへ入るために確立した形を踏襲します。ドライバのクエリと操作の対象を、入れ子の
`steps`のあいだだけ指定したアプリへ切り替えます。ブロックを抜けたら、ブロックに入る前にアクティブ
だったアプリへ戻します。

この機能はiOS限定です。XCUITest backendの`XCUIApplication(bundleIdentifier:)`という能力に
立っています。webやAndroidのbackendには、この能力がありません。

この設計を書く前に、使い捨てのXCTestスパイクを1つ実行し、設計の前提となる2つの事実を確かめました。

- `XCUIApplication(bundleIdentifier:).activate()`は、テスト対象アプリ側の協力なしに、テスト対象
  アプリが一度も起動していないアプリを確実に前面へ出します。スパイクはSimulator上のSafari、Maps、
  Contactsで測りました。いずれも`.runningForeground`へ到達し、非空のアクセシビリティツリーが
  返りました。
- 常駐ランナーの「1つの長寿命テストメソッド」という設計は、関係のないアプリ間の受け渡しを繰り返しても
  持ちこたえます。テストプロセスは落ちません。

2つの事実と、その裏付けとなる実測値は、
[`misc/ios-cross-app-ui-control-feasibility.md`](misc/ios-cross-app-ui-control-feasibility.md)
に記録してあります。この項目では繰り返さず、その上に設計を積み重ねます。

## 動機

XCUITest backendは、テスト対象アプリ1つを指すハンドルを軸に組まれています
（`XcuitestElementProvider.app`）。実装は
[`BajutsuKit/Runner/Sources/XcuitestElementProvider.swift:35`](../../BajutsuKit/Runner/Sources/XcuitestElementProvider.swift)
にあります。現状の例外は2つあります。

- SpringBoard（システムアラート用）。
- `com.apple.SafariViewService`。`SFSafariViewController`を描くプロセスです
  （[BE-0396](../BE-0396-ios-sfsafariviewcontroller-tree/BE-0396-ios-sfsafariviewcontroller-tree-ja.md)）。

どちらも、遅延構築の副次ハンドルです。`.state == .runningForeground`を確認してから、そのツリーを
**テスト対象アプリ自身の応答へマージします**。

この形は、テスト対象アプリ自身の画面に重なって出る相手に合います。権限プロンプトや、アプリ内
ブラウザのシートがそれにあたります。一方、関係のないアプリをしばらくのあいだ主として操作しようと
するシナリオには合いません。例を3つ挙げます。

- Safari.app本体へのOAuthハンドオフ。アプリ内の`SFSafariViewController`ではありません。
- Mail.appのような共有シートの宛先。
- テスト対象アプリ自身では切り替えられない権限を切り替えるための、Settings.appへの往復。

こうしたシナリオは、今のところ一切書けません。シナリオの作成者には、2つ目のアプリを名指しする手段
そのものがありません。

スパイクは、2つの問いを閉じました。1つ目は、`activate()`だけで、協力しないアプリを前面に出せるかどうか
です。2つ目は、常駐ランナーの1テストメソッド設計が、アプリをまたぐ受け渡しの繰り返しに耐えるかどうか
です。どちらも、試したすべてのアプリで成り立ちました。この結果から、SpringBoardとSafariViewServiceが
使うパターンは、テスト対象アプリの所有しないアプリへ一般化できるとわかります。

残る設計上の問いは、スパイク単体では答えが出ません。問いは3つです。

- シナリオがアプリをどう名指しするか
- ドライバのクエリと操作の対象が、そのアプリへどう切り替わり、どう戻るか
- ブロックの中でシナリオ作成者に何ができて、何ができないか

この3つの問いが、この項目の詳細設計です。

## 詳細設計

### シナリオから見えるステップ

```
{ app: { bundleId: string, steps: list(<Step>) } }
```

`bundleId`は、操作するアプリを名指しする素のstringです。固定の集合から選ぶ値ではありません。
そのため、このステップはprime directive 3が求めるapp非依存を保ちます。configに列挙したアプリ
だけでなく、インストール済みの任意のアプリを名指しできます。

`steps`は、既存の`Step`文法をそのまま入れ子にします。ブロックの中では、`tap`、`type`、`assert`を
はじめとする各ステップが、名指ししたアプリ自身のツリーに対してセレクタを解決し、操作します。
ブロックの外では、同じステップがテスト対象アプリに働きます。

ブロックへ入るとき、ドライバは名指ししたアプリをactivateします。そのあと、`.state ==
.runningForeground`になるまで、上限を決めて待ちます。`.activate()`が戻ること自体は、前面化の確認に
なりません。スパイク自身も、最初にツリーを読む前に、この同じポーリングを必要としたからです。
上限内に前面化しなかったバンドルIDは、名前付きで（`ElementNotFound`として）そのステップを失敗させます。
空のツリーや、まだ前面化していないツリーを読むことはありません。

この保証が成り立つのは、前面化が遅い**インストール済み**のアプリに対してです。たとえば、コールド
スタートや権限プロンプトの場合です。そもそもインストールされていないバンドルIDには、保証が成り
立ちません。別のアプリが本当にフォアグラウンドにある状態でこのバンドルIDを試すと、有界ポーリングに
すら届かず、runnerが応答しなくなることを実機で確認済みです（この項目自身のログを参照）。そのため、
このステップは、`bundleId`がインストール済みのアプリを名指しすることを要件とします。推奨事項では
ありません。

ブロックを抜けるとき、ドライバは、ブロックに入る前にアクティブだったアプリへactivateし直します。
抜けるのは、最後のステップが完了したときと、中のステップが失敗したときです。これは
[`web: { within, steps }`](../../docs/reference/scenario/README.md)（[BE-0037](../BE-0037-webview-hybrid-support/BE-0037-webview-hybrid-support-ja.md)）が持つ、入って抜けるという契約を
そのまま踏襲したもので、別の契約を新しく発明してはいません。

`app:`ブロックを入れ子にした場合も、スパイクが手作業でなぞったのと同じスタック規律に従います
（Safari、Maps、そしてSafariへ戻る）。各ブロックは、テスト対象アプリへ無条件に戻るのではなく、
直近の親へ戻ります。シナリオは、1つ目のアプリの中から2つ目のアプリを訪れても、戻り道を見失いません。

「そのまま入れ子にする」とは言っても、どのステップも`app:`と安全に組み合わせられるわけでは
ありません。この項目は、次の2つの隙間のどちらにも、あえて新しいガードを追加しません。

- **デバイスのライフサイクルを操作するステップ。** `relaunch`、`foreground`、`background`、
  `clearKeychain`、`overrideStatusBar`は、`app:`のスタックを経由しません。テスト対象アプリ自身の
  simctlに結び付いたバンドルIDに対して働きます。そのため、`app:`ブロックの中でこれらを使うと、
  スタックの先頭にどのアプリがあっても、テスト対象アプリに届きます。ブロックの途中でこれらを使いたい
  シナリオ作成者は、直前に`app:`が入ったアプリではなく、テスト対象アプリに届くと想定してください。
- **入れ子の`web:`ブロック。** 方向によって挙動が異なります。
  - `web:`の中に`app:`を入れ子にした場合は、きれいに失敗します。`WebContextDriver`は`enter_app`と
    `leave_app`を実装していません。狭めた操作面の外にあるほかの操作すべてと同じように、
    `UnsupportedAction`を送出します。
  - `app:`の中に`web:`を入れ子にした場合は、失敗しません。`app:`のスタックにどのアプリがあるかに
    かかわらず、テスト対象アプリ自身の`BAJUTSU_WEBVIEW_PORT`ブリッジに結び付いた
    `WebContextDriver`を開きます。これはpreflightが今のところ検出しない誤りです。この項目自身の
    preflight要件が使うcapability walkは、`web:`ステップにも`app:`ステップにも、入れ子先まで再帰
    しません。既存の、認識済みの隙間と同じ扱いです。

### Unit 1 — 実現可能性のスパイク（完了）

スパイクは実行済みです。設計と実測値は、上の「はじめに」と
[`misc/ios-cross-app-ui-control-feasibility.md`](misc/ios-cross-app-ui-control-feasibility.md)
にあります。

スパイクからは何も出荷していません。使い捨てのファイルは削除しました。`BajutsuRunner.xcodeproj`は、
XcodeGenが生成するgitignore対象の成果物です
（[`BajutsuKit/Runner/project.yml:36-37`](../../BajutsuKit/Runner/project.yml)）。
`xcodegen generate`でスパイク前の状態に戻しました。このUnitが残す唯一の恒久的な成果物は、この項目の
設計全体が拠って立つ答えです。

### Unit 2 — `XcuitestElementProvider`にクエリ・操作対象のスタックを持たせる

`XcuitestElementProvider.app`は、現在は固定の単一プロパティです。これを、`XCUIApplication`ハンドルの
スタックの先頭に変えます。スタックの初期値は、テスト対象アプリ自身のハンドルです。`query()`、`tap`を
はじめとするすべての操作は、スタックの先頭に対して解決します。それ以外の点は、すべて現状のままです。

`app:`ブロックに入ると、新しい`XCUIApplication(bundleIdentifier:)`ハンドルをpushして`.activate()`
します。ブロックを抜けると、そのハンドルをpopして、1つ下のハンドルを`.activate()`します。

既存のSpringBoardとSafariViewServiceのマージ処理には、触れません。システムアラートは、`app:`ブロックが
現在どのアプリを対象にしていても割り込みうるため、この処理はこれまでどおり、現在のスタック先頭では
なく、テスト対象アプリ自身のエントリを基準に読み取り続けます。

実装の中で確かめられた点があります。実機での確認により、実際のSafariに対する`enterApp`と
`leaveApp`を確認しました。確認は、Unit 1と同じ流儀の、確認後に削除した一時的なスパイクで行いました。
入っている間は、`queryElements()`がSafari自身のツリーを返しました。アドレス欄の`TabBarItemTitle`を
含む146要素です。抜けたあとは、ホストアプリ自身のツリーを返しました。要素数は変化していません。

別アプリのツリーの内側での`tap`、`type`、ジェスチャ操作は、`FakeDriver`を通じて高速スイートで確認した
だけです。ディスパッチと入れ子の水準では実証済みですが、実際の別アプリのライブなヒットテストに
対しては未確認です。どのジェスチャを実際に確かめるにも、確実で安定した操作対象を持つターゲット
アプリが要ります。Safariの初回起動画面は、それを確実には提供しません。そのため、`app:`ブロックの内側
でジェスチャを最初に必要とする具体的なシナリオが出てくるまで、前提とせず、本当に未確認のままにして
います。

### Unit 3 — capabilityのゲーティング

`app:`はXCUITest限定なので、専用のpreflightトークンが要ります。`handleSystemAlert`や
`setPickerValue`（[docs/architecture.md](../../docs/internals/architecture.md)）と並ぶ、
操作単位の新しいcapabilityです。[BE-0212](../BE-0212-granular-device-control-capabilities/BE-0212-granular-device-control-capabilities-ja.md)が、古い粗い`deviceControl`ファミリーを操作単位のトークンへ
分割した前例にならいます。オール・オア・ナッシングのゲートにはしません。

webやAndroidのbackendで`app:`を使うシナリオは、デバイス側の作業より前に、名指しでpreflightに失敗
します。`setPickerValue`は、今日すでに同じ扱いです。

### Unit 4 — シナリオモデルとドライバインタフェース

Pythonのシナリオモデル（`bajutsu/common/scenario/models/`）に、`App`ステップ型（`bundleId: str`、
`steps: list[Step]`）を追加します。検証の仕方は、`Web`の`within`と`steps`の組と同じにします。

`Driver`インタフェースには、入る・抜けるの1組を追加します。XCUITest backendが、Unit 2のスタックに
対して実装します。ほかのすべてのbackendは、「非対応」を送出するだけです。Unit 3のpreflightトークンが、
シナリオがそこへ届く前に弾いています。したがってこの1組は、これらのbackendにとって、新しい実行時
分岐ではなくコンパイル時の表面にとどまります。

ステップループは、`web:`のように2つ目のドライバのインスタンスを作らず、`active_driver`をそのまま
ブロックに再利用します。`app:`は、ネイティブの操作面（tap、type、ジェスチャ、picker wheel）の全体を
必要とします。同じインスタンスを再利用すれば、それが手に入ります。

ブロックの前後でリセットが要る、run loop側の共有状態が1つあります。直前のステップのスクリーンショット
再利用キャッシュ`prev_after`です。ブロックが読むのは別のアプリのツリーなので、ブロック直後の
ネイティブなステップが、ブロック自身の最後のステップが撮ったスクリーンショットを再利用してはなりません。
`_handle_web`も、自分自身のコンテキスト切り替えの前後で、同じ理由からすでにこのキャッシュをリセット
しています（[BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance-ja.md) Unit 2）。

### Unit 5 — showcaseのフィクスチャとシナリオ

showcaseのシナリオで、実際のシステムアプリに対して`app:`ステップを端から端まで動かします。
流れは次のとおりです。

1. showcaseアプリから、`app:`ブロックでSafariをactivateし、Safariの中の要素をアサートします。
2. ブロックを抜けたら、showcaseの要素が再び読めることをアサートします。

スパイクが手作業で測ったのと同じ往復を、シナリオの記述言語を通して駆動します。

このシナリオは、
[BE-0396](../BE-0396-ios-sfsafariviewcontroller-tree/BE-0396-ios-sfsafariviewcontroller-tree-ja.md)の
`scenarios/browser.yaml`と同じ、フィクスチャアプリのパターンでは*ありません*。`browser.yaml`は、
このリポジトリ自身が配るページに対してアサートするため、構造上hermeticです。一方、Safari.appの中で
アサートするシナリオは、Appleが提供するUIに依存します。UIはiOSのリリースごとに変わり、このリポジトリが
制御できないオンボーディングやネットワークの状態も持ち込みます。まさにprime directive 2が、回帰ゲート
から遠ざけたい種類の依存です。

そのため、このシナリオは`ios-e2e.yml`の自動化されたマトリックスに、あえて配線**しません**。動くのは、
専用のopt-inレーンである`make -C demos/showcase e2e-cross-app`だけです。`e2e-browser`も、一括実行の
`run-swiftui`と`run-uikit`のターゲットに混ぜず、自分専用のレーンを持ちます。両方の一括レーンとも、同じ
理由からこのシナリオのタグを除外します。

### Unit 6 — ドキュメント

新しいステップを、`docs/dsl-grammar.md`（`Action`文法）、`docs/drivers.md`（XCUITestの節）、
`docs/scenarios.md`（クックブック）へ追記します。両言語で書きます。

### prime directiveへの適合

- **AIをゲートに入れません。** このステップは、アプリのactivate、セレクタの解決、操作という、ほかと
  変わらない決定的な操作です。判定経路にモデルは乗りません。
- **決定性を優先します。** `app:`ブロックの中のセレクタ解決も、ほかの場所と同じ「曖昧なら即失敗」の
  規則に従います。`.state`のポーリングは、ほかの条件待ちと同じ条件待ちであり、固定sleepではありません。
  新しい待機のプリミティブは持ち込みません。
- **appに依存しません。** `bundleId`は、特定のパートナーアプリを1つ名指しするconfig値ではなく、
  シナリオレベルの素のstringです。ツールそのものは、各targetがどの具体的なアプリを駆動するかには
  関与しません。

## 検討した代替案

- **名指ししたアプリのツリーを、テスト対象アプリの応答へマージする。** SpringBoardとSafariViewService
  と同じ扱いにする案です。テスト対象アプリ自身の画面に*重なって*出る相手には合います。しかし、
  関係のないアプリをしばらくのあいだ主として操作しようとするシナリオには合いません。2つのツリーが
  1つの応答にマージされると、シナリオの作成者には、あるセレクタがどちらのツリーに対して解決される
  べきかを指定する手段もなくなります。ブロックの範囲で閉じた`app:`ステップは、この問題を構造で
  避けます。一度に解決対象となるツリーは、常に1つだけです。
- **ステップでアプリを名指しする代わりに、showcaseにSafari.appを開くボタンを持たせて操作する。**
  このステップは、任意の名指ししたバンドルIDで動く必要があります。テスト対象アプリ自身が遷移の
  きっかけを一切作らないアプリも含みます。たとえば、このリポジトリの外にあるディープリンクからしか
  届かないパートナーアプリです。アプリ内の起点に入り口を縛ると、この機能はシナリオ作成者がたまたま
  手元に持っている起点の分しか使えなくなります。
- **シナリオステップの代わりに`bajutsu repl`（[BE-0423](../BE-0423-cli-repl-inspect-actuate/BE-0423-cli-repl-inspect-actuate-ja.md)の対話シェル）経由で操作する。** `bajutsu repl`は、
  1つのアプリのツリーを対話的に調べるための執筆支援ツールです。再利用可能でコミットできるシナリオを
  表現する手段ではありません。シナリオファイルが持ち運べ、CIで走り、決定的に再実行できるステップの
  代わりには、なりません。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに1つ）に対応し、ログには変更内容と時期（古い順）をPRへのリンクとともに
> 記録します。

- [x] Unit 1 — 実現可能性のスパイク。Safari/Maps/Contactsで`activate()`と常駐ランナーの持ちこたえを
  確認済み
- [x] Unit 2 — `XcuitestElementProvider`のクエリ・操作対象スタック
- [x] Unit 3 — `app:`のpreflight capabilityトークン
- [x] Unit 4 — シナリオモデル（`App`ステップ型）と`Driver`インタフェースの入る・抜けるの組
- [x] Unit 5 — `app:`を端から端まで動かすshowcaseのフィクスチャとシナリオ
- [x] Unit 6 — ドキュメント（`dsl-grammar.md`、`drivers.md`、`scenarios.md`、両言語）

ログ：

- 2026-09-18 — Unit 1を使い捨てのスパイクとして完了しました。出荷はしていません。
  `CrossAppFeasibilitySpike.swift`が、検証専用のiPhone 17 Pro Simulator（iOS 26.5、Xcode 26.6）上で
  `com.apple.mobilesafari`・`com.apple.Maps`・`com.apple.MobileAddressBook`を順にactivateしました。
  3つとも`.runningForeground`へ到達し、非空のツリー（それぞれ136/50/127要素）が返りました。前の
  アプリへactivateし直したときも非空のツリー（134/50要素）が返り、常駐テストプロセスは一連の切り替えを
  通じて最後まで落ちませんでした（合計11.288秒、失敗0件）。結果は
  `misc/ios-cross-app-ui-control-feasibility.md`に記録し、スパイクのファイルと
  `project.pbxproj`への配線はそのあと削除しました。
- 2026-09-18 — Unit 2〜6を実装し、確認しました。Swift側は`XcuitestElementProvider.appStack`と
  `enterApp`/`leaveApp`（スパイクと同じ、境界を持つ`.runningForeground`ポーリング）、常駐ランナーの
  生成されたOpenAPI面への2つの新しいルート（`POST /app/enter`、`POST /app/leave`）です。legacyの
  `Router`側には対応を持たせていません（`app:`は生成された経路にだけ新しく追加したためです）。
  host限定の`APIHandler`テストを追加しました。Python側は、`Driver.enter_app`/`leave_app`を
  `XcuitestDriver`で実装し、ほかのすべてのbackendでは`UnsupportedAction`にしました。
  `Capability.APP_CONTEXT`は`XcuitestDriver`と`FakeDriver`が宣言します。`App`シナリオモデル、
  ステップループの`_handle_app`は、`web:`の`WebContextDriver`とは異なり新しいドライバのインスタンスを
  作らず`active_driver`をそのまま再利用し、`leave_app()`を`finally`に置くことで、中のステップが
  失敗してもフォアグラウンドのアプリを復元します。高速スイートの回帰テストが、スパイクが手作業で
  測ったのと同じ入れ子の並び（Aへ入り、Bへ入り、抜け、抜け）を動かし、戻る先が直近の親であり、
  テスト対象アプリへ無条件に戻るのではないことを確かめます。2回目の実機確認（一時的なもので、
  確認後に削除済み）で、Swiftのスタックを実際のSafariに対して確かめました。`queryElements()`は、
  入っている間はSafari自身の146要素のツリーを、抜けたあとはホストアプリ自身のツリー（要素数は
  変化なし）を返しました。`make check`はこの間ずっとグリーンでした（8053件成功、coverageに影響なし）。
- 2026-09-18 — Unit 5とUnit 6（当初は1つにまとめて素描していました）は、次の形で着地しました。
  showcaseのシナリオ（`demos/showcase/scenarios/app.yaml`）が実際のSafari.appを端から端まで動かし、
  `TabBarItemTitle`（上の実機確認で読み取った、Safari自身のアドレス欄の識別子）を使います。
  新しい`make -C demos/showcase e2e-cross-app`レーンも作りました（`e2e-browser`とは異なりフィクスチャ
  サーバは要りません。Safariは自分のスタートページを自分で出すからです）。検証専用のSimulatorに対して
  実際に実行し、SwiftUI・UIKitの両showcaseターゲットで通りました（それぞれの`manifest.json`が
  `"ok": true`。`app`ステップ自体は約6秒で完了）。ドキュメントも両言語に追記しました。
  `dsl-grammar.md`（`App`のプロダクションと参照グラフの辺）、`drivers.md`（`enter_app`/`leave_app`の
  項目）、`scenarios.md`（`app`のクックブック項目）、`architecture.md`（Implementation statusの下に
  新設した`DSL cross-app control`の節）です。
- 2026-09-18 — `.github/claude-review-prompt.md`に基づくセルフレビュー（`propose-and-build`の
  Phase B）を実施しました。7件の指摘が見つかり、すべて修正しました。`BE-0430`というプレースホルダが、
  この項目自身のディレクトリ以外の約40ファイル（コードコメント、docstring、テスト、ドキュメント）に
  漏れ込んでいました。id閉じ込めの不変条件に反するため、ディレクトリの外側からはすべて取り除きました。
  `scenarios.md`にあった2つのリンク切れは、恒久的な仕様書への参照に置き換えました。
  `demos/showcase/Makefile`の一括実行レーン3つ（`run-swiftui`、`run-uikit`、`run-flutter`）は、
  `app.yaml`自身のコメントが除外されると述べているにもかかわらず`--exclude`から`app`が抜けていたため、
  追加しました。`AppActivationTests.swift`は、想定外の出力形状に対して`XCTSkip`を投げていました。
  これでは実際のリグレッションが失敗ではなくスキップとして隠れてしまうため、`XCTFail`へ変更しました。
  新設した`APP_CONTEXT`のpreflight要件には専用のテストがなかったため、`handleSystemAlert`のものに
  倣って3件追加しました。`_handle_app`の`finally: leave_app()`は、ブロックからすでに伝播している
  例外（`RunCancelled`を含む）を、`leave_app()`自身が投げた例外で覆い隠しうる作りでした。
  leave失敗のほうをログに残しつつ元の例外を再送出するよう改め、[BE-0365](../BE-0365-in-app-control-channel/BE-0365-in-app-control-channel-ja.md)の`capability_suspended`と
  同じ流儀にそろえました。cancelが同時に起きたleave失敗に勝つことを確かめる回帰テストも追加しました。
  `XcuitestElementProvider.enterApp`の`.notForeground`経路は、スタックにすでに積んであるアプリを
  再activateしていませんでした。そのためactivate失敗後のデバイスのフォアグラウンド状態が不定に
  なっていたので、`leaveApp`自身の復元と同じ保証になるよう再activateするよう改めました。日本語版
  `architecture.md`の箇条書きには、英語版が持つ「DSL cross-app control」に対応する見出しがなかった
  ため、追加しました。この後、`swift test`（229件成功）、`make check`（8065件成功、グリーン）、
  そして検証専用の新しいSimulatorに対する`make -C demos/showcase e2e-cross-app`（SwiftUI・UIKit
  両ターゲットとも成功）で再確認しました。
- 2026-09-18 — CIの実機`conformance (xcuitest)`ジョブが常駐runnerをクラッシュさせました。
  落ちたのは`test_app_context_capability_matches_behavior`です。同じrunner上の別ジョブも、その
  直後に「CoreSimulatorがwedgeしている可能性がある」と報告しました。検証専用のSimulatorに対して
  単独で2回再現しました。テストが使っていたような架空のバンドルIDで`enter_app`を呼ぶと、
  `POST /app/enter`が応答すら返さなくなりました。`not-foreground`の返信すら届きません。
  showcaseアプリが本当にフォアグラウンドにある状態でのことです。この組み合わせのXcode・
  Simulatorには、こういう性質があるようです。別のアプリが正当に動作している最中に、インストール
  されていないバンドルIDへ`XCUIApplication.activate()`すると、確実には戻ってきません。
  呼び出しを`NSException`のcatchで囲んでも効きません。単独で、事前のフォアグラウンド
  アプリがないときは無害だと確認済みですが、そもそも戻ってこない呼び出しには効かないのです。
  `enterApp`の`.runningForeground`への有界ポーリングは、`.activate()`自身が戻ってから初めて
  始まります。そのため、これを抑えることはできません。修正は、共有の実機conformanceテストが
  検証する対象の変更です。`enter_app`/`leave_app`に渡すバンドルIDを、架空のものから、iOS
  Simulatorなら必ず持っている`com.apple.mobilesafari`へ変えました。「不正なバンドルID」の失敗時の
  ふるまい自体は、既存のテストが引き続き担います。実際のXCUITestに一切触れない、
  `XcuitestDriver`のfakeなtransportに対する高速スイートのテストです。この項目自身のコード・
  ドキュメント・テストにあった「不正な、またはインストールされていないバンドルID」という主張を
  すべて、「インストール済みだが前面化が遅い」という表現に訂正しました。`enter_app`自身の契約と
  `app`のクックブック項目にも、次の2点を明記しました。1点目は、`bundleId`はすでにインストール済みの
  アプリを名指しする必要があることです。2点目は、インストールされていないものを名指ししても
  きれいに失敗するとは限らないことです。再確認: 修正後の実機テストは、検証専用の新しいSimulatorに対して通ります
  （`enter_app`/`leave_app`をSafariに対して行い、showcaseアプリへ戻ってくる往復です）。
  `make check`もグリーンのままです。
- 2026-09-18 — `demos/showcase/scenarios/app.yaml`を強化しました。Safariへの受け渡しの前後だけ
  タブバーをアサートする形から、2回の受け渡しのあいだでshowcaseアプリを実際に操作する形に変えました。
  シナリオは今、カタログの行から詳細画面をpushします。Safariへ受け渡してから戻り、pushした画面が
  まだ残っていることをアサートします。popしてPermissionsタブへ切り替え、2回目にSafariへ受け渡して
  から戻ります。Permissionsタブがまだ表示されていることをアサートします。最初に書いた版は、詳細画面を
  pushする代わりにSearchタブのテキストフィールドへ入力していました。実機で走らせると、そのとき
  立ち上がるオンスクリーンキーボードがタブバーを覆ってしまいました。`submit: true`もこのアプリ自身の
  `SearchView`も、それを閉じないことがわかりました。そのため、後続のタブ切り替えがタップ可能な
  対象を解決できませんでした。再確認: showcase-swiftui・showcase-uikitの両方が、検証専用の新しい
  Simulatorに対して通ります。

## 参考

- [`misc/ios-cross-app-ui-control-feasibility.md`](misc/ios-cross-app-ui-control-feasibility.md) ——
  実現可能性のスパイクの設計と実測値です（Unit 1）。
- `BajutsuKit/Runner/Sources/XcuitestElementProvider.swift` —— Unit 2がスタックへ変える、テスト対象
  アプリ1つに固定したハンドルです。既存のSpringBoard・SafariViewServiceの副次ハンドルには、Unit 2は
  触れません。
- `BajutsuKit/Runner/Sources/RunnerUITest.swift` —— 常駐ランナーの「1つの長寿命テストメソッド」という
  設計です。スパイクはこれを、関係のないアプリ間の受け渡しの繰り返しでも確かめました。
- [BE-0037 — WebView / hybrid support](../BE-0037-webview-hybrid-support/BE-0037-webview-hybrid-support-ja.md) ——
  この項目の`app:`ステップが踏襲する、入る・抜けるの契約です。
- [BE-0212 — 粗い deviceControl 能力を操作単位のトークンに分割する](../BE-0212-granular-device-control-capabilities/BE-0212-granular-device-control-capabilities-ja.md) ——
  Unit 3の新しいpreflightトークンが従う前例です。
- [BE-0396 — SFSafariViewController の要素ツリーを、それを描くプロセスから読む](../BE-0396-ios-sfsafariviewcontroller-tree/BE-0396-ios-sfsafariviewcontroller-tree-ja.md) ——
  この項目の「動機」が限界を説明する、副次ハンドルのパターンです。Unit 5自身のshowcaseシナリオが
  `ios-e2e.yml`の自動化されたマトリックスにあえて入らない理由でもあります（Unit 5を参照）。
- [BE-0019 — XCUITest backend](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend-ja.md) ——
  `XcuitestElementProvider`を所有する常駐ランナーです。
- [BE-0423 — 要素ツリーを閲覧し id で操作する対話シェル](../BE-0423-cli-repl-inspect-actuate/BE-0423-cli-repl-inspect-actuate-ja.md) ——
  上で検討し、採らなかった代替案です。
