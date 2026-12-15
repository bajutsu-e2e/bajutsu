[English](BE-0409-step-latency-ios-device-executor.md) · **日本語**

# BE-0409 — XCTest ランナー内の iOS 端末側ステップ実行機

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0409](BE-0409-step-latency-ios-device-executor-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装中** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0409") |
| 実装 PR | [#2964](https://github.com/bajutsu-e2e/bajutsu/pull/2964)（タップ合成のモード、`POST /scenario`、セレクタの移植、端末上で実行する単一タップ） |
| トピック | Platform support |
| 関連 | [BE-0114](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite-ja.md)、[BE-0310](../BE-0310-ios-accessibility-screen-change-readiness/BE-0310-ios-accessibility-screen-change-readiness-ja.md)、[BE-0396](../BE-0396-ios-sfsafariviewcontroller-tree/BE-0396-ios-sfsafariviewcontroller-tree-ja.md)、[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md)、[BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol-ja.md)、[BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) |
<!-- /BE-METADATA -->

## はじめに

[BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol-ja.md) は、端末側ステップ実行プロトコルを定義しています。このプロトコルは、次の 3 点を定めます。

- 端末へ移す処理
- ホスト側に残す処理
- 両プラットフォームが共有するセレクタ意味論の契約

このプロトコルは、Bajutsu の 1 ステップあたり 250〜500 ミリ秒という目標へ至る道筋です。ホスト側のドライバ調整だけでは、この目標に届きません。

この項目は、そのプロトコルの実装のうち iOS 側の半分です。XCTest ランナープロセスの内側に、ステップ実行機を加えます。実行機は、既存の `APIHandler` の HTTP サーバーの上に載ります。実行機は、セレクタの解決と条件の評価をネイティブに行います。ポーリングのたびに HTTP 経由でホスト側のドライバへ差し戻すことはしません。

## 動機

今日、iOS のアクチュエーションと読み取りはどちらも `XcuitestElementProvider` を経由します。ホストが発行する `query` や `tap` は、そのつど完全な HTTP 往復です。`wait for` ステップは、この方式で 50 ミリ秒ごとにポーリングします。`POST /tap` 単体でも、タップを合成する前に約 11 個の要素属性を順番に読み取ります。

解決と条件評価をランナープロセスの内側へ移せば、往復が 1 つなくなります。今日は、ポーリングのたびに、また属性を読むたびに、その往復が発生しています。ランナーはすでにアクセシビリティツリーを手元に持っています。そのため、中間の読み取りにホスト側との往復は要りません。

実行機ができたら、`tap` ステップを次の見積もりと照らし合わせます。

- `app.snapshot()` 1 回で約 35 ミリ秒
- 座標によるタップで 100〜200 ミリ秒
- settle の判定で 35〜70 ミリ秒
- ステップ全体でおよそ 200〜350 ミリ秒（スクリーンショットは臨界パスの外に出す）

後から読む人は、[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md) がドライバ内部調整を測定したのと同じ方法で、この見積もりを確かめられます。この実行機に対して、実際の `tap` ステップをトレースします。その結果を、今日の iOS の基準値である 0.95〜1.07 秒と比較します。

## 詳細設計

**実装の順番。** この項目は、関連する 4 項目のうち 3 番目で、順番は厳密です。

1. ドライバ内部調整の項目（[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md)）
2. 端末側プロトコル（[BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol-ja.md)）
3. この項目
4. Android 実行機（[BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md)）

**この項目への着手は、[BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol-ja.md) の完了を待ちました**。[BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol-ja.md) はすでに実装済みであり、この条件は満たされています。この項目は、[BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol-ja.md) のプロトコルとセレクタ意味論の契約を実装します。設計がまだ変わっている段階で着手していれば、設計が変わるたびに作り直しが必要になっていました。

[BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) も同様に、この項目が完了するまで着手してはいけません。2 つのプラットフォーム実行機をこの順に並べると、セレクタ意味論の移植を、この項目で先に 1 度だけ行えます。もう一方のプラットフォームは、その後で移植を繰り返します。移植とは、ここでは `resolve_unique` を Swift へ、Android 側では Kotlin へ移すことです。この移植で見つかった課題を、両プラットフォームがそれぞれ別々に発見し直す事態を避けられます。

### アプリ内 SDK ではなくランナープロセスを選ぶ理由

実行機は、アプリ内 SDK である BajutsuKit ではなく、XCTest ランナープロセスの内側で動かします。理由は 3 つです。

- BajutsuKit には、イベント注入とキーボード入力がない。frame を伴うアクセシビリティツリーと、スクリーンショット取得もない。`BajutsuTouch` はタッチを観測する swizzle であり、入力を合成しない。
- アプリプロセスの内側からは、SpringBoard の権限ダイアログとシステムキーボードに届かない。`SFSafariViewController` のコンテンツにも届かない。[BE-0396](../BE-0396-ios-sfsafariviewcontroller-tree/BE-0396-ios-sfsafariviewcontroller-tree-ja.md) は、そのコンテンツを読むために同じ境界を越える必要があった。
- プロセス境界があるので、実行機はアプリのクラッシュを観測できる。アプリ内の実行機は、検査対象のアプリとともに落ちる。

### 実行機

実行機は、既存の `APIHandler` の HTTP サーバーへの追加です。ステップの列（[BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol-ja.md) の段階 4 に沿ったもの）を受け取る `POST /scenario` を追加します。実行機は、次の 4 つの仕事をネイティブに行います。

1. **単一の `app.snapshot()` からセレクタを解決する**。ホスト側の `resolve_unique` セレクタロジックを Swift に移植する。このロジックは `bajutsu/common/drivers/base.py` にある。Swift の移植はランナー内で動く。属性ごとに新しく読み取らず、同じスナップショットに対して解決する。
2. **解決済み要素の frame 中心を座標でタップする**。実行機が属性を読み直すのは、stale を疑うときだけである。[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md) は、同じ技法について同じ立場を採っている。この項目は、その立場を実行機が行うすべてのタップへ広げる。座標タップの方式自体も新しくない。[BE-0396](../BE-0396-ios-sfsafariviewcontroller-tree/BE-0396-ios-sfsafariviewcontroller-tree-ja.md) が `SFSafariViewController` のコンテンツに対してすでに採っている。この作業単位は、着地前に検討が必要である。理由は [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md) が挙げるものと同じである。座標タップは、要素の移動という正しさのリスクをレイテンシと引き換えにする。そのため、stale 判定のフォールバックの正しさを確保する必要がある。詳しくは下の「検討した代替案」を参照。
3. **条件待ちを、ランナー内部だけで完結する `snapshot()` ループで確かめる**。ループは 30〜40 ミリ秒周期で回る。BajutsuKit の画面遷移シグナル（[BE-0310](../BE-0310-ios-accessibility-screen-change-readiness/BE-0310-ios-accessibility-screen-change-readiness-ja.md)）は、今日は Python 側の collector にしか届かない。シグナルをランナーまで届くよう拡張すれば、`settled` はこのシグナルを条件として使える。このシグナルが、ツリー差分のポーリングを置き換える。
4. **スクリーンショットと要素ツリーを非同期で返す**。どちらもステップの結果と一緒に、chunked transfer でステップごとに送る。これで、証拠取得は臨界パスの外にとどまる。ステップ自体の完了は、この臨界パスに対して測る。

### タップ合成の下限と、それを取り除く方法

最初の実装（[#2964](https://github.com/bajutsu-e2e/bajutsu/pull/2964)）で、この下限を測定しました。XCUITest を通した `POST /tap` は、iPhone Simulator で約 374 ミリ秒かかります。そのうち約 195 ミリ秒は、タッチが届いた後に経過します。テストデーモンが、戻る前にそこで待っています。イベント前のアイドル待ちは約 2 ミリ秒です。そのため、`waitForQuiescenceIncludingAnimationsIdle:` を無効化しても得るものはありません。この項目は、この待ちをそのまま残します。

この項目は、タッチを別の経路へ切り替えて下限を取り除きます。新しい設定キー `targets.<name>.driver.runner.tapSynthesis` が経路を選びます。

| 値 | 経路 | `POST /tap` の中央値 |
|---|---|---|
| `public` | XCUITest 自身のタップ。公開 API だけを使うデフォルト値 | 374 ms |
| `hid` | ランナーから Simulator へのデジタイザイベントの注入 | 83 ms |
| `inApp` | UIKit のイベントキューを通した、アプリ自身のプロセス内でのタッチ配送 | 107 ms |

`hid` と `inApp` は、Apple の private API に依存します。Xcode や iOS の更新で、この API が予告なく変わる可能性があります。そのため、デフォルト値は `public` のままです。`hid` は Simulator でしか動きません。`inApp` には、BajutsuKit をリンクしたアプリの Debug ビルドが必要です。`inApp` は、実機向けの経路です。

2 つの private な経路は、XCUITest がタップの前に行う 2 つの確認を保ちます。

- アイドル待ち
- アプリの手前にシステムアラートがないかの確認

ランナーは、タッチを送る前に経路を選びます。同じタッチを 2 度送ることはありません。高速な経路で届けられないタップは、XCUITest が届けます。例として、システムアラート、キーボード、別のプロセスの描くビューがあります。

4 つ目の経路として、XCUITest の private なイベント経路からイベントを送るものも作りました。この経路は `hid` より速くなく、`inApp` より移植性が高いわけでもありませんでした。そのため、この経路は取り下げました。

### ステップを端末へ移して測った結果

2 つ目のキー `driver.runner.stepExecution: device` は、単一のタップを 1 回の `POST /scenario` 呼び出しで送ります。ランナーは、同じ呼び出しの中でセレクタを解決してタップします。Simulator では、この変更による差はタップ 1 回あたり 3 ミリ秒以内です。ランナー自身のツリー読み取りは、約 36 ミリ秒かかります。ループバック HTTP 越しのホスト側の読み取りも同じです。このキーのデフォルト値は `host` のままです。往復のたびにトンネルを越える実機は、まだ測っていません。

ステップに残るコストは、証拠取得です。各ステップは 2 枚のスクリーンショットを撮り、1 枚あたり約 100 ミリ秒かかります。実行機の作業単位 4 は取得を臨界パスの外へ移し、このコストに対処します。作業単位 4 は、まだ着地していません。

## 検討した代替案

- **ランナー内で単一スナップショットから解決せず、属性をそのつど解決し続ける**。却下。この方式は、[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md) がすでにホスト側で狙っている冗長な読み取りのパターンそのものである。同じパターンを端末側で再現する新しい実行機は、この項目の動機の大半を失う。
- **実行機のセレクタ解決を、Swift へ移植せずホスト側のドライバ経由にする**。却下。セレクタ解決のためにホスト側へ回り道すると、この項目が取り除こうとしている往復が戻ってくる。今日のドライバに対するレイテンシの改善が残らない。
- **XCUITest の quiescence 待ちを、フォールバックとしてではなく最初から無効化する**。出発点としては却下。待ちの無効化は、文書化されていない private API に依存する。この待ちの実際の影響も、この項目の残りの設計を作ってトレースするまでわからない。実測した下限を条件とするフォールバックとして残せば、価値を確かめる前にこの脆さを引き受けずに済む。
- **座標タップの後、stale を疑うときだけでなく、常に identity を再検証する**。却下ではなく検討中。常に再検証するほうが安全なデフォルト値であり、出発点にもなる。ただし、再検証はタップのたびに属性読みの往復をもう 1 回加える。この往復が、作業単位 2 で節約した分の一部を打ち消す。stale 判定のヒューリスティックなら、通常の経路でも節約を保てる。たとえば、解決から注入までの間にアクチュエーションがなければ再検証を省く、というヒューリスティックがある。このヒューリスティックは、実行機が自身のタイミングについてすでに把握している情報と合う。どのヒューリスティックならデフォルトとして十分に安全かは、この作業単位の着地前に検討が必要である。下の進捗チェックリストでは、この選択を確定した設計ではなく未解決の論点として扱う。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

**順番の状態：ブロック解除済みです**。[BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol-ja.md) は実装済みとなり、[#2964](https://github.com/bajutsu-e2e/bajutsu/pull/2964) で作業が始まりました。

- [ ] `resolve_unique` のセレクタ意味論を Swift に移植する。移植は driver conformance suite
  （[BE-0114](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite-ja.md)）で検証する。この検証は、プロトコル項目のフィクスチャ拡張が着地した時点で行う。
- [x] `APIHandler` に `POST /scenario` を追加し、プロトコル項目の段階 4 に沿った
  ステップの列を受け付ける。
- [ ] 座標タップの後に identity を再検証するための、stale 判定のヒューリスティックを決めて
  文書化する。「検討した代替案」を参照。タップ自体の実装より前に、ヒューリスティックを決める。
- [ ] 解決済みの frame 中心に対する座標タップを、そのヒューリスティックを
  組み込んだ形で作る。
- [ ] [BE-0310](../BE-0310-ios-accessibility-screen-change-readiness/BE-0310-ios-accessibility-screen-change-readiness-ja.md) の画面遷移シグナルを、ランナープロセスへ直接届くように拡張する。このシグナルを
  `settled` の条件として使う。
- [ ] スクリーンショットと木の取得を臨界パスから外す。どちらもステップの結果とともに
  非同期で返す。
- [x] この実行機に対して実際の `tap` ステップをトレースし、ステップごとの壁時計時間をここに
  記録する。その時間を、上記の 200〜350 ミリ秒という見積もりと比較する。
- [x] 上記を行ってもなおタップ合成の下限が問題になる場合は、
  `waitForQuiescenceIncludingAnimationsIdle:` の無効化をフォローアップとして検討する。
- [x] `roadmap-id` ワークフローが `main` 上で 4 項目の ID を採番したら、`関連` の相互
  リンクを補う。相手は、ドライバ内部調整、端末側プロトコル、Android 実行機の各項目である
  （[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md) にある同じチェック項目を参照）。

**ログ**

- 2026-12-15：[#2964](https://github.com/bajutsu-e2e/bajutsu/pull/2964)。
  - 3 つのタップ経路と、セレクタの Swift への移植を追加した。
  - tap、type、wait、assert の各ステップ向けに `POST /scenario` を追加した。
  - 単一のタップを、端末側の 1 回の呼び出しで動かすモードを追加した。
  - iPhone Simulator では、セレクタによるタップとその直後の読み取りに、`public` で 419 ms
    かかる。同じ組が、`hid` では 96 ms、`inApp` では 100 ms かかる。
  - 52 シナリオのショーケーススイートは、4 台の Simulator で 3 つのモードすべてを実行した。
    内訳は iOS 18.6、iOS 26.5、iOS 27.3 の iPhone と、iOS 27.3 の iPad である。判定は 18.6 と
    26.5 の iPhone では 3 つのモードすべてで一致する。27.3 の 2 台では、ペーストを扱う 2 つの
    シナリオだけが異なり、`hid` でのみ成功する。
  - iOS 26.5 の iPhone でのスイートのステップ時間の合計は、`public` で 180 秒である。`hid` では
    136 秒、`inApp` では 146 秒になる。
  - quiescence 待ちを無効化した場合の測定では、改善がなかった。この結果を受け、最後の作業単位は
    判断によって閉じた。
- [#2964](https://github.com/bajutsu-e2e/bajutsu/pull/2964) の後に残る課題：
  - ユニットテストとショーケーススイートが、セレクタの移植を検証している。conformance suite による
    検証はまだなので、そのチェック項目は開いたままである。
  - 高速な経路は、タップの直前に要素を解決し直す。もう解決できないハンドルは、stale として
    報告する。座標タップの stale 判定の規則は、まだ書き出していない。
  - `hid` は、アプリがタッチを受け取る前に戻る。そのため、`hid` のタップ直後の読み取りは、前の
    画面を見ることがある。`inApp` は、UIKit がタッチを受け取った後に応答する。
  - アプリが「UIKit が `inApp` のタッチを受け取った」と確かめる仕組みは、約 200 シナリオで
    1 回タッチを取りこぼした。原因はわかっていない。
  - 高速な経路は、ヒット点が要素の枠の外にあるタップを XCUITest 経由で送る。横向きにした
    アプリではヒット点が枠の外になるため、そのタップは速くならない。
  - 実機での実行はまだない。

## 参考

- [BE-0114 — backend 非依存の挙動を検査する driver conformance suite](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite-ja.md)
- [BE-0310 — アクセシビリティの画面遷移通知による readiness 判定の精度向上](../BE-0310-ios-accessibility-screen-change-readiness/BE-0310-ios-accessibility-screen-change-readiness-ja.md)
- [BE-0396 — SFSafariViewController の要素ツリーをそれを描くプロセスから読む](../BE-0396-ios-sfsafariviewcontroller-tree/BE-0396-ios-sfsafariviewcontroller-tree-ja.md)
- [`bajutsu/common/drivers/base.py`](../../bajutsu/common/drivers/base)
- [`BajutsuKit/Runner/Sources/XcuitestElementProvider.swift`](../../BajutsuKit/Runner/Sources/XcuitestElementProvider.swift)
