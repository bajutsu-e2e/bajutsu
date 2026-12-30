[English](BE-0381-runner-openapi-contract.md) · **日本語**

# BE-0381 — XCUITestランナーのHTTPサーバーを自作からOpenAPI契約による生成方式へ置き換える

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0381](BE-0381-runner-openapi-contract-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0381") |
| 実装 PR | [#1606](https://github.com/bajutsu-e2e/bajutsu/pull/1606)（単位1〜3）, [#1686](https://github.com/bajutsu-e2e/bajutsu/pull/1686)（単位4）, [#2812](https://github.com/bajutsu-e2e/bajutsu/pull/2812)（単位5を取りやめて完了） |
| トピック | プラットフォーム対応 |
| 関連 | [BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend-ja.md)、[BE-0287](../BE-0287-xcuitest-runner-multitouch-resilience/BE-0287-xcuitest-runner-multitouch-resilience-ja.md)、[BE-0289](../BE-0289-xcuitest-stale-handle-reresolve/BE-0289-xcuitest-stale-handle-reresolve-ja.md)、[BE-0292](../BE-0292-xcuitest-bundled-runner/BE-0292-xcuitest-bundled-runner-ja.md)、[BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn-ja.md)、[BE-0362](../BE-0362-runner-http-queue-qos/BE-0362-runner-http-queue-qos-ja.md) |
<!-- /BE-METADATA -->

## はじめに

> **Hummingbirdへの切り替えを行わずに実装済み。** 単位1〜4を出荷しました。2026年12月7日に、
> メンテナは単位2の選択を覆し、単位5を取りやめました。ランナーは`HTTPServer`を引き続き待ち受けに
> 使い、生成されたハンドラーを`LegacyBackedTransport`経由で提供します。以下の本文は、Hummingbirdを
> いったん採用した経緯を含め、当時の計画の記録です。決定の内容は単位5に記します。

BajutsuKitのXCUITestランナー（`BajutsuKit/Sources/BajutsuRunner`）は、小さなHTTPサーバーを持ちます。
Pythonドライバーからのすべての問い合わせと操作に、このサーバーが応えます。
このサーバーは、生のBerkeley Software Distribution（BSD）ソケットからランナー自身が自作したものです。
自作層は、次の4つの部分でできています。

- 1バイトずつ読むリクエストパーサー
- 手書きのJSONエンコード
- 16個のパスを振り分ける`switch`文によるルーティング
- コネクションのライフサイクル管理

本項目は、この自作層を、リポジトリにコミットしたOpenAPI契約から生成する層へ置き換えます。

`openapi.yaml`という文書を、ランナーのHTTP仕様の単一の情報源とします。
Swift OpenAPI Generatorが、その文書からSwiftの型とサーバープロトコルを生成します。
プロトコルの下でどのHTTPフレームワークが通信を受け持つかは、概念実証（PoC）で決めます。

OpenAPI契約と生成された型を採用すること自体は、確定した方針です。
契約を担うフレームワークは確定しておらず、本項目のPoCが、仮定ではなく測定で決めます。
候補は2つです。

Hummingbirdは、サーバーサイドSwiftで実績があり、公式のOpenAPIアダプターを持ちます。
もう一方のFlyingFoxは、Appleプラットフォーム向けに作られ、外部依存を持ちません。ただし、公式アダプターは今日ありません。

PoCは、この見立てを一部しか裏付けませんでした。以下の記録が、その経緯を示します。
サイズだけを見ると、測定はFlyingFoxを選び、Hummingbirdを退けていたはずです。
Hummingbirdが落ちた基準は、物理的な限界ではなく、プラットフォームの下限でした。
メンテナは、この下限をiOS 18へ引き上げることを選びました。そして、上流で保守されるアダプターを理由に、Hummingbirdを採用しました。

同じ測定は、もう1つのことを示しました。
OpenAPI層の費用が、どちらのトランスポートの取り分よりも大きいのです。
この結果は、上で「確定した方針」とした側の前提を、再び開きます。
数値と、その数値に反して下された決定は、単位2の「測定結果」に記します。

本項目が対象とするランナーは、`127.0.0.1`だけを待ち受けます。
通信する相手は、同じホスト上のPythonドライバー（`bajutsu/drivers/xcuitest.py`）だけです。
ローカルエリアネットワーク（Local Area Network、LAN）越しに別の端末へ公開されることはありません。

本項目は、iOSアプリ自身に組み込むHTTPサーバーについて回覧された移行企画書を土台にしています。
この企画書は、LAN越しの公開、Bonjourによるサービス発見、Bearerトークン認証に、多くの節を割いています。
どの節も、このランナーとは公開範囲が異なる前提で書かれています。
そのため本項目は、これらの節を採用せず、対象外とします。

## 動機

本来ならHTTPサーバーのフレームワークが担う低レベルな責務を、今日のランナーはすべて手作業で保守しています。

`HTTPServer.swift`は、リクエストを1バイトずつヘッダーバッファに読み込みます。バッファの上限は8,192バイトに固定です。
応答本文の長さを示す`Content-Length`ヘッダーも、手書きで組み立てます。
さらに、4つの決め打ちのステータスコードについて、ステータス行の文言を自前で書きます。

`Router.swift`は、リクエストのメソッドとパスに対する`switch`文でルーティングします。
返すJSONは`[String: Any]`の辞書として1つずつ組み立て、`JSONSerialization`に渡します。

これらはいずれも、Bajutsu独自の価値を持つ処理ではありません。
プロダクト固有の意味を持たない、プロトコル準拠とエラー処理の作業です。
それでも、提供する面が育つにつれて、保守が要り続けます。

保守の負担が机上の懸念でないことは、このリポジトリの履歴が示しています。

[BE-0287](../BE-0287-xcuitest-runner-multitouch-resilience/BE-0287-xcuitest-runner-multitouch-resilience-ja.md)は、リッスンのバックログを1から16へ引き上げ、同時ハンドラー数を8に抑えるセマフォを追加しました。ドライバーとヘルスチェックの接続が集中して、元のバックログが尽きたためです。

[BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn-ja.md)は、メインスレッドでの直列化ロック（`actuationLock`）を追加しました。XCUITestは再入できません。2つのXCUITest操作が同時にメインスレッドへ届くと、再入が起き、テストホストが異常終了するからです。

[BE-0362](../BE-0362-runner-http-queue-qos/BE-0362-runner-http-queue-qos-ja.md)は、サーバーのディスパッチキューに優先度（Quality of Service、QoS）を明示する、まだ解決していない提案です。今日はどちらのキューにも明示がなく、正しい優先度は、アクセプトループをたまたま起動したスレッドの巡り合わせで決まっています。

1つ目と3つ目は、接続のバックプレッシャーとスケジューリング優先度の問題です。
HTTPフレームワークは、これらを構造として解決します。
2つ目は違います。XCUITest操作の直列化は、このランナーに固有の不変条件であり、どのトランスポートに載せても残ります（後述の単位3が引き継ぎます）。

[BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn-ja.md)が示しているのは、むしろ別の問題です。自作トランスポートの並行性の振る舞いが、暗黙のままだったのです。
ホストをクラッシュさせた相互作用は、接続層が何を保証するかをどこにも明文化していなかったために生まれました。
フレームワークであれば、同じ不変条件を、定義され文書化された並行性のモデルの上に載せられます。

手作業による保守は、もう1つ別の費用としても現れています。
SwiftのサーバーとPythonのドライバーのあいだの契約を、コンパイラが検証していないのです。

`Router.swift`は、応答本文を文字列のリテラルとして書き出します。値は`"ok"`、`"stale"`、`"not-found"`、`"not-hittable"`、`"value-not-found"`の5つです。

`bajutsu/drivers/xcuitest.py`は、同じ5つのリテラルを自前の定数と突き合わせます。
定数は`_OK`、`_STALE`、`_NOT_FOUND`、`_NOT_HITTABLE`、`_VALUE_NOT_FOUND`です。
Python側は、これらの定数を独立に宣言しています。

どちらか一方のリテラルを変更しても、コンパイルは通ります。両者が一致しなくなっても、誰も気づけません。
両者を結びつける共有の仕組みがないからです。
契約の単一の情報源を持たないインタフェースが招く、仕様乖離のリスクそのものです。

このチャネルを導入した[BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend-ja.md)は、あえてフレームワークを採用しない判断を下しました。
`BajutsuKit`の中に最小限のランナー側サーバーを構築し、大きな外部依存を採用せず、チャネルをプロジェクト自身の管理下に置く判断です。
当時の面は、XCUITestを第2のアクチュエーターとして立ち上げるための、わずかなエンドポイントでした。その規模では、この判断は正しいものでした。

いま見直す価値があるのは、2つの理由からです。

第一に、面が3倍の16個のエンドポイントに育ちました。ハンドルによる要素の指定（[BE-0289](../BE-0289-xcuitest-stale-handle-reresolve/BE-0289-xcuitest-stale-handle-reresolve-ja.md)）、マルチタッチジェスチャー、SpringBoardのシステムアラートの経路制御、スクリーンショットにまで広がっています。

第二に、さらに3つの項目が、元の設計が暗黙のままにした低レベルな通信の関心事を、それぞれ個別に手当てしてきました。

「チャネルをプロジェクト自身の管理下に置く」ことは、ソケットを自作することを意味しません。
本項目の設計は、アプリ固有の`APIHandler`層を`BajutsuKit`の内部にとどめ、プロジェクト自身が管理します。
その下のソケット、パース、フレーミングの層だけを、プロジェクトの外で保守されているライブラリへ委ねます。
[BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend-ja.md)も、同じ切り分けをしていました。ドライバー向けの契約は自前で持ち、その下の操作エンジン（XCUITest）は自作しなかったのです。

## 詳細設計

`RunnerServer`の公開インタフェースは、全体をそのまま変更しません。

このインタフェースを使うのは、`BajutsuKit/Runner/Sources/RunnerUITest.swift`です。
利用の窓口は、`startFromEnvironment()` / `stop()`と、launch設定を引き渡す静的プロパティです。

一方、Python側の環境（`bajutsu/platform_lifecycle/environments/xcuitest.py`）がランナーと結びつく手段は、環境変数だけです。
`BAJUTSU_RUNNER_PORT`などがこれにあたります。

以下の変更はすべて、`BajutsuKit/Sources/BajutsuRunner`の内部にとどまります。
作業は5つの単位に分かれます。
単位1と単位2は、この順序で進める必要があります。単位2のPoCが測定する候補は、単位1が定める契約の上に構築するからです。
単位3から単位5は、単位2でトランスポートが決まったあとのエンドポイント移行作業です。

### 単位1：トランスポートに依存しない形でOpenAPI契約を書く

`openapi.yaml`を書きます。ランナーが今日持つ16個のパスとメソッドを記述し、ランナーのHTTP仕様の単一の情報源とします。
16個の内訳は次のとおりです。

- 読み取り：`GET /health`、`GET /elements`、`GET /screen`、`GET /screenshot`
- 操作：`POST /tap`、`POST /isHittable`、`POST /gesture`、`POST /swipe`、`POST /scroll`、`POST /setPickerValue`
- テキスト編集：`POST /type`、`POST /deleteText`、`POST /selectAll`、`POST /copy`
- システムアラート：`POST /systemAlert/query`、`POST /systemAlert/tap`

`POST /setPickerValue`と、そのステータス`value-not-found`（[BE-0356](../BE-0356-xcuitest-picker-wheel-adjust/BE-0356-xcuitest-picker-wheel-adjust-ja.md)）は、本項目の作業中に`main`へ入りました。本項目は、これを取り込みました。
このマージはテキストの上では衝突なく成功し、それでもビルドを壊しました。そこが教訓です。
`main`は`TapResult`にケースを追加し、このブランチは、その列挙型を網羅する最初の`switch`を追加しました。
衝突を見つけられたのは、コンパイラだけでした。

スキーマは、Pythonドライバーがすでに突き合わせている正確な値を、そのまま保たなければなりません。

- 動機で挙げた5つのステータス文字列
- `/elements`と`/systemAlert/query`が共有する要素の形（`identifier`、`label`、`value`、`traits`、`frame`、`handle`）

契約は、作り直した設計からではなく、今日の挙動から生成します。
これにより、単位4のエンドポイントごとの移行が、書き直しではなく、挙動を保ったままの移植にとどまります。

Swift OpenAPI Generatorのビルドプラグインを、`BajutsuRunner`に隣接するターゲットへ追加します。
`Types.swift`とサーバープロトコルは、`openapi.yaml`からビルドのたびに再生成します。
コミットした生成物にはしません。生成物は、元の契約から乖離しうるからです。

Swift OpenAPI GeneratorとSwift OpenAPI Runtimeは、どちらも`swift-tools-version:6.1`を宣言します。
これは、`BajutsuKit/Package.swift`が今日指定している`5.9`より上です。
単位2がどちらのトランスポートを選んでも、`BajutsuKit`をビルドするSwiftツールチェインの下限は、6.1に上がります。
この下限を決めているのはOpenAPIのツール自体であり、トランスポートの候補（Hummingbird、FlyingFox）ではありません。
ただし、この宣言だけでは、パッケージ自身が宣言するツールバージョンまでは押し上がりません。`5.9`のマニフェストも、`6.1`を宣言するパッケージに依存できるからです。

そこで、この単位は2つの問いに答え、ここに記録します。

- `BajutsuKit`自身のマニフェストも`6.1`へ移すか。
- 移す場合、`BajutsuRunner`は、Swift 6の言語モードの厳格な並行性チェックを採用するか。それとも、当面Swift 5モードにとどめるか。

どちらのトランスポート候補がたまたま要求するかに任せず、本項目が意図して決めます。

**決定と実測。** `BajutsuKit/Package.swift`は`swift-tools-version:5.9`のまま**とどめます**。
`platforms: [.iOS(.v15), .macOS(.v11)]`も、`BajutsuRunner`のSwift 5言語モードも、変えません。
`5.9`のマニフェストのままで、`6.1`を宣言するOpenAPI関連パッケージを解決し、プラグインを実行してビルドが通ります。
これは推測ではなく、実際にビルドして確かめた事実です。
したがって、OpenAPIのツールは、マニフェストの引き上げも下限の変更も強制しません。
両方を強制するのは、Hummingbirdへの依存です。その依存は単位1ではなく単位5で加える計画でした（後述の「測定結果」を参照してください）。
下限をめぐる問いも、Hummingbirdへの依存とともに単位5へ持ち越しました。

この順序は、体裁を整えるためのものではありません。
本項目の中間の版は、下限をiOS 18へ引き上げ、Hummingbirdへの依存もこの単位で宣言していました。
必須のiOSエンドツーエンド（E2E）ゲートが、この版を拒みました。
ショーケースアプリは`iOS: "17.0"`を宣言しています。iOS 18を下限とする`BajutsuKit`は、このアプリにリンクできません。
そのときのエラーは次のとおりです。

```
compiling for iOS 17.0, but module 'BajutsuKit' has a minimum deployment target of iOS 18.0
```
依存が要求する下限は、その依存を実際に使うときに支払う価値があります。
その下限はiOS 17です。アダプターの実際の最小要件であり、それを超える版ではありません。

**プラグインの置き場所は、出荷される`BajutsuRunner`ライブラリです。**
これは、上の素描の「`BajutsuRunner`に隣接するターゲット」を満たします。
生成されたコードは、それを使うモジュールの内部に`internal`のままとどまります。
別のライブラリターゲットを立てても、2つ目の利用者が必要としない`public`の境界が増えるだけです。
単位3の`APIHandler`は同じモジュールにあり、生成された`APIProtocol`を実装します。したがって、プロダクションのコードが必要とする置き場所は、ここです。

プラグインは、単位3から単位5の判断が出るまでの短い期間だけ、テストターゲットに置いていました。
プロダクションに利用者のいない契約が、テストしか使わないランタイムの費用を、ランナーのバンドルに負わせないためです。

この置き場所には、統合面の費用が1つ伴います。
`xcodebuild`は、ランナーのビルドを`Validate plug-in "OpenAPIGenerator" in package "swift-openapi-generator"`で止めます。
Xcodeは、未承認のパッケージプラグインを信頼確認のダイアログの向こうに置きます。このダイアログは、対話なしの実行では表示できません。
そのため[`demos/showcase/Makefile`](../../demos/showcase/Makefile)の`runner-build`と`runner-build-device`は、どちらも`-skipPackagePluginValidation`を渡します。

サプライチェインの確認を抑止することが許されるのは、プラグインのバージョンが固定されている場合だけです。

OpenAPI関連の2つのパッケージは、`from:`ではなく`exact:`で固定します。
`Package.resolved`も、あわせてコミットします。
とくに`xcodebuild`の経路を縛るのは、`exact:`の固定です。ランナーの`.xcodeproj`は毎回再生成され、Gitの管理外にあるため、それ自身は解決結果を持ちません。

この単位でもう1つ、単位3が再び踏むことになる問題が見つかりました。記録しておきます。
**`swift build`だけでは、プラグイン検証の失敗を検知できませんでした。**
Swiftのゲートである[`swift.yml`](../../.github/workflows/swift.yml)は、`swift build`と`swift test`を実行します。どちらも、信頼確認のゲートなしにプラグインを受け入れます。
失敗するのは、`xcodebuild`の経路だけです。必須のiOS E2Eゲートは、この経路に依存します。
プラグインを出荷ライブラリへ戻す変更は、Swiftのゲートを通過しながら、ランナーのビルドを壊します。

### 単位2：トランスポートのPoCを実施し、測定でHummingbirdとFlyingFoxのどちらかを決める

単位1の契約を担う候補は2つあります。PoCを実施する前に、どちらかが勝つと決めてかかることはしません。

**候補H：Hummingbird 2.xと、公式の`swift-openapi-hummingbird`アダプター。** 統合はもっとも単純です。上流で保守された`ServerTransport`の実装を使えるので、このプロジェクト側でコードを書く必要がありません。

その代わり、もっとも重量級でもあります。Hummingbird自身の`Package.swift`は、15個の外部依存を宣言しています。SwiftNIO、NIOSSL、NIOHTTP2、NIOTransportServices、AsyncHTTPClientをはじめとする顔ぶれです。その大半は、このランナーが必要としない関心事に紐づいています。Transport Layer Security（TLS）、HTTP/2、分散トレーシング、外向きのHTTPクライアントです。企画書のリスクの節は、SwiftNIOベースのスタックがこうした依存グラフを持ち込みかねないと警告していました。ここでは、その重さを仮説ではなく数として確かめられます。

**候補F：FlyingFoxと、Bajutsuが自作する`ServerTransport`の実装。** FlyingFoxは、今日の`HTTPServer.swift`により近い設計です。生のBSDソケットを使う点は同じですが、`DispatchQueue`上のブロッキングな`recv()`ループの代わりに、Swift Concurrencyの`async`/`await`で包んでいます。外部依存は1つも宣言していません。公式のOpenAPIトランスポートアダプターを持たないため、この候補の費用は、アダプターの自作です。

`OpenAPIRuntime.ServerTransport`が要求するメソッドは、`register(_:method:path:)`のただ1つです。
したがって、アダプターは範囲の限られた接着コードで済みます。FlyingFoxの`HTTPRoute`の登録をこの1つの呼び出しへ結びつけます。そして、FlyingFoxのリクエスト型・レスポンス型と、ランタイム側の`HTTPRequest`、`HTTPResponse`、`HTTPBody`のあいだを変換します。

候補Fで選ぶことになるのは、規模のわかっている小さな自作のアダプターです。上流で保守されるアダプターは使いません。引き換えに、依存パッケージは15個でなく1個で済みます。

同じ最小構成のサーバーを、両方の候補で構築します。生成された`GET /health`操作だけを、実際のランナープロセス内で提供するサーバーです。
企画書の性能検証の節が挙げていた軸を、測定します。

- アプリのパッケージ（`.ipa`、iOS App Store Package）とバイナリサイズの差分
- クリーンビルドと増分ビルドの時間の差分
- アイドル時と稼働時のメモリ

企画書が持たない軸を1つ加えます。本項目の狙いは、現代化そのものではなく安定性にあるからです。
加える軸は、[BE-0362](../BE-0362-runner-http-queue-qos/BE-0362-runner-http-queue-qos-ja.md)がすでに追いかけている、CIホストが混み合ったときのヘルスチェック応答の遅延です。

測定はすべて、机上のベンチマークではなく、実機のSimulator上で動くエンドツーエンド（E2E）ジョブで行います。
この遅延が問題として現れてきたのは、混み合ったGitHubホスト型macOS CIランナーでのことです。開発者の手元の空いたマシンではありません。
企画書のGo基準も、その状況を前提に書かれています。

企画書のGo/No-Go基準は、「OpenAPIから生成したHummingbirdサーバーを採用する」という1つの賭けには当てはめません。2つの候補それぞれに、独立して当てはめます。
No-Goに該当した候補は、単位1の契約に関する作業を無駄にすることなく、脱落します。
両方の候補がNo-Goに該当した場合、本項目は、OpenAPI契約を手にした単位1の状態で立ち止まり、トランスポートの選択をあらためて開きます。
回覧された企画書がたまたま最初に挙げたフレームワークへ、自動的に倒すことはしません。

#### 測定結果：測定に反して候補Hを採用し、OpenAPI層自体がどちらのトランスポートよりも重い

両方のPoCを、実際のランナー内でビルドしました。`nm`で、トランスポートがリンクされていることを確認しています（Hummingbird 10,415シンボル、FlyingFox 8,056シンボル）。
したがって、以下のどの数値も、リンクされていない死んだコードの産物ではありません。

測定した対象は、`BajutsuRunnerUITests.xctest`です。
この成果物を出力するのは、`runner-build`が使うのと同じ次のコマンドです。

```
xcodebuild build-for-testing -destination 'generic/platform=iOS Simulator'
```
[BE-0292](../BE-0292-xcuitest-bundled-runner/BE-0292-xcuitest-bundled-runner-ja.md)がwheelへ同梱する成果物と同じものであり、同梱が実際に出荷しているDebug構成のものです。

| 構成 | クリーンビルド | `.xctest`バンドル | プラットフォームの下限 |
|---|---:|---:|---|
| ベースライン（`main`、自作サーバー） | 12.15s | **840 KB** | iOS 15 / macOS 11 |
| 単位1のみ（生成された型のみ、トランスポートなし） | 46.86s | 10,612 KB | iOS 15 / macOS 11 |
| 単位1のみ、Release構成 | 63.67s | 4,892 KB | iOS 15 / macOS 11 |
| 候補H：Hummingbird 2.26 + 公式アダプター | 85.44s | **62,272 KB** | **iOS 17 / macOS 14** |
| 候補F：FlyingFox 0.27.1 + 70行のトランスポート | 40.61s | **15,648 KB** | iOS 15 / macOS 11 |

**候補Hは、企画書にない基準でNo-Goです。** `OpenAPIHummingbird`は、ランナーのiOS 15に対して、**iOS 17**（およびmacOS 14）を最低要件として宣言しています。
採用すれば、Bajutsuが出荷するランナーの下限が上がります。
Bajutsuの目的は、利用者が対象に選んだSimulatorを問わず操作することです。iOS 15と16を切り捨てることは、整理の問題ではなく、機能の喪失にあたります。
`LocalHTTPServer`のような隔離の仕組みでも、この影響は防げません。プラットフォームの下限は、利用するすべての側に及ぶからです。
ベースラインの74倍にあたる60.8 MBのバンドルも、サイズの基準を単独で満たせません。

**決定：候補H、測定に反して採用する。** メンテナは、プラットフォームの下限を引き上げることを受け入れました。これにより、候補Hが落ちていた基準は消えます。
そのうえで、上流で保守されるアダプターを理由に、Hを選びました。

引き上げた下限で両方の候補を測り直しても、ほかは何も変わりませんでした。候補Hは62,272 KBのまま、候補Fは15,648 KBのままです。
候補Hのかさばりは、SwiftNIOの静的リンクによるもので、デプロイメントターゲットが左右する性質のものではないからです。
したがってこの選択は、次の2つを差し出して、自前で保守するアダプターの代わりに上流で保守されるアダプターを得ます。

- およそ46 MBのランナーバンドル
- 新しい下限を下回るバージョンのSimulatorのサポート

これはメンテナが下す判断です。逆方向を示す測定と並べて、下された決定としてここに記録します。

**この依存そのものは、単位2ではなく単位5で加える計画でした。** `swift-openapi-hummingbird`は、iOS 17を要求します。
リスナー自体がHummingbirdへ移るまで、Hummingbirdをインポートするコードはどこにもありません。単位4はリスナーを移しません。すでにあるソケット層の上で、生成されたハンドラーを提供するからです。
それより早く依存を宣言すれば、誰も呼び出さないコードのために、SwiftNIOをwheel同梱のランナーへリンクすることになります。パッケージの下限も、同じ「誰も呼び出さない」ことのために上がります。

計画では、単位5がこの依存を追加し、下限をiOS 17へ引き上げるはずでした。iOS 17は、アダプターが実際に必要とする最小値であり、それを超える版ではありません。62,272 KBは、ランナーがアダプターを通して応答する時点で支払うはずでした。
この引き上げには、バージョン番号だけからは見えない帰結が2つ伴います。

1つ目は、iOS 18が`swift-tools-version:6.0`を下回るバージョンでは表現できないことです。

2つ目は、ツールバージョン6.0がすべてのターゲットをSwift 6の言語モードへデフォルトで移すことです。Swift 6の厳格な並行性チェックは、ランナーのメインスレッドへの受け渡しを通しません（`sending 'result' risks causing data races`）。したがってその段階では、`swiftLanguageMode(.v5)`が必要です。並行性の移行は意図して行う作業にとどめ、プラットフォームの引き上げに付随する副作用にはしません。

**候補Fは、依然としてより小さいトランスポートです。** サイズは候補Hの4分の1で済み、プラットフォームの下限も変わりません。
`ServerTransport`への適合はおよそ70行に収まりました。欠けているアダプターは範囲の限られた接着コードで済むという、企画書の見積もりを裏づけています。
ただし、比較が隠してはならない費用が2つあります。

FlyingFoxはまだ1.0に達していないバージョン（0.27.1）であり、Application Programming Interface（API）の安定性を保証しません。
それでも、ランナーのバンドルは18倍に膨らみます。

**比較より重い発見は、単位1だけで大きな費用が生じることです。** 840 KBのベースラインに対して、10,612 KBになります。
トランスポートを選ぶ前から、OpenAPIのランタイムと生成された型だけで、12.6倍に増えています。
上の企画書は、OpenAPI契約の層を確定した決定として扱い、トランスポートを測定すべき対象として扱っていました。測定結果は、この扱いを逆転させます。
候補Fの15,648 KBのうち、およそ3分の2は、FlyingFoxではなく契約そのものによって生じています。

[BE-0292](../BE-0292-xcuitest-bundled-runner/BE-0292-xcuitest-bundled-runner-ja.md)が、この成果物をPythonのwheelに同梱しています。この増加分は、オンデバイスの実行だけでなく、すべてのインストールが支払います。
同梱するランナーをReleaseでビルドすれば、およそ半分（4,892 KB）まで下がります。それ自体は追求する価値がありますが、増加の桁は変わりません。

SwiftとPythonの食い違いのリスクを取り除く契約が、およそ10 MBのwheel増加に見合うかどうかは、製品としての判断です。PoCが決める事実ではありません。
メンテナは、この判断をトランスポートの選択と同時に下しました。Hummingbirdの採用は、OpenAPI層自身の費用と、その上に載るトランスポートの費用の、両方を受け入れることを意味します。
そのため、単位3以降は待たずに進めます。数値をここに残しているのは、数値を知らずにではなく、数値に反する形で決定が下されたからです。

### 単位3：勝者となった候補に対して`APIHandler`を実装する

生成されたサーバープロトコルを、勝者となった候補のトランスポートに対して実装します。
各操作の`Input`/`Output`型と、`Router.swift`がすでに持つ`ElementProviding`ベースの処理とのあいだで、変換します。

`Router.swift`と`HTTPServer.swift`のコメントは、2つの不変条件を、たまたまではなく意図して支えていると記しています。この2つを保ちます。

1つ目は、**`actuationLock`による直列化**です。2つ目のXCUITest操作が、1つ目がまだメインの実行ループを回している最中に、メインスレッドへ積まれてしまうのを防ぎます。これがなければ、XCUITestが再入できないために、テストホストが異常終了します（[BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn-ja.md)）。

2つ目は、**同時ハンドラー数の上限**です。長いジェスチャーの最中に、ドライバーとヘルスチェックの接続が積み重なるのを防ぎます（[BE-0287](../BE-0287-xcuitest-runner-multitouch-resilience/BE-0287-xcuitest-runner-multitouch-resilience-ja.md)）。

単位2で選ばれた候補は、それぞれ独自の並行性の仕組みを提供します。`NSLock`と`DispatchSemaphore`の代わりに、アクター、ロック、上限付きのタスクグループなどを使えます。
不変条件そのものは、変わらず引き継ぎます。XCUITest操作は同時に1つだけ、リクエストの同時処理は最大8件までという条件です。
本項目が見直すのは、上限を成立させる仕組みだけです。上限を選んだ理由は、見直しません。

この2つは、置かれる場所が異なります。見落としやすい点です。
直列化はハンドラーに属し、単位3が保つべきものです。
ハンドラー数の上限は、接続を受け付ける側に属するので、トランスポート側に残ります。
`APIHandler`は接続そのものを受け取ることがなく、`HTTPServer`がまだサービスを提供しているあいだは、`HTTPServer`独自のセマフォがそのまま適用され続けます。
したがって、単位4こそが、この上限を新しいルーターの上であらためて宣言しなければならない場所です。上限を設定しないルーターを構成すれば、何も失敗しないまま、上限は失われます。

### 単位4：比較のための検証を挟みながら、16個のエンドポイントを移行する

16個のエンドポイントを、`Router.swift`のswitch文から生成されたサーバープロトコルへ、4つのまとまりに分けて移植します。一度には移しません。
両方のスタックは、最初から最後まで同じポートを共有します。

移行の進め方は次のとおりです。
旧来の`HTTPServer`を土台にした暫定の`ServerTransport`実装が、移行した各操作の生成されたハンドラーを、既存のディスパッチへ登録します。
エンドポイントの挙動はサーバー側だけで移行し、Pythonドライバーは変わりません。

`BajutsuRunnerTests`には、`IntegrationTests`と`RouterTests`があります。これらを拡張して、移植した各エンドポイントの生成されたハンドラーを検証します。使うリクエストは、旧来の経路にすでに使っているものと同じです。
動機で挙げた正確なステータス文字列の語彙を含め、まず応答の形が一致することを確かめます。そのあとで、そのエンドポイントの生成されたハンドラーが、ディスパッチ内の旧来の分岐を置き換えます。

まとまりは、次の順に移植します。

| 順 | エンドポイント | この順とまとまりの理由 |
|---:|---|---|
| 1 | `/health` | 単位2ですでに構築済み |
| 2 | ハンドルで要素を指定する`/elements`、`/tap`、`/isHittable`、`/gesture` | [BE-0289](../BE-0289-xcuitest-stale-handle-reresolve/BE-0289-xcuitest-stale-handle-reresolve-ja.md)が依存する`SnapshotStore`のハンドルの契約を共有 |
| 3 | `/systemAlert/query`、`/systemAlert/tap` | アプリのツリーを保持する`store`ではなく、別の`alertStore`を読む独自のまとまり（[BE-0316](../BE-0316-ios-permission-alert-step/BE-0316-ios-permission-alert-step-ja.md)） |
| 4 | `/screen`、`/swipe`、`/scroll`（[BE-0326](../BE-0326-scroll-to-element/BE-0326-scroll-to-element-ja.md)）、`/type`、`/deleteText`、`/selectAll`、`/copy`、`/screenshot` | 残る単一目的のエンドポイント |

#### 実装結果：段階分けの居場所は、ディスパッチではなくテスト

上の設計が述べる暫定の`ServerTransport`にあたるのが、`LegacyBackedTransport`です。
`HTTPServer`は、引き続き接続を受け付け、リクエストを解析し、応答を組み立てます。振り分ける先は、どのルートも生成されたハンドラーになりました。

ただし、4つのまとまりは、生成されたAPIとかみ合いませんでした。登録は`registerHandlers(on:)`という1回の呼び出しで、16個の操作をまとめて登録します。
一部だけを提供するには、パスごとの許可リストを作るしかありません。その許可リストは、あとで削除するためだけに存在するものです。後続の何かが頼れる巻き戻し地点にはなりません。
したがって、16個は同時に移行します。

まとまりに分ける目的は、ディスパッチではなく比較の側で、いまも果たしています。

単位3の`APIHandlerParityTests`は、2つの実装を単体で突き合わせます。
新しい`TransportParityTests`は、同じ2つを稼働中のソケット越しに、エンドポイントごとに、同じプロバイダーの状態に対して突き合わせます。比較するのは、ステータスコード、`Content-Type`、応答の全フィールドです。5つのステータスの語彙すべてにわたります。

**[BE-0287](../BE-0287-xcuitest-runner-multitouch-resilience/BE-0287-xcuitest-runner-multitouch-resilience-ja.md)の同時ハンドラー数8の上限は、構造として残ります。** 単位3がここに残した警告への答えです。
接続を受け付ける新しいルーターを作っていないので、`HTTPServer`の`DispatchSemaphore(value: 8)`が、これまでと同じ範囲を同じように抑えます。
生成されたハンドラーは`async`なので、トランスポートはタスクが終わるまで接続スレッドを塞ぎます。同期的な`Router`のもとでも、リクエストの生存期間のあいだスロットは塞がっていたので、上限にとって費用は増えません。
操作がメインスレッドを占有しているあいだも`/health`が応答することは、稼働中のサーバーを使うテストが確かめます。この確認は、`APIHandler`とトランスポートが同じ不変条件について別々に立てる論証には、もう委ねません。

**[BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn-ja.md)の直列化は、キューの占有で固定します。** プロバイダーが数える重なりは使いません。 単位4が`Router`を本番の経路から外すと、この不変条件を持つのは`APIHandler.operations`だけになります。
捕まえるべき退行は、ある操作がこのキューを通らなくなることです。誰かがキューを並行と宣言することは、別の事例です。

`APIHandlerConcurrencyTests`は、まず操作を1つ、メインスレッドで留めます。
次に、キューへプローブを投入します。
そして、操作が戻るまで、プローブが動かないことを求めます。

この条件が成り立つのは、操作がキューを占有しているあいだだけです。

このテストは、2つの退行のどちらにも反応します。測って確かめました。
プロバイダーをその場で呼ぶように変えた読み取りでは、その系統のケースだけが失敗し、ほかは通ります。キューを`attributes: .concurrent`にすると、3つとも失敗します。

`RouterConcurrencyTests`が使うプロバイダー側のプローブは、このテストの代わりになりません。
このスタックで測ったところ、`attributes: .concurrent`にしたキューが実際に2つの操作を同時に走らせていても、プローブは重なりを報告しませんでした。
メインキューのブロックを実行している最中に、libdispatchが別のメインキューのブロックを実行することはないからです。
2つ目の操作の`DispatchQueue.main.sync`は、何が直列化していようと、1つ目のメインブロックが戻るまで待ちます。

この性質が、2つの事実を説明します。

1つは、[BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn-ja.md)で報告された異常終了が、XCUITest自身の実行ループのもとでしか現れなかったことです。
もう1つは、`Router.actuationLock`をまるごと外しても、`RouterConcurrencyTests`の対応するアサーションが通っていたことです。

リスナーを差し替える場合は、そこで直列化を担うものに対して、これらのアサーションを向け直す必要があります。`Router`との突き合わせと一緒に削除してはいけません。

**[BE-0362](../BE-0362-runner-http-queue-qos/BE-0362-runner-http-queue-qos-ja.md)の宣言は、このトランスポートが足す唯一の受け渡しにも届かせます。** 各応答を運ぶタスクは、優先度を継承せず`.userInitiated`を宣言します。
タスクの中の処理は、`operations`とその`qos:`を通りません。その処理とは、生成されたコードによるリクエストの復号と応答の符号化です。スクリーンショットのPortable Network Graphics（PNG）も含みます。

この受け渡しは、`.utility`の呼び出し元から駆動するテストで固定します。
`HTTPServer`自身の`.userInitiated`のキューが呼び出し元であるあいだは、継承しても見分けがつきません。イベントループのような優先度の低い呼び出し元に替われば、その瞬間から見分けがつきます。

**通信上の差分は、意図して3つ生じます。** 生成されたシリアライザーは、JSONの応答に`application/json; charset=utf-8`を送ります。`Router`が送っていたのは、`application/json`だけでした。

ドライバーはこのヘッダーを読みません。`bajutsu/drivers/xcuitest.py`の`_decode`が受け取るのは、ステータスコードと本文だけです。
ヘッダーではなくパスで分岐する唯一の応答である`/screenshot`も、影響を受けません。
この差分はテストで固定してあり、驚きではなく、記録された決定として残ります。

残る2つの差分も、ここに記録します。差分を固定しているテストは、`Router`を削除すれば一緒に消えるからです。

2つ目の差分は、生成されたデコーダーが拒んだ本文に対する400の`message`です。`Router`の経路ごとの文言ではなく、ステータスコードの一般的な理由句を返します。ハンドラー自身が返す400は、`Router`と同じ文言を保ちます。`APIHandlerRejectionTests`が、これをフィールド単位で固定しています。

3つ目の差分として、生成されたデコーダーは、`Router`なら受け入れていた本文を拒みます。該当するのは、次の本文です。

- 整数でない`taps`や`count`
- 正しい`handle`と一緒に送られた壊れた`point`
- 本文を必要としない3つの操作への規格外の本文

`Router`は値を変換したり本文を無視したりして動作させていました。生成された経路は、何も操作せずに400を返します。

ドライバーは、これらの形の本文を送りません。`_decode`が読むのは`status`だけです。

`Router`は、本番の経路から外れたまま、単位4を越えて残っていました。移行を突き合わせる相手が`Router`だったからです。
パリティを確かめるテスト群と、`ContractConformanceTests`の応答側の半分は、出荷済みの挙動を`Router`から読み取って比較していました。
`Router`とこれらの削除は、取りやめた単位5に含まれていました。その後、切り替えを伴わずに削除しました（*進捗*のログを参照してください）。
現在は、`APIHandlerReplyTests`が応答側を固定の期待値で確かめています。
その削除を越えて残す必要のあるテストが1つありました。

`ContractConformanceTests`の`testGeneratedRequestTypesDecodeTheDriversBodies`は、`Router`を作りません。
`bajutsu/drivers/xcuitest.py`が送る本文を、そのまま生成されたリクエストの型へ復号します。
出荷中のドライバーが組み立てる本文を、契約の*リクエスト*側がいまも受け入れることを、速いテスト群の中で確かめる唯一の場所です。

単位4が、この半分を効かせる側に変えました。生成されたデコーダーが、ドライバーへ応答するようになったからです。
このテストがなければ、再生成した定義が`taps`を必須にしたり`from`と`to`を改名したりしたとき、`swift test`で落ちる代わりに、実機まで届いてしまいます。

`TransportParityTests`にも、固定の期待値で確かめる同じ性質のアサーションが2つありました。
現在も、次の2つとして残っています。

- `APIHandlerRejectionTests`の`testAMalformedBodyIsRejectedAsAJSONError`
- `APIHandlerReplyTests`の`testScreenshotServesRawPNG`

### 単位5：切り替えて旧トランスポートを取り除く

**2026年12月7日に取りやめ。ランナーはHummingbirdへ移行しません。** メンテナは単位2の選択を
覆しました。切り替えで支払うはずだった費用は、単位2の測定が示すとおりです。生成された型だけなら
10,612 KBのバンドルが62,272 KBになり、プラットフォームの下限はiOS 15からiOS 17へ上がります。
SwiftとPythonの食い違いを防ぐOpenAPI契約は、切り替えがなくても稼働しています。

したがって、次の構成が残ります。

- `HTTPServer.swift`と`LegacyBackedTransport`：暫定ではない、本番のトランスポート
- `BajutsuKit`の下限：iOS 15のまま。HummingbirdとSwiftNIOへの依存はなし
- `APIHandlerReplyTests`と`ContractConformanceTests`のリクエスト側：通信の契約を固定の期待値で固定する。`Router.swift`とパリティのテスト群は残っていない（2026年12月30日のログを参照）

以下の計画は、実施しなかった内容の記録として残します。

`bajutsu/drivers/xcuitest.py`が呼び出すすべてのエンドポイントを、生成されたハンドラーが提供するようになったら、次の切り替えを行います。
リスナーを`LegacyBackedTransport`から、勝者となった候補のトランスポートへ切り替えます。
Hummingbirdへの依存を宣言し、プラットフォームの下限をiOS 17へ引き上げるのも、この時点です（単位2を参照してください）。
そのうえで、次を削除します。

- `HTTPServer.swift`の、生のソケットによるアクセプトループと、1バイトずつのパーサー
- `Router.swift`の、手書きのswitch文とJSONの組み立てコード

`APIHandlerConcurrencyTests`のキューのアサーションは、そこで直列化を担うものへ向け直します。
`Router`との突き合わせが消えたあとに[BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn-ja.md)を守るのは、このアサーションだけです。リスナーの入れ替えは、まさにこのアサーションが見落とす変更です。

この時点で、すべてのハンドラーはすでに生成されたものになっています。したがって、切り替えが入れ替えるのは、その下のソケット層だけです。
通信の契約は、最初から最後まで変わりません。Python側のドライバーは、どの段階でも変更を必要としません。

## 検討した代替案

**自作のサーバーを維持し、問題が表面化するたびに個別に手当てし続ける。** 次に控えているのは、[BE-0362](../BE-0362-runner-http-queue-qos/BE-0362-runner-http-queue-qos-ja.md)のQoS修正です。これが現状維持であり、無償ではありません。動機で辿った3つの項目は、すでにこの選択の代償を支払っています。4つ目が起きない保証はありません。

次の2つを理由に、採用しません。この選択は、繰り返し課される税であり、一度きりの費用ではありません。また、SwiftとPythonの契約を結ぶ共有のスキーマが、何も残りません。

**自作のサーバーに先回りして投資し、事後の手当てではなく事前に品質を高める。** 現状維持のもっとも強い形であり、真剣に検討する価値があります。この案を支える根拠は、実際によいものだからです。

根拠の1つ目は、ランナーの要件が小さく安定していることです。`Connection: close`のHTTP/1.1、ループバック上の既知のクライアント1つ、上限のある本文サイズです。TLS、HTTP/2、キープアライブ、ストリーミングはいずれも不要です。フレームワークが抱えるものの大半は、ここでは使われない重りになります。

2つ目は、現在の実装がおよそ230行であることです。パースと並行性のテストスイートを、自前で持っています（`HTTPParsingTests`、`HTTPServerConcurrencyTests`、`RouterConcurrencyTests`）。

3つ目は、意図的な品質強化のひと押しに追加の準備が要らないことです。新しい依存も、ツールバージョンの引き上げも、PoCも必要としません。強化の内容は、明示的なQoS、ソケットのタイムアウト、`[String: Any]`に代わる`Codable`の応答型です。

それでも、2つの理由で採用しません。

第一に、いま挙げた強化の一覧は、このプロジェクトがすでに遭遇した障害の一覧そのものです。保守されているライブラリがもたらすのは、それらの修正ではなく、このプロジェクトが*まだ*遭遇していない障害への修正です。読み込みの遅いクライアント、部分書き込み、`EINTR`、ファイル記述子のライフサイクルといったエッジケースが、これにあたります。多数の利用者に鍛えられたサーバーは、これらをすでにデバッグ済みです。クライアントが1つしかない自作サーバーは、CIの不安定な失敗を1つずつ踏むことでしか見つけられません。[BE-0287](../BE-0287-xcuitest-runner-multitouch-resilience/BE-0287-xcuitest-runner-multitouch-resilience-ja.md)、[BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn-ja.md)、[BE-0362](../BE-0362-runner-http-queue-qos/BE-0362-runner-http-queue-qos-ja.md)でこの一覧が尽きたと賭けることは、[BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend-ja.md)が3回の障害の前に行ったのと同じ賭けです。

第二に、トランスポートを強化しても、契約には何も効きません。SwiftとPythonのリテラルは、コンパイラではなく慣習で結ばれたままです。この隙間を閉じるには、結局OpenAPI契約と生成された型が必要になります。それらを採用した時点で、その下に自作トランスポートを残す構成は、後述の「`ServerTransport`を生のBSDソケットの上に直接自作する」案になります。その案は採用せず、FlyingFoxの測定を選びます。

**企画書の推奨どおり、比較のPoCを行わずにHummingbirdの採用を決め打ちする。** 本項目に限っては採用しません。Hummingbird自身の依存グラフには、ローカルのJSON APIとはほとんど関係のない15個の外部パッケージがあります。企画書のリスクの節は、この種の費用を、採用前に測定すべきだとしています。実在する代替案と比較して測定すれば、その測定は、仮説に対する合否判定ではなく、意味のある比較になります。

**比較を省き、FlyingFoxの採用を決め打ちする。** 依存パッケージがゼロであることと、今日の実装との設計上の近さを理由にする案です。対称的な理由で採用しません。FlyingFoxは、公式のOpenAPIトランスポートアダプターを持ちません。この経路の費用は、自作して保守する`ServerTransport`の実装です。この費用にも、Hummingbirdの依存の費用と同じ水準の測定が必要です。逆方向の思い込みで済ませるべきではありません。

**`ServerTransport`を生のBSDソケットの上に直接自作する。** 今日のトランスポート層を保ったまま、OpenAPI契約だけを上に載せる案です。企画書が挙げていた、Telegraphを使う代替案に相当します。FlyingFoxを候補として評価する道を選び、この案は採用しません。

`HTTPServer.swift`自身の履歴は、ソケットとパースの層を自前で保守し続けることの、実証済みの費用です。その履歴とは、動機で辿ったバックログ、セマフォ、QoSの修正です。
FlyingFoxは、その保守をすでに別の場所で引き受けています。自作のトランスポートが目指すのと同じ、軽量でAppleプラットフォームを第一に考えた性格も備えています。

**単位4の比較の仕組みを飛ばし、16個のエンドポイントを一度に移行する。** 採用しません。動機と単位3で辿った項目の連なり（[BE-0287](../BE-0287-xcuitest-runner-multitouch-resilience/BE-0287-xcuitest-runner-multitouch-resilience-ja.md)、[BE-0289](../BE-0289-xcuitest-stale-handle-reresolve/BE-0289-xcuitest-stale-handle-reresolve-ja.md)、[BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn-ja.md)）は、このチャネルが本番環境で何度も、それぞれ違う狭い形で壊れてきた履歴です。HTTPトランスポート全体を一度に置き換えると、この面のすべてが同時に開き直されます。生成された経路が旧来の経路と食い違ったとき、1つのエンドポイントだけを元へ戻せる段階が残りません。

単位4が実際に行ったのは、この案ではありません。ハンドラーの下のトランスポートには手を触れておらず、比較の仕組みは、飛ばすどころか広げました。16個が同時に動いたのは、登録が生成された1回の呼び出しだからであって、比較をやめたからではありません。単位4の「実装結果」を参照してください。

**企画書がLAN越しの公開、Bonjourによるサービス発見、Bearerトークン認証について述べている一般的な節を、そのまま拡張する。** 本項目の対象外とします。はじめにで述べたとおり、常駐ランナーのチャネルは今日ローカルホスト限定だからです。LAN越しの公開を必要とする実機や遠隔ドライバーの用途が将来採用される場合は、その時点で別の項目として提案するべきです。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 単位1 — 16個のエンドポイントの`openapi.yaml`作成と生成器の組み込み
- [x] 単位2 — HummingbirdとFlyingFoxの両方による`/health`のみのPoCの構築と、各候補のGo/No-Go判定の記録
- [x] 単位3 — 勝者となった候補に対する`APIHandler`の実装
- [x] 単位4 — 生成されたハンドラーによる、すべてのエンドポイントの提供
- [ ] 単位5（取りやめ。下のログを参照） — Hummingbirdへのリスナーの切り替え

各単位の記録は次のとおりです。

**単位1。** 既存16個のエンドポイントぶんの`openapi.yaml`を書き、Swift OpenAPI Generatorのビルドプラグインを`BajutsuKit`に組み込みました。swift-tools-versionと言語モードは、どちらもそのまま据え置きます（tools 5.9、iOS 15、Swift 5モード）。OpenAPIのツールは、どちらの変更も強制しないためです。強制するのはHummingbirdへの依存だけであり、その依存は取りやめた単位5で加える計画でした。
プラグインは出荷ライブラリに置くので、2つのランナービルドはどちらも`-skipPackagePluginValidation`を払います。その確認の抑止を許容できるのは、`exact:`によるバージョン固定と、コミットした`Package.resolved`があるからです。

**単位2。** **Fがより小さいトランスポート**であり、15.6 MBで下限も変わりません。一方、**Hは60.8 MBとiOS 17という下限**を要します。メンテナはこの下限をiOS 18へ引き上げて解消し、上流で保守されるアダプターを持つHを採用しました。
サイズとプラットフォームの下限は測定済みです。オンデバイスのメモリと、CI混雑時のヘルスチェック応答遅延という軸は、実際のE2Eジョブでの測定がまだ必要です。ビルド時間は再実行していない単発の計測で、ばらつきが目に見えて残ります。

**単位3。** `actuationLock`による直列化は、1つの直列`operations`キューとして引き継がれます。このキューは、ブロッキングなメインスレッドへの受け渡しも引き取り、将来のイベントループを塞がないようにします。`/health`は、このキューに触れない唯一の操作であり、長いジェスチャーの最中でも応答し続けます。

**[BE-0287](../BE-0287-xcuitest-runner-multitouch-resilience/BE-0287-xcuitest-runner-multitouch-resilience-ja.md)の8ハンドラーという上限は、ここには引き継がれません。**
`APIHandler`は接続そのものを受け取りません。そのため、この上限はトランスポート側のものであり、`HTTPServer`のセマフォが引き続きこれを担います。単位4は、この上限を、そこで構築するどのルーターの上にも持ち越さなければなりません。上限のないサーバーは、これを黙って失います。

パリティを検証するテストは、生成された各エンドポイントの応答を、同じ入力に対する旧来の`Router`の応答と突き合わせます。mutation testingは、ずれたステータス文字列や欠落したオプションのフィールドで、これらのテストが実際に失敗することを確かめます。

**単位4。** `LegacyBackedTransport`が`HTTPServer`のソケット層の上で生成されたハンドラーを運ぶので、通信の契約は保たれ、Pythonドライバーは手つかずのままです。
16個は同時に移行します。登録が生成された1回の呼び出しであり、パスごとの許可リストは削除するためだけに作る仕組みになるからです。
**[BE-0287](../BE-0287-xcuitest-runner-multitouch-resilience/BE-0287-xcuitest-runner-multitouch-resilience-ja.md)の上限は構造として残ります。** 接続を受け付けるものを新しく作っていないためです。

`TransportParityTests`が、稼働中のソケット越しに各エンドポイントを旧来の`Router`と突き合わせます。`APIHandlerConcurrencyTests`が、占有という形で[BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn-ja.md)を固定します。留めた操作は、`APIHandler.operations`へ投入したプローブを動かせません。
応答を運ぶタスクが宣言する`.userInitiated`（[BE-0362](../BE-0362-runner-http-queue-qos/BE-0362-runner-http-queue-qos-ja.md)）も、より低いQoSの呼び出し元から固定します。

記録した通信上の差分は3つあり、どれもドライバーからは観測できません。

- JSONの応答が伴う`charset=utf-8`
- 生成されたデコーダーが拒んだ場合の、一般的な理由句となる400の`message`（ハンドラー自身が返す400は、`Router`と同じ経路ごとの文言を維持）
- `Router`が受け入れていた壊れた本文のうち、いくつかに対するそのデコーダーの拒否

**単位5。** 依存の宣言とプラットフォーム下限のiOS 17への引き上げは、この段階で行う計画でした。
`LegacyBackedTransport`、`HTTPServer.swift`、`Router.swift`は、これらと突き合わせるパリティのテスト群とともに削除する計画でした。
ただし、次のテストとアサーションは残す計画でした。`Router`ではなく契約そのものを固定しているためです。

- `ContractConformanceTests`の`testGeneratedRequestTypesDecodeTheDriversBodies`
- 応答を固定のフィクスチャーで固定する`APIHandlerReplyTests`と、拒否を固定する`APIHandlerRejectionTests`

ログは次のとおりです。

- 2026年12月7日 — Hummingbirdへ移行しないというメンテナの決定。単位5は取りやめ、本項目は単位1〜4で完了
- 2026年12月30日 — Hummingbirdへの切り替えを伴わずに、`Router.swift`とパリティのテスト群を削除。通信の契約は、`APIHandlerReplyTests`の固定フィクスチャーと`ContractConformanceTests`のリクエスト側で守る（[#3400](https://github.com/bajutsu-e2e/bajutsu/pull/3400)）

## 参考

- [BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend-ja.md) — このチャネルを導入し、
  本項目が3倍に育った面の上で見直す「プロジェクト自身の管理下に置く」という判断を下した項目。
- [BE-0287](../BE-0287-xcuitest-runner-multitouch-resilience/BE-0287-xcuitest-runner-multitouch-resilience-ja.md)
  — 動機で繰り返し起きている通信面の保守として挙げた、バックログとセマフォの修正。
- [BE-0289](../BE-0289-xcuitest-stale-handle-reresolve/BE-0289-xcuitest-stale-handle-reresolve-ja.md)
  — 単位1のスキーマと単位4の移行のまとまり分けが保たなければならない、ハンドルによる要素指定の契約。
- [BE-0292](../BE-0292-xcuitest-bundled-runner/BE-0292-xcuitest-bundled-runner-ja.md) — 本項目が変更する
  ランナーをwheelの同梱物として配布しており、新しいトランスポートも同じ配布経路に乗る。
- [BE-0316](../BE-0316-ios-permission-alert-step/BE-0316-ios-permission-alert-step-ja.md) —
  `alertStore`と`/systemAlert`系のエンドポイントを導入し、単位4でそれらを独自のまとまりとして移行する
  根拠になっている項目。
- [BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn-ja.md)
  — 単位3が保たなければならない`actuationLock`という不変条件を導入した項目。
- [BE-0326](../BE-0326-scroll-to-element/BE-0326-scroll-to-element-ja.md) — 単位4で残る単一目的の
  エンドポイントの1つとして移行する`/scroll`を導入した項目。
- [BE-0362](../BE-0362-runner-http-queue-qos/BE-0362-runner-http-queue-qos-ja.md) — 本項目が置き換える
  同じトランスポート層をまだ手当てしている、未解決の提案。そのヘルスチェック応答の遅延という懸念は、
  単位2が測定するPoCの軸の1つになる。
- [swift-openapi-generator](https://github.com/apple/swift-openapi-generator)と
  [swift-openapi-runtime](https://github.com/apple/swift-openapi-runtime) — 単位1がビルドに組み込む
  Swiftの型とサーバープロトコルを生成し、`swift-tools-version:6.1`という下限を決めているツール。
- [Hummingbird](https://github.com/hummingbird-project/hummingbird)と
  [swift-openapi-hummingbird](https://github.com/hummingbird-project/swift-openapi-hummingbird) —
  単位2の候補H。
- [FlyingFox](https://github.com/swhitty/FlyingFox) — 単位2の候補F。
