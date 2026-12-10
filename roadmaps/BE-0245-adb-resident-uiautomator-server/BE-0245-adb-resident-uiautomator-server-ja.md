[English](BE-0245-adb-resident-uiautomator-server.md) · **日本語**

# BE-0245 — adb の読み取り向け常駐 UI Automator サーバ

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0245](BE-0245-adb-resident-uiautomator-server-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0245") |
| 実装 PR | [#1011](https://github.com/bajutsu-e2e/bajutsu/pull/1011)、[#1017](https://github.com/bajutsu-e2e/bajutsu/pull/1017)、[#1032](https://github.com/bajutsu-e2e/bajutsu/pull/1032)、[#1042](https://github.com/bajutsu-e2e/bajutsu/pull/1042)、[#1400](https://github.com/bajutsu-e2e/bajutsu/pull/1400) |
| トピック | プラットフォーム対応 |
| 関連 | [BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance-ja.md), [BE-0007](../BE-0007-android-backend/BE-0007-android-backend-ja.md), [BE-0233](../BE-0233-adb-clipboard-fidelity/BE-0233-adb-clipboard-fidelity-ja.md), [BE-0114](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite-ja.md), [BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci-ja.md) |
<!-- /BE-METADATA -->

## はじめに

Android の adb バックエンドでの画面読み取りは、iOS より 1 桁遅くなっています。その差はすべて、呼び出しごとの
起動コストです。`AdbDriver.query()` は毎回 `adb exec-out uiautomator dump` を呼び出します。この呼び出しは、
新しいインストゥルメンテーションを起動し、`UiAutomation` セッションを接続し、アイドルを待ち、ダンプして、
セッションを破棄します。1 回あたり約 2.4 秒かかります。同じ読み取りが idb では 0.1〜0.3 秒です。

この項目は、その起動コストを取り除きます。実行のあいだ**常駐する UI Automator インストゥルメンテーション**を
保ち、階層をローカルのソケット／HTTP 経由で問い合わせます。Appium の UiAutomator2 ドライバも同じ方式を
採っています。

この項目は、[BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance-ja.md) から切り出した
4 つ目（最後の、アーキテクチャ上の）作業単位です。検証に実機が必要で、インストゥルメンテーションの
パッケージ化も伴います。そのため、[BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance-ja.md) の高速ゲート内の変更には収まらず、別項目としました。

決定性の契約は崩しません。読み取りは条件待ちのままで、曖昧なセレクタは即座に失敗し、`run` の経路に LLM は
入りません。

## 動機

[BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance-ja.md) は、Android の実行が遅い原因を
画面読み取りに絞り込みました。低リスクな 2 つの削減と、adb の `_settle` の再調整を入れています。2 つの削減とは、ランナーのステップ末尾の読み取りの遅延と、
直前ステップのツリーを次ステップの `before` として再利用することです。

これらの削減は、読み取る**回数**を減らします。しかし下限は下げられません。下限とは、`uiautomator dump` の
**呼び出しごと**の約 2.4 秒です。[BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance-ja.md) の計測によれば、このコストはツリーのサイズ、圧縮、出力先に
依存しません。XML の転送や走査ではなく、インストゥルメンテーションの起動がコストの正体です。読み取りを
減らすだけでは、この下限を越えられません。必要な読み取りが 1 回約 2.4 秒かかる読み取り主体のバックエンドは、
[BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance-ja.md) の削減を入れてもなお、Android のシナリオ作成を重くします。

常駐セッションは、起動コストを実行全体で**一度だけ**払います。以降の各読み取りには、開いたままの
チャネルで応答します。これで iOS との 10〜20 倍の差が縮まります。読み取りは約 2.4 秒から約 0.1〜0.3 秒へ
下がる見込みです。パッケージ化したインストゥルメンテーションとそのライフサイクルというコストは現実に
あります。そのため、ノブではなく独立した項目にしました。見返りは、Android の読み取りが iOS の読み取りと
同程度に安くなることです。

常駐サーバは**一様でアプリに依存しない**部品です。テスト対象がどのアプリであっても駆動します。
これは on-device SDK と同じ性質です（[BE-0233](../BE-0233-adb-clipboard-fidelity/BE-0233-adb-clipboard-fidelity-ja.md)、
BajutsuKit／BajutsuAndroid）。どのターゲットも同一に使う一様なライブラリは、アプリごとの特別扱いではありません。
したがって、これらの SDK と同じ意味で prime directive 3（アプリ非依存）に収まります。ツール、ドライバ、
ランナーはターゲットをまたいで変わらず、シナリオも変えません。

## 詳細設計

変更は、adb ドライバが階層ダンプを**どう取得するか**に限られます。差し替えるのは
`AdbDriver._describe()`（[`bajutsu/drivers/adb.py`](../../bajutsu/common/drivers/adb)）の内部だけです。
パース（`parse_hierarchy`）、Elements への正規化、transient-empty のリトライ、`_settle`、セレクタと解決の
契約の全体は、いまのままです。

そのため、既存の adb テストとドライバ conformance スイート
（[BE-0114](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite-ja.md)）は、そのまま通り
続けます。既存の `uiautomator dump` 経路はフォールバックとして残します。常駐サーバが起動できない
デバイスも、今より悪くはなりません。

### 作業分解（MECE）

1. **常駐インストゥルメンテーションのパッケージと起動。** UI Automator のインストゥルメンテーションを
   同梱します（Appium の UiAutomator2 サーバと同じ形の `androidx.test` UiAutomator サーバ）。実行の
   はじめに、対象デバイスへインストールして起動します。このインストゥルメンテーションが、アプリに依存しない
   部品です。配布方法（プリビルド APK をリポジトリに置くか、必要に応じてビルドするか）を決めます。
   リポジトリ内の置き場所も決めます。どちらも on-device SDK のパッケージ方法
   （[BE-0233](../BE-0233-adb-clipboard-fidelity/BE-0233-adb-clipboard-fidelity-ja.md)）にならいます。

2. **階層問い合わせのチャネル。** アクセシビリティ階層をローカルのソケット／HTTP（常駐サーバへの
   `adb forward`）で公開します。「現在の階層をダンプする」要求と応答を定めます。応答は、現在の
   `uiautomator dump` の XML と同じ情報を持たせます。そうすれば、`parse_hierarchy`（またはそこへの薄い
   アダプタ）が同一の Elements を生み続けます。この単位は、セレクタの意味を変えません。変えるのは意味では
   なく転送です。

3. **`AdbDriver._describe()` を常駐チャネルへ切り替え、ダンプ経路をフォールバックに。** 常駐サーバが
   使えるときは、`_describe()` をそこへ通します。起動やチャネルの失敗時は、`adb exec-out uiautomator dump`
   （現在の経路）へフォールバックします。バックエンドは失敗せず、現在の挙動へ縮退します。`_describe()` より
   上は変えません。`query()` の transient-empty リトライ、`_settle`、`_resolve`、操作がそれにあたります。

4. **サーバのライフサイクルを実行に結びつける。** 常駐サーバは、デバイスのリースごとに一度起動します。
   実行の終了時（失敗や中断を含む）に停止し、デバイスにインストゥルメンテーションを残しません。専用の
   経路は作らず、既存のデバイスプール／リースのライフサイクルに畳み込みます。

5. **実機で検証し、リグレッションから守る。** 実機のエミュレータで、前後の 1 ステップあたりの読み取り
   実時間を記録します（[BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance-ja.md) の読み取り回数の物差しはすでにあります）。読み取りが約 0.1〜0.3 秒へ
   下がることを確認します。Android の e2e レーン
   （[BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci-ja.md)）を拡張し、
   常駐経路とダンプのフォールバックの両方を通します。実時間の CI ゲートはスコープ外とします。実時間は
   環境依存で不安定になるためです。[BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance-ja.md) と同じ方針です。

## 検討した代替案

- **呼び出しごとの `uiautomator dump` を保ち、読み取りを減らすだけにとどめる（[BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance-ja.md) の作業単位
  1〜3）。** すでに入っており有用です。しかし、1 回約 2.4 秒という読み取りの下限は越えられません。
  この項目が取り除くのは、まさにその下限です。両者は補い合います。読み取りを減らし、かつ読み取りを
  安くします。

- **`uiautomator dump --compressed`、またはデバイス上のファイルへ dump して `cat`。** [BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance-ja.md) の計測では、
  どちらも約 2.0〜2.5 秒で、改善しません。コストは XML のサイズや出力先ではなく、インストゥルメンテーション
  の起動だからです。[BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance-ja.md) で却下しており、ここでもボトルネックには効きません。

- **Appium の UiAutomator2 サーバをそのまま依存に取り込む。** 魅力的ですが、bajutsu が必要とするもの
  （常駐の階層ダンプ）に対して、大きな表面を持ち込みます。フル機能の Appium サーバ、そのコマンド群、
  そのバージョニングです。本設計は Appium の*方式*（ソケット越しに問い合わせる常駐インストゥルメン
  テーション）を借りますが、サーバ全体は取り込みません。再利用と最小実装の境目は、実装時の論点です。

- **読み取りをまたいで `uiautomator` シェルプロセスを常駐させて使い回す。** 効きません。シェルを
  開いたままにしても、`uiautomator dump` の各呼び出しは自前のインストゥルメンテーションを起動します。
  起動コストはシェルごとではなく、ダンプごとに払われます。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 常駐 UI Automator インストゥルメンテーションのパッケージと起動（アプリに依存しない部品。配布方法を決める）。
- [x] 階層問い合わせのチャネル（ローカルのソケット／HTTP）を定め、その応答を `parse_hierarchy` がそのまま消費できるようにする。
- [x] `AdbDriver._describe()` を常駐チャネルへ切り替え、`uiautomator dump` をフォールバックとして残す。
- [x] 常駐サーバのライフサイクルをデバイスのリースに結びつける（一度起動し、実行の終了・失敗時に停止）。
- [x] 実機で検証し（読み取りが約 0.1〜0.3 秒へ）、Android の e2e レーンで常駐経路とフォールバックの両方を守る。

ログ:

- PR-A（[#1011](https://github.com/bajutsu-e2e/bajutsu/pull/1011)）— 常駐チャネルへの切り替え（作業単位 3）に向けた、Python のみ・実機不要の足場です。
  `AdbDriver` に注入できる `fetch_hierarchy` の継ぎ目を足しました。`_describe()` は `_read_source()`
  経由で読み取り、常駐フェッチが設定されていればそれを使い、`AdbResidentError` のときは警告を大きく
  出して `uiautomator dump` へ縮退します。`parse_hierarchy` と `_describe()` より上（transient-empty
  リトライ・`_settle`・`_resolve`・操作）は変えず、既定（フェッチなし）はいまのダンプ都度読み取りの
  ままなので、チェックはまだ 1 つも付きません。作業単位 2 の階層問い合わせチャネル（`adb forward` による
  トランスポートとその HTTP ハンドシェイク）はまだ書いておらず、後続の PR で入ります。
- PR-B（[#1017](https://github.com/bajutsu-e2e/bajutsu/pull/1017)）— 常駐サーバ本体と、その配布方法の決定
  です（作業単位 1〜2 のサーバ側）。`BajutsuAndroidUIAutomatorServer/` を足しました。これは自己完結した Gradle
  プロジェクト（ラッパーを追跡下に置くので、新しいクローンは Android SDK だけでビルドできます）で、
  `androidTest` のインストルメンテーションを収めます。`am instrument -w` が返らないブロッキング `@Test`
  を走らせ、`UiAutomation` セッションを一つ温かいまま保ち、ループバックの素の `ServerSocket`（HTTP
  ライブラリなし）越しに `GET /source` へ `UiDevice.dumpWindowHierarchy()` の XML で答えます。この XML
  の形式は `parse_hierarchy` がすでに解析している `AccessibilityNodeInfoDumper` のものです。配布方法
  は追跡下の `gradlew` を通じた必要時ビルドとし（XCUITest ランナーや showcase の Android ビルドと同じ
  流儀）、ビルド済みの APK をリポジトリに置きません。API 34 のエミュレータで手で確認しました。ソケットを
  束ねるためにホストアプリが必要とする `INTERNET` 権限を足したうえで、サーバは常駐し続け、`GET /source`
  は `parse_hierarchy` がそのまま解析できる階層 XML を返します。この確認は、作業単位 2 に残る等価化の作業
  も明らかにしました。`UiDevice.dumpWindowHierarchy()` は*すべての*ウィンドウをたどるので、プラットフォーム
  の `uiautomator dump` が対象ウィンドウに絞って除く SystemUI のステータスバーのツリー（時計・Wi-Fi・
  電池・通知アイコン、29 ノード）を含みます。アプリの内容は同一ですが、両者が同じ Element を返すように
  常駐側のダンプを対象ウィンドウへ絞る作業は、`adb forward` のクライアントトランスポートと
  `fetch_hierarchy` の配線とともに PR-C へ回します。そこなら端から端まで回帰テストできるからです。チェック
  を付けないのも同じ理由です。その配線が入るまで、読み取りは常駐経路を通りません。レビューでは、受け付けた
  ソケットに足した読み取りタイムアウト（シングルスレッドの受け付けループを堅牢にする際の `soTimeout`）が
  読み取りしか束ねず、応答の途中で相手が止まると書き込み側から同じようにループを塞ぎうる点も指摘されました。
  書き込み側の上限は、この足場ではなく PR-C のトランスポート堅牢化とその回帰テストと一緒に入れます。ビルドの
  CI 配線は後続スライスへ延期します。
- PR-C（[#1032](https://github.com/bajutsu-e2e/bajutsu/pull/1032)）— Python 側のトランスポート
  配線です（作業単位 1 の起動、2、3、4）。`bajutsu/adb.py` に `adb forward`、`am instrument`、install
  のコマンドビルダを足しました。新しい `bajutsu/adb_resident.py` には次を収めます。`fetch_source`（標準
  ライブラリの `http.client` による `GET /source`。デコード失敗を含めチャネルの不具合はすべて
  `AdbResidentError` にして、ドライバが必ずきれいに縮退するようにします）、`narrow_to_active_window`
  （SystemUI の装飾ウィンドウを取り除き、常駐側の `dumpWindowHierarchy` XML が `uiautomator dump` と
  同じ Element に解析されるようにします。作業単位 2 の等価化で、二つのウィンドウを持つ木を手で組んで
  ゲートでテストします）、`ResidentServer` のライフサイクル（両方の APK を導入し、ブロッキングの
  インストルメンテーションを起動し、`adb forward tcp:0` を張り、上限つきの接続リトライで起動を待ち
  （固定スリープではなく条件待ちです）、`stop` でクライアントを回収してデバイス側のパッケージを
  force-stop し、フォワードを外します）。`make_driver` は `fetch_hierarchy` を `AdbDriver` へ渡し、
  `AndroidEnvironment` はリースごとにサーバを起動し、teardown で停止します（失敗や中断でも動きます）。
  読み取りの不具合はラッチします。最初の `AdbResidentError` の後はそのリースの残りでチャネルを無効にする
  ので、実行途中でチャネルが死んでも読み取りごとに再ログや接続タイムアウトの再支払いをしません。チャネルは
  e2e レーンがサーバをビルドして導入するまで `BAJUTSU_ADB_RESIDENT` による**オプトイン**です。設定しなければ
  adb バックエンドはこれまでどおり `uiautomator dump` で読み取ります。応答の途中でサーバが止まった場合は
  クライアントのソケットタイムアウトが上限になり（`AdbResidentError` からダンプへフォールバックします）、
  PR-B が挙げた書き込み側の塞がりは bajutsu の側からは押さえられます。サーバ側の書き込み上限は実機スライスの
  小さな堅牢化として残します。ここまではすべて実機不要でゲートでテストしています。実機での実測（約 0.1〜0.3
  秒）と e2e レーンでの両経路の担保（作業単位 5）は PR-D に入り、そこでチャネルを既定で有効にします。その
  ためこのボックスは未チェックのままです。
- PR-D ([#1042](https://github.com/bajutsu-e2e/bajutsu/pull/1042)) — 作業単位 5。チャネルを
  既定で有効にし、CI で両経路を守ります。`_make_resident` は、サーバの APK がビルド済み（`server_apks_built`、
  `make -C BajutsuAndroidUIAutomatorServer build`）のときは常駐チャネルで読み取り、そうでなければ `uiautomator dump` へ
  フォールバックするようになりました。これにより `BAJUTSU_ADB_RESIDENT` はオプトインのフラグから上書き用の
  スイッチへ変わります（`0` はビルド済みのツリーでもダンプ経路に固定し、`1` は常駐経路を強制して未ビルドなら
  はっきりと degrade します）。Android の e2e レーン（`android-e2e.yml`）はエミュレータを起動する前にサーバを
  ビルドするので、`e2e`／`e2e-golden`／`e2e-visual` は常駐チャネルを通り、新しい `e2e-fallback` ターゲットが
  同じ golden をチャネル無効で走らせ直します。同じ golden が両経路の要素ツリーの一致を示すので、常駐経路と
  `uiautomator dump` フォールバックは毎回の実行で両方とも動きます。ステップごとの実測は表明しません（ハードな
  CI の実測ゲートは [BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance-ja.md) と同様に対象外です）。エミュレータ上の常駐チャネルでの golden 一致が、実機での
  正しさの確認です。`drivers.md` と `architecture.md`（両言語）は常駐チャネル優先の読み取りを記述するように
  なりました。レーンが初めて緑になる過程で、速い読み取りが露呈した常駐経路とダンプ経路の非等価が 3 つ見つかり、
  両経路が同じツリーを返すようにここですべて直しました。1 つめは、常駐サーバがダンプの前に `UiDevice.waitForIdle()`
  を呼ぶようにした点です（ダブルタップの非同期なアクセシビリティ値がまだ伝播していないうちに速い読み取りが
  スナップショットしていました。`uiautomator dump` は idle を待つのでこの差は現れませんでした）。2 つめは、
  `AdbDriver._settle` を固定の読み取り回数ではなく実時間の締め切りで区切るようにした点です（[BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance-ja.md) の 3 回上限は
  約 2.4 秒の読み取りがループの間隔を作る前提でしたが、約 0.1 秒の常駐読み取りは静定の窓を潰し、まだ動いている
  ツリーを静定済みとして通してしまい、スクロール直後の tap が古い座標に当たっていました）。3 つめは、末尾の
  `expect` を 1 回の読み取りではなく条件待ち（`bajutsu/orchestrator/loop.py`）にした点です。操作がツリーへ映す値は
  操作が返った少しあとに届くことがあり（Compose は `content-desc` を非同期に再コンポーズします）、遅いダンプ読み取りは
  偶然それを待っていたので、速い読み取りは更新前の値をとらえていました。この待ちの上限はレーン既定の待ち下限
  （`BAJUTSU_MIN_WAIT_TIMEOUT`）で、Android レーン以外では 1 回の読み取り（いまの挙動）のままです。再読み取りは UI
  ツリーだけを対象とし、ツリーの再読み取りでは解消しえない失敗だけが残った時点で終えます。これで項目は完了します。
- 上記の実時間による settle は、スクロール後の tap が古い座標を撃つ 2 通りの経路のうち、片方だけを塞ぎます。
  実時間の締め切りは、読み取りから「動いている」と見えるツリーをとらえます。連続する 2 回の読み取りが食い違い、
  poll が続くからです。いっぽう、ジェスチャをまだ publish していないツリーは、何も動いていないように見えます。
  どの読み取りも互いに一致し、その frame はすでに誤っているのです。`smoke (adb)` レーンで `gestures` が
  間欠的に落ちていたのは、後者でした。ランナーがステップごとにツリーとスクリーンショットを収めるので、その実行
  自身の artifact に一連の経過が残っていました。`swipe` が Log フォームを 73px スクロールしたのに、ジェスチャから
  1.2 秒後まで連続 4 回の読み取りがすべて swipe 前の frame を報告し、しかも該当ステップのスクリーンショットは
  1 ピクセルも違いません。値が遅れて届いたという説明は、これで否定できます。そのため `longPress` は対象の実際の
  下端より 10px 下を狙って隙間を押し、1 秒後の `doubleTap` は追いついたツリーで解決して命中しました。2 つの経路を
  分けられるのは「射影がジェスチャ開始時のものと違う」という条件だけなので、`AdbDriver` は pan を撃つときにその
  射影を記録し、次に座標を解決する前に読み直します。上記の安定 poll はそのあとも走ります。追いつきは一括では
  起きず、Android は node の bounds を 1 つずつ publish し直すため、追いつきの途中に当たった読み取りは新しい
  frame と古い frame を混在させるからです。
- 「記録した射影と違う」が「追いついた」を意味するには、3 つの限定が必要でした。いずれも失敗した実行ではなく、
  最初の実装をレビューして見つけたものです。torn な読み取りは、解決対象の要素については古い frame を持ったまま
  「違う」ので、違う射影が一定時間保たれることも要求します。そして通常の `wait` や `assert` の読み取りで torn な
  ものを追いついたと数えてしまうと、その保持時間の判定自体を飛ばし、次の actuator に部分的に古いツリーを渡します。
  退化した読み取りはどの実在の射影とも違うので、数えると、読み取り経路自身がまだリトライしているツリーに予算を
  使います。さらに、途中の actuation より前の読み取りから記録した baseline は、baseline が無いよりも悪いです。
  ジェスチャ後の最初の読み取りがそこから動き、pan が publish されたと数えられて、barrier が黙って何もしなく
  なります。だから前回の読み取り以降に何かが actuate していれば baseline を読み直し、すべての actuator は
  キャッシュした射影を stale と印す 1 つのヘルパを通します。
- 直前の actuation が pan そのものである場合は、baseline の読み直しだけでは足りません。読み取りが pan 前の
  画面を返すので、新しい baseline が先の pan より前のものになります。すると先の pan の publish を新しい pan の
  ものと取り違え、新しい pan の差分は待たれません。pan が 2 つ連続するのは、まさに今回失敗していたシナリオの
  形です。連続する `swipe` ステップは `query()` と `resolve_unique` で端点を解決し `_settle` に到達しないので、
  そのあいだに barrier を待ち切るものが何もありません。そこで pan は、自分の baseline を取る前に未解決の
  barrier を待ち切ります。pan が 1 つだけなら待つ barrier が無いので、何も支払いません。

## 参考

[BE-0234 — adb のシナリオ実行を高速化する](../BE-0234-adb-run-performance/BE-0234-adb-run-performance-ja.md)、
[BE-0007 — Android バックエンド](../BE-0007-android-backend/BE-0007-android-backend-ja.md)、
[BE-0233 — adb クリップボードの実機忠実度](../BE-0233-adb-clipboard-fidelity/BE-0233-adb-clipboard-fidelity-ja.md)、
[BE-0114 — ドライバ conformance スイート](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite-ja.md)、
[BE-0208 — CI での Android 実機 e2e](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci-ja.md)、
[`bajutsu/drivers/adb.py`](../../bajutsu/common/drivers/adb)、
`bajutsu/adb.py`
