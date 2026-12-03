[English](../drivers.md) · **日本語**

# ドライバ抽象、バックエンド、環境管理

> ひとつの `Driver` インターフェースの裏に[バックエンド](glossary.md#driver-backend-actuator-platform)を置きます。
> バックエンドは、`xcuitest`（iOS Simulator）、`adb`（Android エミュレータ）、`playwright`（web ブラウザ）、
> テスト用のインメモリ `fake` です。バックエンドごとの能力差は、抽象側で吸収します。
> プラットフォーム対応のレジストリが、target の `platform` から actuator を選びます。
> アプリの起動（boot/launch）は、iOS では `simctl` ラッパが、Android ではその双子である `adb` ラッパが担います。
>
> 実装: `bajutsu/common/drivers/`（`base.py` / `xcuitest.py` / `adb.py` / `playwright.py` / `fake.py`）・
> `bajutsu/common/backends.py` ・ `bajutsu/common/backend_cli/simctl.py` ・ `bajutsu/common/backend_cli/adb.py`。

関連: [selectors](selectors.md)（解決） · [concepts の安定度順ラダー](concepts.md#5-安定度順ラダーstability-ladder) · [run-loop](run-loop.md)

---

## Driver Protocol

すべてのバックエンドが満たす共通インターフェースです（`base.py`、`runtime_checkable` な `Protocol`）。
**操作（tap/type/swipe/wait/query）を行うのは actuator だけです**。

```python
class Driver(Protocol):
    def query(self) -> list[Element]: ...           # 画面の要素ツリー
    def tap(self, sel: Selector, *, timeout: float | None = None) -> None: ...   # timeout は css 専用（BE-0525）
    def tap_point(self, p: Point) -> None: ...       # 生座標 tap（システムアラート等）
    def long_press(self, sel: Selector, duration: float, *, timeout: float | None = None) -> None: ...
    def swipe(self, frm: Point, to: Point) -> None: ...    # 素のポインタドラッグ（座標形）
    def scroll(self, frm: Point, to: Point) -> None: ...   # 慣性なしの方向指定スクロール（BE-0227, BE-0326）
    def type_text(self, text: str) -> None: ...
    def wait_for(self, sel: Selector) -> bool: ...   # 単発チェック：現在の画面に一致するか
    def screenshot(self, path: str) -> None: ...
    def capabilities(self) -> set[str]: ...          # 提供能力（actuator / フォールバック解決用）
```

> **`wait_for` について**: 契約上、単発チェックです（BE-0118）。現在の画面を一度だけ確認して返し、ループはしません。
> 締め切りまでのポーリングは、共有ヘルパ `base.wait_until` に集約してあります。
> そのため、呼び出し側が渡す `timeout` は、どの backend でも同じ実時間を意味します。
> 各ドライバがそれぞれのループを持つことはありません。
> run ループ自身の条件待機は、これとは別の仕組みです。orchestrator が `query()` を直接ポーリングします
> （`_wait`、[run-loop](run-loop.md#待機条件待機)）。
> `wait_until` を使うのは、このループの外側の呼び出し側（たとえば `golden_assert`）だけです。

### 能力（`Capability`）

`capabilities()` はトークンの集合を返します。この集合は、actuator 選択、証跡のフォールバック解決、
**プリフライト能力検査**（後述）に使います。

[iOS と Android のドライバの機能差](platform-parity.md)は、モバイルの 2 つのバックエンドの差を挙げています。
それぞれの差を、埋めるべき不足か不要な機能かに分けています。

| 能力 | 意味 | xcuitest | adb | playwright | fake |
|---|---|:--:|:--:|:--:|:--:|
| `query` | 要素ツリー取得 | ✅ | ✅ | ✅ | ✅ |
| `elements` | 要素ダンプ証跡 | ✅ | ✅ | ✅ | ✅ |
| `screenshot` | スクリーンショット | ✅ | ✅ | ✅ | ✅ |
| `semanticTap` | id/label で直接タップ（座標不要） | ✅ | — | ✅ | ✅ |
| `conditionWait` | ネイティブ条件待機 | ✅ | — | ✅ | ✅ |
| `network` | ネイティブネットワーク監視 | — | — | ✅ | — |
| `video` | シナリオ全体の動画記録（BE-0467。iOS では Simulator のみ） | ✅ | ✅ | ✅ | — |
| `deviceLog` | シナリオ全体のデバイスログまたはブラウザのコンソール（BE-0467。iOS では Simulator のみ） | ✅ | ✅ | ✅ | — |
| `appTrace` | シナリオ全体のアプリのログトレース。iOS は `os_log`、Android はタグで絞った `logcat`（BE-0467、BE-0478。iOS は Simulator のみ） | ✅ | ✅ | — | — |
| `multiTouch` | 2 本指ジェスチャ（pinch / rotate） | ✅ | ✅ | ✅ | ✅ |
| `webView` | アプリが埋め込んだ WebView の DOM を問い合わせてタップする（実行ごとに付与し、静的な宣言はなし。iOS は BajutsuKit の WebView ブリッジ（BE-0037）、Android は Chrome DevTools Protocol（BE-0482）が付与） | — | — | — | — |
| `textSelection` | フォーカス中フィールドの全選択と、クリップボードへのコピーとペースト | ✅ | ✅ | ✅ | ✅ |
| `pressKey.Enter` | `press` で `Enter` キーを送る（BE-0527） | ✅ | ✅ | ✅ | ✅ |
| `pressKey.Escape` | `press` で `Escape` キーを送る（BE-0527） | — | ✅ | ✅ | ✅ |
| `pressKey.Tab` | `press` で `Tab` キーを送る（BE-0527） | — | ✅ | ✅ | ✅ |
| `pressKey.Space` | `press` で `Space` キーを送る（BE-0527） | ✅ | ✅ | ✅ | ✅ |
| `pressKey.Backspace` | `press` で `Backspace` キーを送る（BE-0527） | ✅ | ✅ | ✅ | ✅ |
| `pressKey.Delete` | `press` で `Delete` キーを送る（BE-0527） | — | ✅ | ✅ | ✅ |
| `pressKey.ArrowUp` | `press` で `ArrowUp` キーを送る（BE-0527） | — | ✅ | ✅ | ✅ |
| `pressKey.ArrowDown` | `press` で `ArrowDown` キーを送る（BE-0527） | — | ✅ | ✅ | ✅ |
| `pressKey.ArrowLeft` | `press` で `ArrowLeft` キーを送る（BE-0527） | — | ✅ | ✅ | ✅ |
| `pressKey.ArrowRight` | `press` で `ArrowRight` キーを送る（BE-0527） | — | ✅ | ✅ | ✅ |
| `pressKey.Home` | `press` で `Home` キーを送る（BE-0527） | — | ✅ | ✅ | ✅ |
| `pressKey.End` | `press` で `End` キーを送る（BE-0527） | — | ✅ | ✅ | ✅ |
| `pressKey.PageUp` | `press` で `PageUp` キーを送る（BE-0527） | — | ✅ | ✅ | ✅ |
| `pressKey.PageDown` | `press` で `PageDown` キーを送る（BE-0527） | — | ✅ | ✅ | ✅ |
| `selectOption` | ネイティブ `<select>` を値で設定（web のみ） | — | — | ✅ | ✅ |
| `urlNavigation` | `navigate` でシナリオの途中に URL を開く（web のみ。BE-0464） | — | — | ✅ | ✅ |
| `viewportResize` | `setViewport` でシナリオの途中にページのサイズを変える（web のみ。`runsOn.browser.emulate` にデバイスプリセットを指定したターゲットでは外れる。BE-0528） | — | — | ✅ | ✅ |
| `openUrl` | `openUrl` でシナリオの途中に URL を OS へ渡す（iOS と Android。BE-0487） | ✅ | ✅ | — | ✅ |
| `elementAttribute` | `attribute` アサーションのために要素の HTML 属性を 1 つ読み取る（web のみ。BE-0466） | — | — | ✅ | ✅ |
| `cssSelector` | `tap` / `doubleTap` / `longPress` のために、標準の CSS セレクタをページに対して解決する（web のみ。BE-0525） | — | — | ✅ | — |
| `fullPageScreenshot` | `fullPage: true` の `visual` アサーションのために、スクロールできるページ全体を取得する（web のみ、BE-0536）。ブラウザの種別ごとに絞り込む。web バックエンドが宣言するので、ジョブはワーカーまで届く。実行ごとにこのトークンを保つのは、計測済みの `chromium` だけだ。 | — | — | ✅ | — |
| `handleSystemAlert` | iOS SpringBoard の許可プロンプトのボタンをネイティブにタップ | ✅ | — | — | ✅ |
| `resolveAlerts` | 画面を読むリクエストの中で、ポリシーが指定するシステムアラートに答える（BE-0461、iOS のみ） | ✅ | — | — | — |
| `pickerWheel` | ホイール型のピッカーを指定した行へ設定（Android の `NumberPicker` は常駐サーバー経由。BE-0480） | ✅ | ✅ | — | ✅ |
| `handleTipkitTip` | 操作をブロックしている Apple TipKit の tip を閉じる（iOS のみ） | ✅ | — | — | ✅ |
| `appContext` | インストール済みの別アプリを前面に出し、`app:` ステップで操作する | ✅ | ✅ | — | ✅ |
| `selectPhotos` | システムの写真選択画面から位置を指定して画像を選ぶ（iOS の `PHPickerViewController`。Apple Silicon の Simulator では除外。adb では Android 13 以降の写真選択画面） | ✅ | ✅ | — | ✅ |
| `handleNotificationBanner` | 前面の通知バナー（BE-0416）や Android のヘッドアップ通知（BE-0496）の位置を報告し、スワイプで消す | ✅ | ✅ | — | ✅ |
| `deviceControl.setLocation` | 疑似 GPS 位置の設定 | ✅ | ✅ | — | — |
| `deviceControl.clipboard` | クリップボードの読み取り / 書き込み / クリア | ✅ | ✅ | — | — |
| `deviceControl.push` | プッシュ通知の配信 | ✅ | ✅ | — | — |
| `deviceControl.clearKeychain` | キーチェーンのクリア | ✅ | — | — | — |
| `deviceControl.background` | アプリのバックグラウンド化 | ✅ | ✅ | — | — |
| `deviceControl.foreground` | アプリを前面に出す（起動していなければ起動する） | ✅ | ✅ | — | — |
| `deviceControl.statusBar` | ステータスバーの上書き / クリア | ✅ | ✅ | — | — |
| `deviceControl.permissions.location` | `location` の権限を付与 / 取り消す（BE-0276） | ✅ | ✅ | — | — |
| `deviceControl.permissions.camera` | `camera` の権限を付与 / 取り消す（BE-0276） | ✅ | ✅ | — | — |
| `deviceControl.permissions.microphone` | `microphone` の権限を付与 / 取り消す（BE-0276） | ✅ | ✅ | — | — |
| `deviceControl.permissions.contacts` | `contacts` の権限を付与 / 取り消す（BE-0276） | ✅ | ✅ | — | — |
| `deviceControl.permissions.photos` | `photos` の権限を付与 / 取り消す（BE-0276） | ✅ | ✅ | — | — |
| `deviceControl.permissions.calendar` | `calendar` の権限を付与 / 取り消す（BE-0276） | ✅ | ✅ | — | — |
| `deviceControl.permissions.notifications` | `notifications` の権限を付与 / 取り消す（BE-0276） | — | ✅ | — | — |
| `deviceGroup` | デバイスグループのターゲットで 1 台のデバイスを共有する（BE-0447、iOS は Simulator のみ） | ✅ | ✅ | — | ✅ |
| `renderGrid` | 描画された画面を、デバイス側で計算した輝度グリッドとして取得する（BE-0547。iOS は Simulator のみ） | ✅ | ✅ | — | — |

> `deviceControl.*` トークンは、`DeviceControl` 一族を操作ごとに分割したものです
> （BE-0212。BE-0128 の粗い `deviceControl` から分割しました）。
> これにより、バックエンドは自分が忠実に実現できる操作だけを公開できます。
> 部分的にしか実現しないバックエンドも、残りを誤って公開せずに済みます。
> XCUITest は `simctl` を通じて一族全体を実現します。
> Android エミュレータは、`permissions.*` の 7 サービスを含め、`clearKeychain` 以外のすべてを実現します（BE-0478）。
> Android には `clearKeychain` が消すキーチェーンがありません。
> `background` と `foreground` は、BE-0447 が分けるまで 1 つの `appLifecycle` トークンでした。
> デバイスグループの後から入るメンバーは `foreground` で起動するので、分ける必要がありました。

> adb は**リーンな端**に位置し、**frame 中心の座標**で操作します。
> semantic tap を持たないため、run ループは `query()` で要素を一意に確定し、その中心をタップします。
> 一方 XCUITest は豊かな端に位置します。identifier で直接 tap し、ネイティブの条件で待機し、
> `pinch` / `rotate` をネイティブに実行します。
>
> adb が公開する能力は次のとおりです。
>
> - `query` / `elements` / `screenshot`。
> - `multiTouch`。常駐サーバーが注入する 2 本指ジェスチャ、または rooted device での `sendevent` スイープです（BE-0232）。
> - `textSelection`。`Ctrl+A` / `Ctrl+C` のキー入力で実現します（BE-0265）。
> - エミュレータが実現できるデバイス制御のサブセット。`deviceControl.setLocation`、
>   `deviceControl.clipboard`（BE-0211）、`deviceControl.foreground`、`deviceControl.background`、
>   `deviceControl.statusBar`（BE-0478）です。
> - `deviceControl.push`。アプリ内の BajutsuAndroid のプッシュレシーバを通じて届けます（BE-0498）。
> - `deviceControl.permissions.*` の 7 サービス。`pm grant` / `pm revoke` で実現します（BE-0276）。
> - `deviceGroup`（BE-0447）。
> - `appContext`。`am start` による `app:` ステップです。
> - 証跡種別の `video`、`deviceLog`、`appTrace`。`screenrecord`、`logcat`、タグで絞った `logcat` で実現します（BE-0467、BE-0478）。
>
> `clearKeychain` は、Android にキーチェーンがないため公開しません。
>
> `fake` ドライバは、テストでそれらのコードパスを動かすためだけに、より広い能力集合
> （semanticTap / conditionWait / multiTouch）を公開します。
>
> `playwright`（web）ドライバが公開する能力は次のとおりです。
>
> - `semanticTap` / `conditionWait`。Playwright がネイティブに持っています。
> - `network`。アプリ側の協力なしに通信を観測しスタブできる**初めてのネイティブネットワーク対応バックエンド**です。
> - `multiTouch`。Chromium DevTools プロトコルの `Input.dispatchTouchEvent` で pinch / rotate を合成します（BE-0054）。
> - 証跡種別の `video` と `deviceLog`。ブラウザコンテキストの録画とコンソールです（BE-0467）。

### プリフライト能力検査（BE-0082）

バックエンドの能力集合は静的です。選んだ actuator が持たない能力をシナリオが必要とするかどうかは、
デバイス作業の前に分かります。run の開始時（actuator を選んだ後、最初のデバイスを lease する前）に、
runner は各シナリオを actuator の能力と照合します（`bajutsu/common/capability/capability_preflight.py`）。
未対応のシナリオは、集約した 1 つの理由（`UnsupportedAction` 相当）を付けて、即座に失敗させます。
デバイスを起動してから途中で失敗するのを避けるためです（prime directive #2：速く明確に失敗する）。

検査は (シナリオ, 能力集合) の純粋関数で、デバイスも時計も使いません。
シナリオ単位で働くので、未対応のシナリオだけが失敗し、残りは実行されます。

検査が門にするのは、能力集合で明確に判定できる**真の hard requirement** だけです。

- `pinch` / `rotate` は `multiTouch` を必要とします。
- `selectOption` は `selectOption` トークンを必要とします。web だけで通る `<select>` の切り替えなので、
  iOS / Android はデバイス作業の前に拒否されます。
- `navigate` は `urlNavigation` を必要とします（web 専用）。`web:` / `app:` ブロックの中にあっても拒否されます。
- `openUrl` は `openUrl` を必要とします（iOS と Android）。`app:` ブロックの中にあっても拒否されます。
  `web:` ブロックの中の `openUrl` は、ファイルを読み込む時点でシナリオのモデルが拒否します。
  検査がブロックの中まで追う構文には、`navigate`、`openUrl`、`setViewport`、`attribute`、`css` セレクタ、全ページの `visual` などがあります。
- `setViewport` は `viewportResize` を必要とします（web 専用。BE-0528）。
  `runsOn.browser.emulate` にデバイスプリセットを指定したターゲットはこのトークンを持たないので、そこでも拒否されます。
- `attribute` アサーションは `elementAttribute` を必要とします（web 専用。BE-0466）。
  `expect`、ステップの `assert`、`if` と `interrupts` の条件、`web:` / `app:` ブロックの中、
  `interrupts` の復旧ステップのどこにあっても見つけます。そのため、iOS の WebView コンテキストも拒否されます。
- `fullPage: true` の `visual` アサーションは `fullPageScreenshot` を必要とします（web 専用。BE-0536）。
  `attribute` アサーションと同じ場所を探します。
  web ターゲットがこのトークンを持つのは、全ページのキャプチャを計測済みのブラウザ種別だけで、現時点では `chromium` のみです。`chrome` と `edge` は持ちません。
  ほかの種別の `serve` ジョブは、キューに残らずワーカーまで届き、ワーカーが拒否します。
- `tap` / `doubleTap` / `longPress` の `css` セレクタは `cssSelector` を必要とします（web 専用。BE-0525）。
  検査の範囲は `web:` / `app:` ブロックと `interrupts` の復旧ステップの中まで。iOS の WebView コンテキストもアプリをまたぐコンテキストも CSS を解決せず、どちらのブロックの中でも拒否の対象。
- `select` / `copy` / `paste` は `textSelection`（全選択と、クリップボードへのコピーとペースト）を必要とします。
  web コンテキストはこれらについて座標専用で、3 つとも拒否します。
  `delete` / `clear` は、どのバックエンドも `delete_text` を実現できるので門にしません。
- `press` ステップ：そのキーのトークン `pressKey.<Key>` が必要（BE-0527）。
  調べる範囲は `app:` ブロックと `interrupts` の復旧ステップの中まで。
  `web:` ブロックの中の `press` は、WebView コンテキストがキーを送れないので、バックエンドの宣言によらず停止。
- `visual` アサーションは `screenshot` を必要とします。
- `handleSystemAlert` は `handleSystemAlert` トークンを必要とします。公開するのは xcuitest だけです。
- `setPickerValue` は `pickerWheel` トークンを必要とします。公開するのは xcuitest と adb です。
  ホイール型のピッカーはモバイルのネイティブなコントロールなので、web は作業の前に拒否されます。
- 各デバイス制御ステップは、自分の操作に対応するトークンを必要とします。
  `setLocation` は `deviceControl.setLocation`、クリップボードのステップは `deviceControl.clipboard`、
  `push` は `deviceControl.push`、という具合です。
  この操作ごとのトークンへの分割は、BE-0212 が BE-0128 の粗い `deviceControl` 一族に対して行いました。
- `permissions` の各エントリも、サービスごと（`deviceControl.permissions.<service>`）の門を通します。
  未対応のサービスは、フィールド全体としてではなく 1 つずつ名指しされます。
- すべての run は `query` と `elements` を必要とします。

`relaunch` は、この検査の対象に含みません。`relaunch` は `DeviceControl` ではなく、注入される relauncher で門を通すからです。

次の 2 つの能力は、意図的に門にしません。

- `conditionWait`。run ループはすべての待機を polling で実装するので、どのバックエンドもこのトークンを必要としません。
- `network`。XCUITest は `network` を公開しませんが、アプリ側の collector で通信を捕捉します。
  そのため、`request` / `event` / `requestSequence` / `responseSchema` アサーションや `until: { request }` 待機は、iOS でも動きます。

`gestures.py` の `_require_multi_touch` は、ジェスチャ実行時の多層防御の検査として残します。
デバイス制御ステップについても、同様に `_need_control` を残します。
その run で `DeviceControl` がまったく配線されていない場合（デバイスを固定しない並行 run など）を捕捉するためです。

トークンが操作ごとになったので、一族の一部だけを実現するバックエンドは、
公開した操作については preflight を通し、残りについては速く失敗します。
例は、`setLocation`、`clipboard`、`foreground` だけを実現する Android エミュレータです。
未対応のステップは 1 つずつ名指しされ、一族が全か無かで扱われることはありません。

### worker の能力検査（BE-0450）

前節のプリフライト能力検査は、actuator がシナリオのステップに対応しているかを問います。
もう 1 つの検査は、次の 2 点を問います
（[BE-0450](../../roadmaps/BE-0450-worker-capability/BE-0450-worker-capability-ja.md)）。

- このマシンでそもそも[ドライバ](glossary.md#driver-backend-actuator-platform)を動かせるか。
- 1 つのシナリオが同時にいくつの [target](glossary.md#target-app-device) を持てるか。

ここでいう **worker** は、シナリオを実行するマシンのことです。`bajutsu run` を実行する開発者のノート PC も、
サーバーから job をリースする `bajutsu worker` も worker にあたります。

**ホストの要件。** ドライバがどのホスト OS で動くかは、ドライバごとに決まった事実です。各ドライバクラスは
`CAPABILITIES` の隣にある `HOST_OS` 定数でこれを宣言し、worker は自分の OS をマシンから読み取ります。

| ドライバ | 動くホスト |
|---|---|
| `xcuitest` | macOS のみ |
| `adb` | どのホストでも |
| `playwright` | どのホストでも |
| `fake` | どのホストでも |

**worker 能力ファイル。** `worker.yaml` は 1 台の worker を記述します。
マシンで何を動かせるかを知っているのはアプリのチームではなく運用者なので、`bajutsu.config.yaml` とは別のファイルにしています。
ローダーはファイルをスキーマのバージョン 1 に照らして検証します。
未知のキー、未知のドライバ、未知の environment、正でない数値は拒否します。

| キー | 意味 |
|---|---|
| `version` | スキーマのバージョンです。`1` でなければなりません。 |
| `environment` | worker が job を実行する場所です。`local`（既定）、`leased`（このホストで、[lease broker](self-hosting.md#lease-broker-からのデバイスの借用be-0511) が貸すデバイスを使います）、`appium`（稼働中の Appium グリッド）、`devicefarm-host`（Device Farm のパッケージ内の実行で、Device Farm が起動してアプリを入れたデバイスを使います）、device cloud のプロバイダ種別のいずれかを書きます。現在わかっているプロバイダ種別は `devicefarm` だけです。 |
| `appium` | `environment: appium` のときに必須で、それ以外では拒否します。グリッドの `endpoint` の URL と、グリッドが受け持つ 1 つの `platform`（現在は `ios`）を書きます。 |
| `lease` | `environment: leased` で必須、ほかでは拒否します。lease の `command`、`acquireTimeout`、`releaseTimeout` を書きます（[BE-0511](../../roadmaps/BE-0511-worker-device-lease-broker/BE-0511-worker-device-lease-broker-ja.md)）。 |
| `platforms` | `environment: leased` で必須、ほかでは拒否します。broker が貸し出す platform を `ios` と `android` から書きます。 |
| `maxJobConcurrency` | worker が同時に実行できる job の数で、正の整数です。省くと 1 になります。`local` と `leased` の worker は 1 しか受け付けません。 |
| `maxTargetsPerJob` | 1 つのシナリオが宣言できる target の数で、正の整数です。すべてのドライバとデバイスグループをまたいで数えるので、Simulator の target とブラウザの target は合わせて 2 です。省くと上限なしになります。 |
| `drivers` | worker が提供するドライバを `xcuitest`、`adb`、`playwright`、`fake` から選んで並べます。リストにないドライバは使えません。 |
| `realDevices` | `xcuitest` を提供する `local` と `leased` の worker が、実機の iPhone も動かすかどうかです。Simulator だけを貸す broker では `false` にします。`true` なら、serve は実機のジョブもその worker に振り分けます。省くと `true` とみなします。そうした worker は、これまでも実機のジョブを受けていたからです。Simulator だけの Mac を実機のジョブから外すには `false` にします（[能力に基づく振り分け](self-hosting.md#能力に基づくキューの振り分けbe-0166)、BE-0467）。 |
| `build` | target の `subject.build` を実行してアプリをビルドできるプラットフォームを、`ios` と `android` から選んで並べます。省くと両方とみなします。このキーができる前から、worker はどのアプリもビルドしていたからです。`[]` にすると何もビルドしません。run がビルドを必要とするとき（`subject.path` のアプリが存在しないとき、または `--rebuild` を指定したとき）にリストが target のプラットフォームを含まなければ、`run` はツールチェーンのないマシンでビルドを始めずに、プラットフォーム名を示して終了コード 2 で終わります。worker は、リストにあり自身が動かすプラットフォームごとに `build:<platform>` を広告し、serve は強制ビルドのジョブをその worker に振り分けます（[能力に基づく振り分け](self-hosting.md#能力に基づくキューの振り分けbe-0166)）。 |
| `commandExecution` | config が宣言したコマンドをこの worker で実行するかどうかを、config の出所（`uploaded`、`remote`、`operator`）ごとに1つのモードで決めます。モードは `allow`、`sandbox`、`named`、`deny` のどれかです。省いたキーは `uploaded: sandbox`、`remote: sandbox`、`operator: allow` になります（[BE-0492](../../roadmaps/BE-0492-worker-command-execution-policy/BE-0492-worker-command-execution-policy-ja.md)）。 |
| `namedCommands` | worker の運用者が責任を持つスクリプトを、`[A-Za-z][A-Za-z0-9_-]*` に合う名前で並べます。各エントリは、絶対パスの `path` と、config が設定してよい変数を並べた `env` を持ちます。`env` には、`PATH` や `LD_PRELOAD` のような、プロセスがコードを読み込む方法を変える変数を含められません。 |

パッケージは既定のファイルを `bajutsu/common/capability/worker.yaml` に同梱しています。
既定は、すべてのドライバを提供し、iOS と Android のどちらのアプリもビルドし、target の数に上限を設けないローカルの worker を記述します。

```yaml
version: 1
environment: local
drivers: [xcuitest, adb, playwright, fake]
build: [ios, android]
```

`appium` の environment は、[BE-0452](../../roadmaps/BE-0452-target-config-restructure/BE-0452-target-config-restructure-ja.md)
が target から取り除いた `deviceProvider` に代わるものです。ファイルにはグリッドと、グリッドが受け持つ
1 つのプラットフォームを書きます。

```yaml
version: 1
environment: appium
appium:
  endpoint: https://grid.example.com/wd/hub
  platform: ios          # 現在の値はこれだけです
drivers: [xcuitest, adb, playwright, fake]
```

グリッドのプラットフォームに属する target はエンドポイントをデバイスとして使い、シナリオのほかの target は
このホストにとどまります。グリッドの target を 2 つ持つシナリオは拒否します。

信頼できない config を実行し、秘密情報も持つ worker では、そうした config のサーバーコマンドを拒否できます。

```yaml
version: 1
environment: local
drivers: [playwright]
commandExecution:
  uploaded: named
  remote: named
  operator: allow
namedCommands:
  seed-users:
    path: /opt/bajutsu/hooks/seed-users.sh
    env: [SEED_COUNT]
```

`named` では、アップロードされたバンドルと Web UI から bind した Git の config のサーバーコマンドを実行しません。
運用者自身の config は、引き続きホスト上でコマンドを実行します。
各モード、このブロックが加えるルーティングトークン、各 run が残す記録は
[セルフホスティング](self-hosting.md#worker-が実行する-config-のコマンドbe-0492)で説明しています。

`bajutsu worker`、`run`、`record`、`crawl`、`repl`、`audit`、`doctor`、`bajutsu mcp` は
`--worker-config <path>` を受け付けます。
指定したファイルは既定のファイルを丸ごと置き換え、2 つのファイルをマージすることはありません。
デバイスを駆動するコマンドは、device cloud のプロバイダを書いたファイルを拒否します。
`--udid` はもう URL を受け付けません。グリッドは `appium` の environment で指定します。

環境変数や作業ディレクトリの探索でファイルを選ぶ仕組みはありません。効力を持つファイルは常にコマンドラインで指定したファイルです。
ホストの要件は `local` の worker にだけ適用します。device cloud の worker では、ドライバはプロバイダ側のホストで動くからです。

**検査。** `bajutsu/common/capability/worker_capability.py` がファイルを読み込んで検証します。
そのうえで `capability_preflight.worker_capability_unsupported()` がシナリオを判定します。
検査の結果は、シナリオ、target の設定、worker 能力ファイル、ホストだけで決まります。
検査はデバイスと時計を使わないので、決定的な経路にとどまります。検査は次の 2 か所で働きます。

- **actuator の選択。** `run`、`record`、`crawl`、`audit`、`repl` は 1 つの選択処理を共有しています。
  target の `platform` が 1 つの actuator を決めます。
  ホストで動かせないドライバや worker 能力ファイルにないドライバであれば、この処理はその actuator を拒否します。
  コマンドは理由を示して終了コード 2 で終了します。
  理由の例は `worker-capability-unsupported: xcuitest runs only on macOS; this worker runs on linux` です。
  以前は汎用の `no available actuator` で終了していました。
  `--worker-config` を付けずに起動したコマンドは、既定のファイルを使います。
- **シナリオごと。** `run` は target を解決する前に、各シナリオが自分で宣言した target を検査します。
  `maxTargetsPerJob` を超えるシナリオや、worker で動かせないドライバを必要とするシナリオは、
  `worker-capability-unsupported:` で始まる理由で失敗します。
  そのシナリオのためにデバイスは確保せず、残りのシナリオは実行します。
  最初のデバイスを確保する前に、すべての target の actuator を選んで検査します。
  そのため、worker で動かせない target があっても、何も確保しないまま終わります。

**広告とルーティング。** サーバの worker は、同じ事実をルーティング用のトークンに変えます
（[self-hosting](self-hosting.md#能力に基づくキューの振り分けbe-0166)）。
worker は、自分が動く OS を表す `host:<os>` を広告します。
target のドライバがすべて 1 つの OS でしか動かない job は、そのホストを必要とします。
そのため、`xcuitest` の job は `host:darwin` を必要とし、Mac の worker にだけ届きます。

`local` の worker は起動時に、各 `--platform` を worker 能力ファイルとホストに照らして検査します。
どちらかがそのプラットフォームを除外する場合は、ドライバの理由を示して終了します。
たとえば `--platform ios` で起動した Linux の worker は止まります。
理由は `xcuitest runs only on macOS; this worker runs on linux` です。
この検査は、リクエストの `backend` ではなくプラットフォームのドライバを判定します。
macOS 以外の worker は `platform:ios` を広告しません。
そのため、`fake` の backend で動く iOS の target も Mac の worker を必要とします。

Device Farm の worker は、`environment:devicefarm` と `kind:device` を広告します。
provider のプラットフォームを表す `platform:android` と `platform:ios` も広告します。
`appium` の worker は `environment:appium` を広告します。
サーバの run リクエストは、`environment: appium` でこの worker に届きます。

どの worker も、`run-set` のジョブを実行できることを示す `job:run-intent` を広告します（BE-0484）。
`appium` の worker もこのトークンを広告します。
ただし `run-set` のジョブは `platform:*` のトークンを必要とし、この worker はそれを広告しません。
grid の worker だけの構成では、シナリオを通常の run リクエストで実行します。

worker 能力ファイル自体は、ルーティング用のトークンを宣言しません。
ランタイムやデバイス種別のトークン（`ios18`、`ipad`）は、Simulator の在庫から得ます。
実機のトークン（`device:ipad`）は `devicectl` から得ます
（[BE-0468](../../roadmaps/BE-0468-runson-family-and-any-of/BE-0468-runson-family-and-any-of-ja.md)）。
宣言では、マシンにないランタイムや実機まで約束できてしまうからです。
種別のトークンも、同じ 2 つの読み取りから得ます（BE-0484）。
Simulator の在庫に iPhone か iPad があれば `kind:simulator` を広告します。
iPhone か iPad が接続されている間は `kind:device` を広告します。
`realDevices: false` を設定すると、`kind:device` を広告しません。

worker の `--capabilities` フラグと `$BAJUTSU_WORKER_CAPABILITIES` は非推奨です。
どちらも今回のリリースでは、1 回だけの通知とともに引き続き効きます。
target の `requires` リストは BE-0452 で取り除きました。
ホストで実行する run の job が必要とするのは、そのプラットフォームとドライバのホストだけです。
`run-set` の job はホストを必要としません。どのホストの worker でも受け取れるからです
（[セルフホスト](self-hosting.md#能力に基づくキューの振り分けbe-0166)）。
2 つの入力は、どちらも `environment:`、`host:`、`platform:`、`kind:` などの予約済みの接頭辞を含められません。
worker がこれらのトークンを自分で埋めるからです。

## XCUITest（iOS）

[BE-0290](../../roadmaps/BE-0290-xcuitest-default-ios-backend/BE-0290-xcuitest-default-ios-backend-ja.md) で idb を撤去して以来、
XCUITest は **iOS の唯一の backend** です。
**XCTest のオートメーションスナップショット**を、**実機上に常駐する runner**（`BajutsuKit`）から読み取ります。
runner は loopback HTTP で駆動します。アプリ側の統合なしに、任意のアプリを bundle id で駆動します。
実装: `common/drivers/xcuitest.py`。Xcode の `xcodebuild` が必要です。

能力モデルの豊かな端に位置し、semantic tap、ネイティブ条件待機、multi-touch、テキスト選択を備えます。
frame 中心の座標に解決することはありません。

- `query()`: XCTest のオートメーションスナップショットを読み取り、各要素を `Element` に写します。
  このスナップショットは**グループコンテナの内側まで降りる**ので、座標系 backend のフラットな frame ダンプと違い、
  **完全に展開された要素ツリー**を描き出します（`AXLabel`/`AXValue`/アクセシビリティ識別子を `label`/`value`/`id` に写します）。
- `query()` は、提示された **`SFSafariViewController`** も読み取ります。サインインページや利用規約のためにアプリが開く、アプリ内ブラウザです。
  読み取り元は、それを描いているプロセス `com.apple.SafariViewService` です。
  BE-0316 が SpringBoard のプロンプトを読むのと同じやり方です
  （[BE-0396](../../roadmaps/BE-0396-ios-sfsafariviewcontroller-tree/BE-0396-ios-sfsafariviewcontroller-tree-ja.md)）。
  - アプリ自身のスナップショットは、このブラウザを iOS のバージョンによって違う形で報告します。
    iOS 18 までは部分木全体を写して返します。iOS 26 からはプロセス境界で止まり、その下を何も返しません。
    そこで写しの側を**刈り取り**、サービス自身のツリーを代わりに合流させます。
    こうして、どちらのバージョンでも欠けがなく、二重にも報告しない 1 つのツリーになります。
  - **閉じるコントロール**は、バージョン間で識別子が食い違う唯一の chrome です。
    iOS 26 は `Close` を付け、iOS 18 は識別子を持たずラベル `Done` だけです。
    runner はどちらでも iOS 26 の `Close` を**識別子として**報告するので、シナリオは `id: Close` という 1 つのセレクタで指せます。
    正規化するのは識別子だけです。ラベルはプラットフォームが読み上げるまま（iOS 18 では `Done`）なので、
    `label` を使ったセレクタは両バージョンをまたげません。
  - ブラウザの要素は、**frame の中心を座標でタップ**して操作します。
    `XCUIElement.tap()` はプロセス境界を越えてページ本体には届きますが、ブラウザ自身の chrome では黙って落とされるためです。
  - iOS 18 にある無効状態の `ForwardButton` は、iOS 26 に対応するコントロールがありません。シナリオはこれに依存できません。
- `tap(sel)`: `_resolve` で一意確定します（**not-found はリトライ、ambiguity は即失敗**。実機ツリーは遷移中に一時的に空になり得るためです）。
  確定後、要素を**アクセシビリティ識別子で直接** tap します。座標を経由しない semantic tap です。
  BE-0289 は、スタックしたスナップショットハンドルを再解決し、依然として一意に一致するときだけ再操作します。
  - XCTest が*拒んだ* tap は、失敗する前にもう 1 段進みます。
    iOS は、包んでいるコントロールより膨らんだ container を報告することがあります。
    そのためドライバは対象の名前付きの子孫を調べます。到達できるものが**ちょうど 1 つ**なら、そこへタップして `substitution: soleHittableDescendant` を記録します。
    0 個または複数なら、どれかを選ばずに失敗し、候補を名指します
    （[selectors](selectors.md#elementnottappable-解決はしたが到達できない対象)）。
- `wait_for`: runner のネイティブな条件待機を使います。
- `pinch` / `rotate`: runner がネイティブに実行する 2 本指の multi-touch ジェスチャです。
- `select` / `copy` / `paste`: ステップが指すフィールドで編集メニューを出し、その「Select All」「Copy」「Paste」をドライバがタップします（[BE-0493](../../roadmaps/BE-0493-ios-edit-menu-text-selection/BE-0493-ios-edit-menu-text-selection-ja.md)）。
- `screenshot`: `simctl io screenshot`。
- `enter_app` / `leave_app`: `app:` ステップです。上の `SFSafariViewController` のマージとは違い、2 つのツリーをマージすることはありません。
  `enter_app` は、新しい `XCUIApplication(bundleIdentifier:)` を runner 自身の app スタックへ push して `.activate()` します。
  上のすべてのルート（`query()`、`tap`、…）は、対応する `leave_app` が 1 つ下の app へ pop するまで、その app だけを対象にします。
  このステップは `APP_CONTEXT` capability でゲートします。この capability は XCUITest と adb が宣言します（adb での仕組みは adb の節で説明します）。
  XCUITest については、実現可能性のスパイクにより、`activate()` はテスト対象アプリが一度も起動していないアプリを、
  アプリ単位の config やアプリ側の協力なしに確実に前面化することを確かめました
  （[`docs/specs/ios-cross-app-ui-control-feasibility.md`](../specs/ios-cross-app-ui-control-feasibility.md)）。

> 汎用の runner は `XCUIApplication(bundleIdentifier:)` を使うので、アプリ側の協力なしにインストール済みの任意のアプリを駆動します。
> Simulator の実行は、runner の config を一切必要としません。
> target が `driver.runner.testRunner` も `driver.runner.build` も指定しないときは、
> wheel にパッケージデータとして同梱された Simulator 用 runner に解決します（BE-0292）。
> 明示的な `testRunner` や `build` は、依然としてこの既定より優先します。
> `runsOn.ios.kind: device` は、ユーザーが `bajutsu runner build --device` でビルドして署名した runner に解決します（BE-0456）。
> オペレーターのチーム向けに署名した runner を、Bajutsu は同梱できないためです。
>
> この backend は、`make -C demos/showcase run-swiftui` と `ios-e2e.yml` CI ワークフローで**実機検証済みです**（iPhone 17 Pro、最近の iOS）。
> XCUITest backend は pip extra を必要としません。`xcodebuild` は Xcode が供給します。

## adb（Android）

adb backend は、ヘッドレスで座標ベースのバックエンドです。
semantic tap を持たないため、抽象側で **id → frame 中心 → 座標 tap** に解決します。
実装: `common/drivers/adb.py` ＋ `bajutsu/common/backend_cli/adb.py`（ロードマップ [BE-0007](../../roadmaps/BE-0007-android-backend/BE-0007-android-backend-ja.md)）。

- `query()`: ウィンドウの UI Automator XML を読み取り、純粋なパーサ（`parse_hierarchy`）が各 `<node>` を `Element` に写します。
  - **常駐経路。** **常駐 UI Automator サーバ**がビルド済み（`make -C BajutsuAndroidUIAutomatorServer build`）のときは、そのサーバ経由で読み取ります。
    温めた 1 つの `UiAutomation` セッションが、`adb forward` 越しに `GET /source` へ答えます。
    1 回の読み取りは約 0.1〜0.3 秒で済み、呼び出しのたびに約 2.4 秒かかる `adb -s <serial> exec-out uiautomator dump /dev/tty` を都度起動せずに済みます
    （ロードマップ [BE-0245](../../roadmaps/BE-0245-adb-resident-uiautomator-server/BE-0245-adb-resident-uiautomator-server-ja.md)）。
    常駐サーバの全画面ダンプはアクティブウィンドウへ絞り込むので、ダンプ経路と同じ `Element` を返します。
  - **フォールバック。** サーバが未ビルドのとき、またはリースが回復できないチャネルの障害が起きたときは、`uiautomator dump` にフォールバックします。
    `BAJUTSU_ADB_RESIDENT`（`0`／`1`）でどちらの経路にも固定できます。
  - **直接のツリー読み取り（任意）。** `BAJUTSU_ADB_TREE_READ=traverse` を設定します。
    すると常駐サーバーは、アクセシビリティノードを自分でたどって同じ XML を書きます。
    `UiDevice.dumpWindowHierarchy` は呼びません。
    デフォルトの経路は、この呼び出しを残します。
    切り替えは `GET /source` と、`POST /act` の bounds の読み取りおよび返すツリーに効きます
    （ロードマップ [BE-0537](../../roadmaps/BE-0537-android-direct-tree-read/BE-0537-android-direct-tree-read-ja.md)）。
  - **待ちの上限。** 端末側のすべての待ちには、ホストの読み取りの待ち時間 5 秒に収まる上限があります。
    そのため、idle にならない画面でも、読み取りに約 3.6 秒かかるだけでチャネルは失いません。
  - **回復の順序。** 時間切れはサーバーの消失を示しません。
    そこでリースは、新しい接続で読み直し、次にサーバーを再起動してからフォールバックします。
    接続の拒否や切断では、すぐにフォールバックします。
  - **そのあとの非 ASCII の `type` ステップ。** ダンプの経路では非 ASCII の文字列を入力できません。そのため、このステップは失ったサーバーを立ち上げ直します。
  - **設定と記録。** 再試行の回数と再起動の可否は、ターゲットの `driver.residentRecovery` で設定します。
    フォールバックは、実行の `manifest.json` に記録します。
- **セレクタの写像**:
  - `resource-id` → `identifier`。`<package>:id/` 接頭辞を剥がしてローカル名にします。
    そのため、`testTagsAsResourceId` で表出した Compose の `testTag` はそのまま写り、ネイティブの `android:id` は接頭辞が落ちます。
  - `text` → `label`（`content-desc` へフォールバック）。
  - `content-desc` → `value`（アプリは状態値をここにミラーします。SPEC §2.1）。
  - ウィジェットの `class`（と enabled / selected / checked の状態）→ `traits`。
  - 編集可能な入力欄だけは、iOS と同じ向きに写像します。
    編集可能な入力欄とは、class が `android.widget.EditText` のノードです。
    `android.widget.AutoCompleteTextView` と `android.widget.MultiAutoCompleteTextView` も同じように扱います。
    Views の `EditText` とその AppCompat や Material のサブクラス、Compose のテキストフィールドは、`android.widget.EditText` を報告します。
  - 入力欄の `text` は `value` に入るので、`value` アサーションと `clear` ステップは入力済みの文字を読めます。
    `label` には `content-desc`（無ければ `hint`）が入るので、文字が変わってもラベルのセレクタの意味は変わりません。
  - 空の入力欄は `text` にヒントを報告します。
    ダンプに `hint` 属性があれば（常駐サーバーのダンプにはあります）、ドライバはヒントの表示を見分けて `value` を空にします。
  - `uiautomator dump` によるフォールバックのダンプは `hint` 属性を欠くことがあります。
    その場合は空の入力欄のヒントを `value` として読みます。この経路では入力欄を指す名前が `text` しかないので、`label` にも `text` を入れます。
    また、ダンプには `isShowingHintText` がないので、ヒントと同じ文字を入力した入力欄も `value` を空として読みます。
  - マスクされた入力欄（`password="true"`）の文字は、`value` と `label` のどちらにも出しません。
- **id 照合ポリシー**: ローカル名は**厳密一致**で照合します。ドライバは `.`↔`_` の書き換えをしません。
  書き換えは別々の id を取り違え、決定性を損なうためです。
  プラットフォーム本来の id 構文が SPEC の id をそのまま再現できない場合があります。
  Android Views の `android:id` は `.` も `-` も許さず、`stable.refresh` は `stable_refresh` として現れます。
  その場合、シナリオは 1 つのセレクタに id を**両方の形**で持ち（`id: [stable.refresh, stable_refresh]`）、候補の OR として照合します（BE-0221）。
  [scenarios](scenarios.md#セレクタ要素の指定) を参照してください。
  - この両方の形を支えるアプリ側の仕込みは、独立したライブラリ [`IdentifierTool`](../../IdentifierTool/README.ja.md)（BE-0405）として出荷しています。
    モーダルウィンドウの内側でも `testTagsAsResourceId` を設定することと、Views の解決に使う `android:id` を引くことを担います。
    showcase 自身がこのライブラリを使っています。IdentifierTool 自体は `BajutsuAndroid` への依存を持ちません。
    `android:id` そのものの宣言は、引き続き消費側のアプリの仕事です。
- `tap(sel)`: `_resolve` で一意性を確定します（**not-found はリトライ、ambiguity は即失敗**）。
  遷移中のダンプは一時的な null-root としてリトライし、2 件以上の一致は即座に失敗させます。
  - **デバイス側のアクチュエーション。** 確定後、`tap`・`long_press`・`double_tap` は、解決した要素の identity を resident server の `POST /act` へ送ります
    （ロードマップ [BE-0339](../../roadmaps/BE-0339-adb-device-side-actuation/BE-0339-adb-device-side-actuation-ja.md)）。
    identity は、生のアクセシビリティ属性値と ordinal の組み合わせで、host 側で計算した座標ではありません。
    server は自身が保持する live なツリーに対してその identity を再解決し、同じ warm session から inject します。
    そのためジェスチャは、inject する瞬間にデバイスが持つ bounds へ着地します。1 回前の round trip で host が計算した座標へは着地しません。
  - **`stale` 応答。** `stale` 応答は、host が数えた時点から identity の一致件数が変わったことを表します。ドライバは有界にリトライします。
  - **座標へのフォールバック。** 次の 3 つの場合は、host 側で計算した座標へフォールバックします。
    リトライを使い切ったとき、channel に `/act` エンドポイントがない（古い server の）とき、channel 自体が fault したときです。
    `tap` は frame 中心への `adb shell input tap` を使い、`long_press` は duration だけ保持する同一点の swipe を使います。
  - **応答が届かないとき。** server が inject したにもかかわらず、その応答が host へ届かなかったときは、ドライバはそのジェスチャを完了扱いにします。
    2 回目の touch が 1 回目に重なって着地する危険を避けるためです。
  - **`double_tap`。** デバイス側経路は、server 側の 1 回の呼び出しから両方の `MotionEvent` を生成します。
    round trip のたまたまの timing に間隔を委ねる代わりに、固定した interval を宣言します。
    その座標フォールバックは、後述の**実機アクチュエーションの忠実度**を参照してください。
  - **`swipe`。** 実際のドラッグにするため、有限の duration を付けます。
  - **`type_text`。** ドライバは、文字列と常駐サーバーの状態から経路を選びます。
    7 ビットの範囲（以下 ASCII）は、どちらの経路でもキーイベントになります。
    そのため、パスワード欄やキーリスナーにも ASCII の文字列が届きます。
  - **サーバーがあるときの ASCII 文字列。** base64 の本文にして、サーバーの `POST /keys` に送ります
    （[BE-0548](../../roadmaps/BE-0548-android-on-device-key-text-entry/BE-0548-android-on-device-key-text-entry-ja.md)）。
    サーバーは `input text` と同じく、仮想キーボードの文字マップからイベントを組み立てます。
    その後 idle を待ち、入力欄のテキスト変更イベントを報告します。
    報告があれば、次の読み取りは追いつきを待ちません。
    報告がなければ、ドライバは入力より新しいツリーを待ちます。
    入力フォーカスがない場合、キーのない文字がある場合、キーイベントが拒否された場合は、step が失敗します。
    一部のキーが入力済みの可能性があるため、ドライバは打ち直しません。
  - **サーバーがないときの ASCII 文字列。** `input text` を実行します（空白はその `%s` エスケープで送ります）。
    `input text` には自身のエスケープを回避する手段がありません。
    そのため、文字どおりの `%s` は 2 文字の間で分割して別々に呼び出します。
    この経路を使うのは、再起動を 1 回試してもサーバーがないリースです。
    `/keys` を持たない古いサーバーも、この経路を使います。
    テストを実行するコンピューターから送り出せなかったリクエストも同様です。
    独自のキーパッドのように、フォーカス中のノードが編集可能でない場合も、この経路で入力します。
  - **非 ASCII の文字列。** 仮想キーボードに対応するキーがありません。
    そのため、base64 の本文にして常駐サーバーの `POST /type` に送ります。
    サーバーはフォーカス中の入力欄の文字列と選択範囲から、新しい値を組み立てます。
    組み立てた値は `ACTION_SET_TEXT` で設定します。
    この経路は入力メソッドエディター（IME）を通りません。
    この経路では、次の 4 つの場合に理由を示して step が失敗します。
    パスワード欄、`ACTION_SET_TEXT` を提供しない欄、フォーカス中の欄がない場合、常駐サーバーがない場合です。

### ツリーが pan に追いつくまでの待機

**座標の解決は、pan にツリーが追いつくまで待ちます。**
Android はまず内容を動かし、新しい frame を伝えるアクセシビリティ更新をその後に publish します。
その 2 つの時点のあいだに当たった読み取りは、スクロール前の画面を返します。
しかも読み取りを繰り返しても、すでに誤っている frame について互いに一致します。
ツリーは揺れて見えるのではなく、誤ったまま自己整合しているのです。
そのため、連続 2 回の読み取りの一致を settle と見なす判定だけでは、遅れを検出できません。

ドライバは、次のアクチュエーションの直後に、ジェスチャ前の画面が持っていた frame の射影を記録します。

- frame をまとめて動かすジェスチャ（`swipe`、`scroll`、`pinch`、`rotate`）。
- **デバイス側か座標かを問わず、あらゆる `tap` / `long_press` / `double_tap`**（BE-0332）。

次に座標を解決するときは、射影が記録から動き、さらに短時間そのまま保たれるまで読み直します。
待ちの上限は、実時間の予算と、完了した読み取り 4 回という下限の 2 つで決まり、遅いほうで打ち切ります。
そのため、遅いホストは実時間を多く使うだけで、ツリーを観測する機会は減りません
（[BE-0505](../../roadmaps/BE-0505-adb-read-lag-attempt-bound/BE-0505-adb-read-lag-attempt-bound-ja.md)）。
両方を使い切ったときは、その旨を警告として残します。

タップもレイアウトを動かしえます（メニューを開く、行を展開する、ステッパーを進める）。
そのため、タップの次に続くアクチュエータは、タップより**後**にデバイスが公開したツリーに対して解決しなければなりません。
タップ前のツリーではいけません。
`tap_point`（生の座標）と `back`（解決する対象を持たない）は、後追いすべきレイアウト由来の対象がないので、この待ちを張りません。

**デバイスがジェスチャを確認する場合。** 前述の `POST /act` 経路は、バリアが立てている問いに、その発生源で答えます。
そのため、デバイスが確認したジェスチャにはバリアを張りません（BE-0339）。

- resident server は inject したあと、warm session がすでに観測しているアクセシビリティイベントの流れを短時間だけ待ちます。
  そして、inject より後に届いた最初のイベントのデバイス時刻を host へ返します。
- こうして確認が取れたジェスチャは、着地したと host が知らされる時点で、すでにツリーへ届いています。
  それは、バリアが待つはずだったものそのものです。
- その待ち時間のうちに確認が取れなかったジェスチャは、座標での inject とまったく同じようにバリアを張ります。
  ここには由来の異なる 3 つの場合が一緒に落ちてきます。
  frame を動かさなかったジェスチャ、待ち時間より遅い publish、待つ機能自体を持たない古い server です。
- 確認はデバイスが与えるものであって、ドライバが仮定してよいものではありません。
  同一性で指すフォロワーと違い、座標で解決するフォロワー（`pinch`、`rotate`、方向付き `swipe`/`drag` のアンカー）には、
  自己修復のための `stale` 再解決がないからです。
- 確認が取れたジェスチャは、publish が届いた時点でデバイスが取ったツリーも併せて返します。
  次の settle が冒頭で行うはずだった読み取りは、これで済んでいることになります。
  ドライバがそのツリーを採用するのは、ツリー自身のマークがジェスチャを後追いしていることを確かめたあとです（BE-0407 の作業単位 19）。

**予算は 1 つです。** バリアの待ち時間の上限は、`scroll` のループが内容の末尾を確認してから失敗するために使う値と同一です。
上限は、デバイスの publish 待ち時間とは別のものです（`ReadLagProvider`、BE-0326 / BE-0332。[architecture](architecture.md) を参照）。
publish の遅れは 1 つなので、予算も 1 つにして複数の経路で使います。

**方向付きの `swipe` と `drag`。** この 2 つだけは、解決の**場所**が異なります。
端点は、ステップが指定するアンカー要素から、ドライバの外側で計算します。
そのためドライバはセレクタではなく 2 つの座標を受け取り、自分でツリーを settle できません。
settle を必要とするバックエンドはそれを公開し（`SettledReadProvider`）、ハンドラは素の読み取りに代えてその読み取りを使います。
このプロトコルを実装しないバックエンドは、1 回の読み取りのままです。
この継ぎ目がないと、方向付き swipe を 2 回続けたとき、2 回目は 1 回目の pan 前の frame を基準にしてしまいます。

**この判定が「追いついた」を意味するための 3 つの条件。** 判定は、単に「違う」ではなく「追いついた」を意味しなければなりません。

- **短時間保たれること。** 追いつきは一括では起きません。
  Android は node の bounds を 1 つずつ publish し直すため、追いつきの途中に当たった読み取りは新しい frame と古い frame を混在させます。
  速い読み取りが 2 回とも同じ途中状態に当たって、互いに一致することがあります。
- **退化した読み取りを数えないこと。** 空の射影はどの実在の射影とも違います。
  数えると、読み取り経路自身がまだリトライしているツリーに予算を使ってしまいます。
- **記録を読み直すこと。** 記録する射影は、前回の読み取り以降に何かが actuate していれば読み直します。
  その actuation より前の baseline は、無いよりも悪いからです。
  ジェスチャ後の最初の読み取りがその baseline から動いてしまい、ジェスチャが publish されたと数えられてしまいます。

まだ publish を待っているジェスチャがあれば、次のジェスチャの baseline を取る前にそれを待ち切ります。
この場合は読み直しでは救えません。読み取り自体がジェスチャ前の画面を返すので、先のジェスチャの publish を後から新しいジェスチャのものと取り違えてしまいます。

判定にはすべての読み取りが寄与します。待ちが自分で発行した読み取りだけではありません。
ジェスチャと次の actuator のあいだにランナーがすでに取る読み取り（`wait`、`assert`、ステップ後のキャプチャ）が、通常はこの判定を満たします。
そのため、ツリーが追いついている実行は何も待ちません。

**この待ちが解消した問題。** この待ちによって、継続的インテグレーションのエミュレータで `gestures` が間欠的に落ちる問題が解消します。
その実行では、ツリーが 73px のスクロールを 1 秒以上伏せました。
`long_press` は対象の下端より 10px 下を狙ってしまい、該当ステップのスクリーンショットが 1 ピクセルも違わないまま、mirror された値は `idle` に留まりました。

**シナリオ途中の `extract`。** 同じ publish の遅れは、シナリオ途中の `extract` にも及びます（BE-0332）。
アクションがツリーに mirror する値は、アクションが返った後に一拍遅れて届くことがあります。
アクション直後の最初の読み取りどうしは、アクション前の値で互いに一致してしまいます。
`extract.yaml` はカウンタの一つ前の値を束縛し、後続の `assert` が現在値と比べて正しい実行を落としました。
この経路では、settle のポーリングは pan の「ステップ前の読み取りと違うか」という判定を使えません。
`extract` の基準となる読み取りは、アクション直後の 1 回の読み取りにすぎず、それ自体が古くなりうるからです。
そこで代わりに、一致した読み取りが予算のぶんだけアクションより後であることを要求します。

**したがって、読み取り遅延の申告は 1 つの契約です。**
非ゼロの `read_lag()` を返すバックエンドは、次の 2 つを引き受けます。

- 内容を動かすアクチュエーション後のあらゆる座標解決が、ツリーの追いつきを待って予算のぶんだけ費やしうること。
- シナリオ途中のあらゆる `extract` が、同じように予算のぶんだけ費やしうること。

この費用は、アクション前の画面にまだ一致している読み取りにのみ払われ、すでに反映済みの読み取りには払われません。
遅延を申告しないバックエンドは、1 回読み取りで速く失敗する従来の挙動を保ちます。

**読み取りマーク。** 常駐リーダーは、ホストが比較できる読み取りマークを発行します（BE-0332 作業単位 3〜4）。
このマークが、上限を早期に解放される待ちへ変えます。

- リーダーはアクセシビリティイベントの流れを観測します。
  `GET /source` のたびに、そのダンプ時点で最新のイベントのデバイス時刻を `X-Bajutsu-Read-Mark` ヘッダとして刻印します。
  さらに `GET /clock` エンドポイントを備えます。
- ドライバは、待ちを張るアクチュエーションのたびにデバイス時刻のマークを取り、そのマークより後の読み取りを要求します
  （`read_postdates_actuation()`、`ReadOrderProvider` の継ぎ目）。
- こうして座標解決の追いつきは、予算いっぱいまで待つ代わりに、デバイスがアクションの更新を公開した瞬間に解放されます。滞留はありません。
- 2 つのマークはどちらもデバイス自身の時計から取るので、ホストとデバイスのあいだの時計のずれは入りません。

**マークが解放するのは座標のバリアだけです。** シナリオ途中の `extract` は、実時間の予算を保ちます。
マークが答えるのは「アクセシビリティイベントがジェスチャより後である」ことです。
`extract` が必要とするのは「写し取る対象のプロパティが再公開済みである」ことです。
1 回のジェスチャは複数のイベントを生みます。
Compose は、新しいカウントを映す `Text` が再コンポーズされるより先に、タップされたボタン自身のイベントを publish します。
そのため、読み取りがタップより後でありながら以前の値を持ったままになり、次の読み取りとも一致してしまいます。
順序は、座標解決が待つ frame に対しては正しい問いですが、値に対しては誤った問いです。

**`GET /source?since=<mark>`。** このリクエストは、同じ順序づけをリーダー自身へ持ち込みます。
要求したマークより後のアクセシビリティイベントが届くまでブロックします。
続いて有界な settle が tearing を閉じてから応答します。
そのため、追いつきのバリア自身の滞留である 2 回同一ダンプによる鮮度の判定は、その源で退きます。
このバリアを閉じるために、2 回目のダンプを払うことはありません。
予算が残るのは、マークを持たない一発の `uiautomator dump` のフォールバックだけです。
この読み取りマークの契約（読み取り順序を持つバックエンドでは、読み取りが内容を動かすジェスチャより後になること）を、
ドライバ適合性スイート（BE-0114）が実バックエンドに対して検証します。

**マークの後続は静止の証明ではありません。** マークが証明するのは、読み取りがジェスチャより後に並ぶことです。
その後で画面が動きを止めたことまでは証明しません（fling は、それより長く publish し続けることがあります）。
そのため、上に重ねた settle のポーリング（`_settle()`）は、マークで閉じた追いつきだけを静止の証明とは見なしません
（ロードマップ [BE-XXXX](../../roadmaps/BE-XXXX-adb-settle-proven-key/BE-XXXX-adb-settle-proven-key-ja.md)）。
常駐チャネルでは、追いつきのバリア自身が無料で閉じたあとにも、座標解決は確認のための読み取りを 1 回（と短いポーリングの待ち）払います。
バリア自身のダンプは無料ですが、settle のポーリングのダンプは無料ではありません。

**デバイスが解決し直すジェスチャでは、settle を対象だけで終えられます**
（[BE-0550](../../roadmaps/BE-0550-adb-target-scoped-settle/BE-0550-adb-target-scoped-settle-ja.md)）。
画面全体の比較では、ほかの場所で動き続けるノードが 1 つあるだけで、すべてのジェスチャが settle の予算を使い切ります。
常駐サーバーの `POST /act` が担う `tap`、`doubleTap`、`longPress` には、そこで 2 つ目の終了条件があります。

- 連続する 2 回の読み取りが次の 3 点で一致すると、待ちを終えます。
  - セレクタが、両方の読み取りで同じ frame の 1 要素に解決されること
  - ノードの identifier の文書順が変わらないこと
  - 対象と frame が重なるノード（祖先を含みます）が、すべて frame を保つこと
- 前提として、デバイスが 2 回とも settled と報告し、時計の問い合わせにも答えている必要があります。
  デバイスのマークがないと、ジェスチャが張るバリアは、射影が変わってから保たれた時点で閉じます。
  アニメーション中の読み取りを基準にすると、バリアは早く閉じかねません。
  この終了のあとで時計が何も答えなかったときは、画面全体の settle をやり直してからジェスチャを送ります。以後のジェスチャは狭い終了条件を使いません。
- 狭い終了条件は画面全体の静止を証明しないので、証明済みのキーを消します。
- 曖昧なセレクタはこの終了条件を通らず、ジェスチャは従来どおり `AmbiguousSelector` で失敗します。
- `pinch`、`rotate`、座標へのフォールバックは画面全体の比較のままです。
  これらは Python 側の frame から触れる位置を決めるか、全ノードから画面の大きさを読みます。
- `settled_query()` と `is_tappable()` も画面全体の比較のままです。
  どちらも、デバイスが解決し直すジェスチャのための読み取りではありません。

**同じ settle は、プラットフォーム自身のノードキャッシュによる古い読み取りも防ぎます**
（[BE-0490](../../roadmaps/BE-0490-adb-accessibility-cache-drop/BE-0490-adb-accessibility-cache-drop-ja.md)）。

- Android は、アクセシビリティのノードを接続ごとにキャッシュします。
  キャッシュしたノードが追い出されるのは、アクセシビリティイベントが届いたときだけです。
- 多くのイベントは追い出すノードを指し、ウィンドウ単位の変化ではすべてのウィンドウのノードがまとめて消えます。
- イベントを伴わない変化では、2 回のダンプが変化前のツリーで一致してしまいます。
- そこで常駐サーバーは、Android 14 以降では settle のダンプのあいだで `UiAutomation.clearCache()` を呼びます。
  `GET /source` と `POST /act` はどちらもこの settle を通るので、一致した 2 回のダンプは取り直したツリーになります。
- Android 13 以前には、キャッシュを消す公式の呼び出しがありません。そのため従来の settle のままです。
  静止した対象は、今までどおり 2 回のダンプで settle します。

**デバイスは、settle が閉じたかどうかを伝えます**（[BE-0505](../../roadmaps/BE-0505-adb-read-lag-attempt-bound/BE-0505-adb-read-lag-attempt-bound-ja.md)）。
ダンプ回数の上限や待ち時間の予算を使い切ると、settle は閉じないまま終わることがあります。
閉じないと扱うのは、直近 2 回のダンプがノードの有無と位置でも一致しない場合です。
比べる 2 回目のダンプがない場合や、ダンプを解析できない場合も、閉じないと扱います。

常駐サーバーは、`X-Bajutsu-Settled` ヘッダを `true` か `false` で付けます。
対象は、`GET /source` と確認の取れた `POST /act` の応答です。
このヘッダの元になる settle は、SystemUI のウィンドウを比較しません。ヘッドアップ通知のバナーの位置は例外です。
そのため、ステータスバーの時計が原因で閉じられなくなることはありません。
本文には SystemUI のウィンドウも残ります。
settled とは、2 回のダンプでノードの有無と位置が一致することです。
動き続けるタイマーのように文字だけが変わり続けても、unsettled にはなりません。
ノードが動き続ける画面では、素の読み取り 1 回がサーバーへのリクエストを最大 4 回使います。

素の読み取り（`wait`、`assert`）は、settle できていないツリーを受け取ると最大 3 回読み直します。
それでも閉じなければ、警告を残して最新のツリーを使います。
settle のポーリングは、settle できていない読み取りを静止の証明にしません。
ポーリングは、8 秒の期限と 4 回の読み取りの遅いほうで終わります。
ドライバは、ジェスチャの応答に含まれるツリーが settle できていなければ採用しません。
ヘッダを送らないサーバーと `uiautomator dump` のフォールバックは、従来の挙動のままです。

遅いホストに対する保証が及ぶのは、4 回の読み取りまでにツリーが追いつく場合です。
速いホストは同じ 8 秒により多くの読み取りを収められるので、それより後の publish は速いホストだけに届くことがあります。
`scroll` のループと `extract` のポーリングは、今も `read_lag()` を秒数として扱います。

Android の障害注入レーンは、Android 14 のエミュレーターでこの 2 つの結果を確かめます。
レーンの fixture は、イベントを構造上出しません。1 つ目のビューをタップすると、2 つ目のビューの報告する値が変わります。
タップで届くイベントは `TYPE_VIEW_CLICKED` だけです。この種別に対してキャッシュは、タップしたビューのノードだけを取り直します。
2 つ目のビューの古いノードはキャッシュに残るので、settle 後の読み取りが新しい値を返すのはキャッシュを捨てたからです。
捨てなければ、読み取りは古い値を返します。
同じレーンで、fixture に Compose の要素をそのまま使えない理由も確かめました。
Compose の値は自身の変化に対して `TYPE_WINDOW_CONTENT_CHANGED` を出すので、キャッシュを捨てなくても変化したノードが追い出されます。

### 実機アクチュエーション

- **実機アクチュエーションの忠実度**（ロードマップ [BE-0210](../../roadmaps/BE-0210-android-actuation-fidelity/BE-0210-android-actuation-fidelity-ja.md)）:
  - `back` ステップは真のシステムバック（`input keyevent 4`、`KEYCODE_BACK`）です。
    Android にはタップできる画面上の戻る要素がなく、この点が iOS の OS 戻るボタンと異なります。
  - `double_tap` の主経路は resident server の `POST /act`（前述）です。
    server は両方の `MotionEvent` を自ら生成し、宣言した interval をその間に刻みます。
    round trip のたまたまの timing に、double-tap ウィンドウへの着地を委ねることはしません
    （ロードマップ [BE-0339](../../roadmaps/BE-0339-adb-device-side-actuation/BE-0339-adb-device-side-actuation-ja.md)）。
  - この channel がないときは、host 側の手順にフォールバックします。
    root 化されたデバイスでタッチスクリーンを検出できる場合は、生の 2 スロット `sendevent` シーケンス（BE-0208）が 2 回のタップの間隔をプロセス起動 5 回分まで狭めます。
    それ以外では、2 回のタップを**単一の `adb shell` 往復**（`input tap … ; input tap …`）で発行します。
    adb の転送往復自体が、間隔を double-tap ウィンドウの外へ広げることはありません。
  - タップの対象が**現在のビューポートにない**ときは、そちらへスクロール（既定は上方向のスワイプ）して再クエリし、回数で区切ります。
    固定 sleep ではなく条件待機なので、決して現れないセレクタはそれでも決定論的に失敗します。

  > [!NOTE]
  > この not-found 時のスクロール回復は adb 専用です。XCUITest／Playwright は、対象が初期ビューポートにないと `tap` を即座に失敗させます。
  > そのため、この回復に頼ると、同じシナリオでも fold より下の要素への `tap` が Android では通り、iOS／web では失敗する非対称が生じます。
  >
  > 画面外の要素へ届く移植可能な方法は、明示的な **[`scroll` アクション](scenarios.md#scroll)**（BE-0326）です。
  > iOS、Android、web で同じように対象を現す、決定論的で慣性のない 1 つの構文です。
  > `scroll: { to: <selector> }` としてから、対象を操作します。
  > showcase フィクスチャがかつて使っていた、手作業調整の `swipe` 連鎖を置き換えます。
  > adb の自動スクロールは、not-found のケースに限った `tap` の下の安全網として残ります。移植可能な書き方そのものではありません。
  >
  > これとは**別の、より狭い**安全網が、いまでは点のヒットテストができる全バックエンドを覆っています。
  > 例外は、アプリ組み込みの WebView ブリッジ `WebContextDriver` だけです。そのプロトコルは点のヒットテストを一切公開していません。
  > `tap` / `double_tap` / `long_press` は、操作の前に、解決済みの対象が実際にその点で到達可能か（他の画面上の要素に覆われていないか）を確認します。
  > 確認には、各プラットフォームがもっとも自然に提供する手段を使います。
  >
  > - iOS: ネイティブの `isHittable`。
  > - web: `document.elementFromPoint` によるヒットテスト。
  > - adb: ドキュメント順による幾何学的な近似、`Driver.is_tappable` / [`topmost_at_point`](../../bajutsu/common/drivers/base.py)。
  >
  > この確認に失敗すると、オーケストレータが小さく回数を区切ったスクロールを試し、操作をもう一度だけ再試行します。即座に失敗するわけではありません。
  > スクロールは、まず `down` 方向へ最大 3 回です。それでも対象に到達できなければ、`up` 方向へ最大 6 回まで試します。
  > `up` は `down` が残した分をまず巻き戻してからでないと自分の分の前進ができないため、上限を広げています。
  > 詳細は [`selectors.md`](selectors.md#elementnottappable-解決はしたが到達できない対象)を参照してください。
  >
  > この安全網は、上記の明示的な `scroll` アクションの代替ではありません。
  > 対象が最初から画面外にあるとすでに知っている作者は、それでも自分で `scroll` を書きます。
  > この仕組みが働くのは、作者が予期していなかった遮蔽（一時的なオーバーレイ、位置が定まりきっていないスティッキーヘッダーなど）に対してだけです。
  > adb 自身の not-found フォールバックが、予期しない画面外の対象に対してすでに同じ役割を果たしているのと同じ考え方です。
- **マルチタッチ**（BE-0232）: `pinch_contacts` / `rotate_contacts` が、対象の frame から 2 接点の座標を計算します。
  `rotate` は両端点を結ぶ直線の弦を掃きます。円弧の線形近似で、web バックエンドの rotate と同じです。
  2 つの接点を注入する経路は 2 つあり、この順に試します。
  1. 常駐 UI Automator サーバーの `POST /gesture` が、2 本の指を 1 つのマルチポインタの `MotionEvent` 列として `UiAutomation` で注入します。
     `UiAutomation` は shell の権限で動くので、**root は不要**です。記録の `via` は `resident` です。
  2. タッチスクリーンを検出できる rooted device では、2 スロットの protocol-B `sendevent` スイープへフォールバックします。
     フォールバックするのは、サーバーがないとき、サーバーがエンドポイントを持たないとき、リクエストを送る前にサーバーへ接続できなかったときの 3 つだけです。
     いずれも、画面に何も届いていない場合です。記録の `via` は `coordinate` です。

  サーバーがジェスチャを拒否したときはフォールバックせずにステップを失敗させ、応答が失われたときは着地したものとして扱います。
  どちらの場合も指がすでに画面に触れているかもしれず、その上に 2 つ目のジェスチャを重ねるより、明確に失敗させるほうが安全だからです。
  どちらの経路も使えない端末では、両方の前提条件を挙げた `UnsupportedAction` で失敗します。
  上の double-tap 経路と異なり、単一タッチへのフォールバックはありません。
  `MULTI_TOUCH` は能力集合で静的に宣言するので、preflight は adb 上の `gestures_multitouch` を通します。
  どの経路を使えるかは実行時に決まります。

### スクリーンショット、ライフサイクル、権限

- `screenshot` は `adb exec-out screencap -p` の PNG バイト列（バイナリを崩さない stdout）を書き出します。
- ライフサイクル（`AndroidEnvironment`、iOS の `simctl` シーケンスの双子）:
  1. 起動完了を待ちます。`getprop sys.boot_completed` を有界の期限まで polling する条件待機で、固定 sleep も、無期限にブロックする `adb wait-for-device` もありません。
  2. 必要に応じて APK をインストールします。続けて、端末のキューにあるブロードキャストの配信を待ちます。配信が遅れると、起動済みのアプリの画面が作り直されることがあるためです。待機には上限があり、上限に達した場合は警告をログに残して先へ進みます。
  3. `pm clear` でクリーン状態にします（`erase` 相当）。
  4. `am force-stop`。
  5. ランタイム権限を事前付与します（`pm grant`、後述）。
  6. `am start`。起動アクティビティはパッケージマネージャで解決し、launch env は intent extras として渡します。
  7. deeplink を開きます（`am start -a android.intent.action.VIEW`）。

  run の manifest は `backend: "adb"` を記録するので、選ばれた actuator が開示されます。
- **ランタイム権限**（BE-0210）: ターゲットの config `subject.grantPermissions` に列挙した権限を、lease 時に `adb shell pm grant <package> <permission>` で事前付与します。
  `pm clear`（付与をリセットします）のあと、起動の前に付与するので、ランタイムの権限プロンプトがシナリオを止めることがありません。
  ダイアログが現れてからタップするのではなく、事前に決定論的に付与することで、タイミングを run の経路に持ち込みません。
  列挙する権限はアプリごとに異なるので、ドライバではなく config に置きます。
- `enter_app` / `leave_app`: `app:` ステップです。
  UI Automator は前面にあるアプリのウィンドウをもともと読めます。そのため、別アプリに入る操作は起動だけで済みます。
  ドライバは `cmd package resolve-activity --brief` でパッケージのランチャーアクティビティを解決します。
  続けて、`foreground` ステップと同じ `am start -n` で起動します。
  そのあと、そのパッケージが resumed のアクティビティを持つまで `dumpsys activity activities` を polling します。
  この待機は有界の条件待機で、期限を過ぎると `ElementNotFound` を送出します。
  パッケージにランチャーアクティビティがなければ、待たずに同じ例外を送出します。
  ドライバは自前のアプリスタックを持ちます。`leave_app` はスタックを pop し、1 つ下のアプリを同じ手順で前面へ戻します。
  いちばん外側のブロックを抜けたときの戻り先は、テスト対象アプリです。
  テスト対象アプリは別アプリの背後でもプロセスを保ちます。そのため、クラッシュ検知（`pidof` と exit-info、BE-0424）はこの切り替えをクラッシュと読みません。
  デバイスグループ（BE-0447）で共有するデバイスでは、ブロックを開いている間の前面アプリの検査は、入ったパッケージを期待します。

### 証跡とネットワーク

- **区間証跡**（BE-0007 の Unit 4）: `video` は `adb shell screenrecord` で録画し、`deviceLog` は `adb logcat` をストリームします。simctl の provider の双子です。
  `screenrecord` はデバイス側に書き込む（ホストのファイルへは流せない）ので、録画は停止時に SIGINT で確定させてから `adb pull` で回収します。
  `logcat` はファイルへストリームして SIGTERM で停止します。
  どちらも web バックエンドと同じ driver の `driver_interval` seam から供給するので、バックエンド非依存の `capture` ポリシーがそのまま両方を運びます（[evidence](evidence.md)を参照）。
- **ネットワーク**: adb backend はネットワークをネイティブには観測しません（`NETWORK` 能力を持ちません）。iOS と同じモックで対応します。
  アプリ側の collector の URL を launch env 経由で intent extra として渡すので、新しいコードパスなしに `mocks` が動きます。
- **デバイス制御**: `setLocation`、クリップボード操作、`push` に対応します。`push` は、アプリのプロセスが動いているあいだ、アプリ内の BajutsuAndroid のプッシュレシーバに届けます（BE-0498）。`background` ステップのあとのプッシュにも対応します。API 34 のエミュレータでは遅れずに届きました。`clearKeychain` だけが未対応のままです。
  `setLocation` は、ローカルの `emulator-<port>` の serial ではエミュレータのコンソール（`emu geo fix`、BE-0211）を使います。
  それ以外の対象は、実機と、`adb connect` で接続したエミュレータです。
  そうした対象では、まず adb がアプリに mock location の app-op を許可します。
  続いて BajutsuAndroid の位置レシーバが `gps` と `network` の provider を mock します（BE-0481）。
  lease の終わりに mock を解除し、app-op を元に戻します。
- **クリップボード**: `cmd clipboard` ではなく、アプリ内のレシーバ（`BajutsuAndroid`、BE-0233）を経由します。
  このコマンドは実機では黙って何もせず、Android 10 以降はフォアグラウンドのアプリと既定の IME しかクリップボードを触れないためです。
  そこで bajutsu は順序付き `am broadcast` を送り、アプリの内側のレシーバがアプリプロセスからこれを処理します。
  両方向を base64 で運ぶので argv に引用符付けは要りません。レシーバがなければ、空のクリップを読むのではなく明確に失敗します。
  XCUITest がクリップボードを simctl 経由で実現するのと同じく、協調するアプリがあればバックエンドが駆動できるので、adb は `clipboard` を公開し続けます。
  [`BajutsuAndroid`](../../BajutsuAndroid/README.ja.md) を参照してください。

> XML の属性名は UI Automator の `uiautomator dump` スキーマに従います。
> Views の `android:id` における `.`↔`_` の扱いは、シナリオ側で解決します。セレクタが id を両方の形で持ち、どちらにもマッチします（BE-0221）。
> そのため、共有の showcase シナリオが両 Android toolkit でそのまま走ります。
> [`android-e2e.yml`](../../.github/workflows/android-e2e.yml) が、`showcase-compose` と `showcase-views` を同じセットで駆動して push／PR ごとに検証します。
>
> fast ゲートでは、取得済みの XML フィクスチャに対して、パーサ、frame 中心タップ、transient-empty のリトライ、ambiguity 即失敗を検証します。
> adb は `brew install android-platform-tools` でインストールします。

### アプリに埋め込まれた WebView

シナリオの `web:` ブロックは、アプリが埋め込んだ WebView の中を読み取り、タップします（[BE-0482](../../roadmaps/BE-0482-android-webview-cdp/BE-0482-android-webview-cdp-ja.md)）。
adb のツリーでは、WebView の中身を選択できるほど細かく示さないことがよくあります。
そこで run は、Chrome DevTools Protocol（CDP）でページに到達します。
デバッグを有効にした Android の WebView は、`webview_devtools_remote_<pid>` という名前の abstract なローカルソケットで待ち受けます。
このソケットは CDP を話します。
`bajutsu/common/drivers/webview/` の `CdpDomSource` は、iOS のブリッジのクライアントと同じ `DomSource` の型を実装します。
そのため `WebContextDriver` は、両方のプラットフォームで変更なしに動きます。

ソケットを開くのはアプリです。
デバッグ可能なビルドが、最初の WebView を作る直前に `Bajutsu.enableWebViewDebugging(context)` を呼びます。
この呼び出しは WebView のプロバイダを読み込みます。`Application.onCreate` から呼ぶと、起動のたびに読み込みます。
すると WebView のパッケージの更新によって、WebView を開かないシナリオの途中でもアクティビティが作り直されることがあります。
呼び出し方は [`BajutsuAndroid`](../../BajutsuAndroid/README.ja.md) にあります。
このヘルパーはデバッグ可能でないビルドでは何もしないので、リリースビルドがソケットを開くことはありません。
bajutsu を動かすマシンには `android` extra（`websockets`）が要ります。
構成済みのバックエンドに Android が含まれていれば、`scripts/install.sh` がこの extra を入れます。

`web:` ブロックは 1 つごとにセッションを 1 つ開きます。ブロックが終わると、成否にかかわらずセッションを閉じます。

1. run は `adb shell ps -A` でパッケージのプロセスを列挙します。
   WebView は別の `android:process` に置かれることがあるので、`<package>:<name>` の子プロセスも残します。
2. それらのプロセスのソケットを `/proc/net/unix` から探します。
   各ソケットへ、空いているホストのポートを `adb forward` で転送し、ソケットごとのページ一覧 `/json/list` を読みます。
3. アタッチ済みで表示中のページだけを残します。
   その中から、`within` の解決したフレームを矩形に含むページを選びます。フレームはネイティブのツリーでのものです。
   一致が 0 件、または 2 件以上ならセレクタのエラーとしてステップを失敗させます。
   重なり合う 2 つの WebView も、推測せずに失敗とします。
4. 選んだページへ WebSocket を開きます。ブロックが終わると、開いた転送をすべて取り除きます。

ブロックの中では、`DomSource` の各メソッドが次の CDP 呼び出しに対応します。

| `DomSource` のメソッド | CDP 呼び出し |
|---|---|
| `query_dom` | 共有の `QUERY_JS` を `Runtime.evaluate` で実行します。web バックエンドと iOS のブリッジが実行するのと同じ走査です |
| `tap_element` | `document.elementFromPoint` でヒットテストし、その点に `Input.dispatchTouchEvent`（`touchStart`、`touchEnd`）を送ります。ページにクリックが届いた時点で終わり、待つのは最大 3 秒です。条件待ちの下限 `BAJUTSU_MIN_WAIT_TIMEOUT` がそれより長いときは、その下限まで待ちます。その間にページを再び読み取れなければ、タップは失敗します |
| `type_text` | フォーカスのあるテキスト欄の末尾へキャレットを移し、`Input.insertText` を送ってから `change` を発火します |
| `scroll_to` | `scrollIntoView` のスクリプトを `Runtime.evaluate` で実行します |

タップは信頼されたタッチなので、タッチイベントを待ち受けるページも反応します。
iOS のブリッジは、代わりにスクリプトでクリックします。
ページがタッチをクリックに変え、欄にフォーカスを移すのは、`touchEnd` が戻った少し後です。
そのためタップはそのクリックを待ちます。待たなければ、欄をタップした直後の `type` が、フォーカスのある欄を見つけられません。
クリックを取り消すページはクリックを発火しないので、この上限が過ぎた時点で、タップは送ったタッチだけで完了とし、警告を記録します。

通信の失敗はすべて `WebViewTransportError` という 1 つの例外型で送出されます。
この例外は run 全体を終わらせず、その理由でブロックを失敗させます。
よくある原因は、ソケットがないこと、CDP のエラー、アプリの再起動で閉じたソケットの 3 つです。
ソケットがないときの理由は、上のヘルパーを名指しします。

## Maestro を使うオプトインの Android actuator

`maestro` actuator は、[Maestro](https://github.com/mobile-dev-inc/maestro) を通して Android 端末を操作します。
この actuator は実験のためのものです。
run は `--backend maestro` と名前で指定されたときに限って使います。
`PLATFORMS` に含めていないため、`--backend android` は引き続き `adb` に解決されます。
`common/opt_in_actuators.py` の小さな表が、この actuator を `android` プラットフォームに対応づけます。
同じ表で、環境を共有する actuator として `adb` を指定します。
実装は `common/drivers/maestro/` にあります。

### transport の選択

Maestro への呼び出しはすべて 1 つの transport インタフェースを通ります。
実装は 2 つあります。
1 つは Command Line Interface（CLI）です。
もう 1 つは、Maestro に同梱される Model Context Protocol（MCP）サーバーです。
環境変数 `BAJUTSU_MAESTRO_TRANSPORT` でどちらを使うかを選びます。

| 値 | 入口 | 画面の読み取り | タップ |
|---|---|---|---|
| `mcp`（デフォルト） | 常駐する `maestro mcp` サーバー 1 つと標準入力でやり取りする | 約 0.1 秒 | 約 0.9 秒 |
| `cli` | 呼び出しごとに `maestro` プロセスを 1 つ起動する | 4〜6 秒 | 6〜8 秒 |

CLI は呼び出しのたびに Java Virtual Machine（JVM）を起動します。
Maestro のドライバーも毎回起動します。
MCP サーバーは、どちらの起動も 1 回で済みます。
MCP サーバーは起動のたびにポート 9999 で Web ビューアーも開きます。
このため、1 台のマシンで同時に動かせる MCP transport は 1 つです。

### 前提条件

前提条件は 2 つあります。
1 つ目は、`PATH` 上に `maestro` CLI があることです。
Maestro 自身の Homebrew tap である `mobile-dev-inc/tap` からインストールします。
Homebrew 本体の `maestro` formula は、無関係の製品をインストールします。

2 つ目は、端末がデフォルトの adb サーバーにつながっていることです。
Maestro はポート 5037 の adb サーバーでシリアルを探します。
`ANDROID_ADB_SERVER_PORT` は参照しません。
ドライバーは Maestro を起動する前にシリアルを確かめます。
シリアルが見つからなければ、run はセットアップのエラーで終わります。
この確認がないと、Maestro はエミュレーターのポートを順に調べ、コンソールポートで止まり続けることがあります。

Maestro のプロセスは、`MAESTRO_CLI_NO_ANALYTICS` と `MAESTRO_DISABLE_UPDATE_CHECK` を設定した状態で起動します。
run は、分析の送信にも更新の確認にも依存しません。

### 読み取りと操作

`query()` は Maestro の view hierarchy を読みます。
adb バックエンドと同じパーサーが、読んだ内容を `Element` の値に変換します。
どちらの actuator でも、シナリオは同じ要素に解決されます。
ステータスバーのような System UI の描画は取り除きます。
ただし、画面に System UI しかないときは残します。
セレクターの解決は共通の base 層で行います。
曖昧なセレクターは、Maestro へ渡る前の段階で失敗します。

各ジェスチャーは、許可リストから組み立てた、コマンドを 1 つだけ持つ Maestro フローになります。
タップには `tapOn`、`doubleTapOn`、`longPressOn` を使います。
そのほかに `swipe`、`inputText`、`eraseText`、`back` を許可します。
タップにはすべて `retryTapIfNoChange: false` を付けます。
付けないと、Maestro は画面が変わらなかったタップを繰り返します。
ユニットテストは `launchApp`、`clearState`、`runFlow`、`repeat` を拒否します。
これらのコマンドはアプリを初期化したり、操作を 2 回行ったりするおそれがあります。
Maestro は長押しを固定の時間だけ保持します。
ドライバーは `longPress` ステップの時間を記録しますが、操作には反映できません。

Maestro のコマンドにない操作は、`adb shell` の補助経路で行います。

| 操作 | 補助経路での実現方法 |
|---|---|
| `select`・`copy`・`paste` | `input keycombination` で送る Ctrl+A・Ctrl+C・Ctrl+V |
| `press` | `input keyevent` で送るキー。繰り返しも 1 回の呼び出しにまとめる |
| `openUrl`・`app:` | `am start` と、前面のアプリを確かめる activity のダンプ |

補助経路は `uiautomator` も Bajutsu の常駐サーバーも動かしません。
どちらも、Maestro の端末側ドライバーと UI Automation の接続を取り合うためです。
環境が常駐サーバーを起動しないのも同じ理由です。

### Maestro が応答しないとき

Maestro への呼び出しの終わり方は 3 通りあり、それぞれに規則があります。

| 終わり方 | 例 | ドライバーの扱い |
|---|---|---|
| リクエストが送られなかった | プロセスの起動に失敗 | transport を起動し直し、1 回だけ再試行 |
| 送られたが応答がなかった | タイムアウト | 届いたものとして警告を記録し、再送しない |
| Maestro がエラーを返した | フローの失敗 | Maestro のメッセージとともにステップが失敗 |

応答がなかったジェスチャーは、端末に届いている可能性があります。
再送すると操作が 2 回になり、以降のシナリオを壊しかねません。
届かなかった場合でも、失うのは条件待ち 1 回分の失敗だけです。

呼び出しの途中で終了した Maestro のプロセスは、端末側ドライバーに UI Automation の接続を握らせたままにすることがあります。
その場合、transport は終了処理と同じく `am force-stop dev.mobile.maestro` を実行します。

### 能力

この actuator は、adb の能力集合から一部のトークンを除いて宣言します。
除くのは、Maestro と並んで使える経路がないトークンです。

| 除くトークン | 理由 |
|---|---|
| `pickerWheel`・`renderGrid` | 常駐サーバーが必要 |
| `multiTouch` | 唯一の経路に root 化した端末が必要 |
| `selectPhotos` | ピッカーをノードのパッケージで探すが、Maestro の hierarchy にはパッケージがない |
| `deviceGroup` | メンバーごとに MCP サーバーが起動し、ビューアーのポートが衝突する |
| `handleNotificationBanner` | Maestro の hierarchy でヘッズアップ通知を確認できるまで保留 |
| `appTrace` | タグで絞った `logcat` で、このドライバーの区間処理は記録しない |

これらを必要とするシナリオは、どのバックエンドでも同じように事前チェックで失敗します。
serve の worker はこの actuator を公開しません。
使えるのはローカルの `bajutsu run` だけです。

### actuator の削除

`tests/test_maestro_removal_ledger.py` は、パッケージの外で Maestro を名指しする行をすべて列挙します。
新しい参照が現れると、このテストは失敗します。
actuator を削除するには、パッケージとそのテストを削除します。
次にこの節と台帳が列挙する行を削除し、`make check` を実行します。

## Flutter（ネイティブバックエンド経由）

Flutter アプリは、**既存の XCUITest／adb バックエンドをそのまま**使って駆動します。Flutter は自前のバックエンドを追加しません
（ロードマップ [BE-0008](../../roadmaps/BE-0008-flutter-support/BE-0008-flutter-support-ja.md)）。

Flutter は Skia／Impeller で自前のピクセルを描きますが、ネイティブバックエンドはピクセルを一切読まず、OS のアクセシビリティツリーを読みます。
Flutter は、自身の semantics ツリーをエンジンがそのツリーへ橋渡しします。

- Android の `AccessibilityBridge` は、各 `SemanticsNode` を仮想の `AccessibilityNodeInfo` に変換します。
- iOS のエンジンは、`UIAccessibility` 要素を公開します。

したがって、`Semantics(identifier: …)` を設定したウィジェットは、両バックエンドで解決可能な要素として現れます。
bounds 中心への tap は、semantics ノードの画面上の矩形と Flutter 自身のヒットテストを通じて着地します。
セレクタモデル、機械アサーション、ランナーは、バイト単位でそのまま変わりません。

id 規約は、上の iOS と Android のものと並べて記します（Flutter **3.19 以降**。このバージョンで `SemanticsProperties.identifier` がプラットフォームのツリーへ写り始めました）。

| `Selector` フィールド | Flutter（ネイティブバックエンド経由） |
|---|---|
| `id`（主）| `Semantics(identifier: "…")` → `accessibilityIdentifier`（iOS）／ `resource-id`（Android）|
| `label`（補助）| ウィジェットの semantics ラベル（可視テキスト）|
| `value` | ウィジェットの semantics `value`（状態のミラー、`Semantics(value: …)`）|
| `traits`（役割フィルタ）| プラットフォームのウィジェットクラス／trait として公開される semantics の役割（`button`、`selected` など）|

アプリが満たすべき前提が 2 つあります。いずれもレンダラではなく Flutter の semantics の状態に関わるものです。

- **semantics は遅延構築されます。** Flutter は、アクセシビリティのクライアントが接続したとき、またはアプリが `SemanticsBinding.instance.ensureSemantics()` を呼んだときにだけ、ツリーを組み立てます。
  両バックエンドとも、接続が構築の引き金になります。
  Android では UI Automator がアクセシビリティサービスとして接続します。
  そして、この項目が実機で確かめたとおり、**iOS でも XCUITest ランナーのアクセシビリティ照会が引き金になります**。
  したがって、駆動される経路に `ensureSemantics()` の呼び出しは要りません。
  showcase アプリは、既定でオフの `--dart-define=ENSURE_SEMANTICS=true` の裏にこの呼び出しを残しています。
  アクセシビリティのクライアントなしで駆動されるアプリのための、文書化されたフォールバックです。
- **semantics を持つウィジェットしか現れません。** 標準の Material／Cupertino ウィジェットやテキストは、semantics を自動で持ちます。
  `CustomPaint` で描いたコントロールを `Semantics` で包んでいなければ、ツリーに入りません。
  `Semantics(identifier: …)` で包むことは、id を公開する規約と同じ操作です。
  Flutter はナビゲーションの見た目も自前で描くので、アプリは戻るコントロールの identifier も、プラットフォーム規約 `BackButton`（`base.OS_BACK_BUTTON`）に設定します。
  iOS バックエンドの `back` ステップが、この identifier をタップします。Android ではシステムの戻るキーが従来どおり pop します。

**実機検証済みです。** ネイティブ showcase アプリの Flutter 双子（[`demos/showcase/flutter`](../../demos/showcase/flutter)）を、
`showcase-flutter`（iOS、XCUITest）と `showcase-flutter-android`（Android、adb）のターゲットで駆動します。
共有の `scenarios/` セットがそのまま走ります。確認した内容は次のとおりです。

- id ベースのセレクタ。
- 状態ミラーに対する `value` アサーション。
- 遅延構築（culling）される Notices リストへの scroll-to-element。
- ネイティブの 2 本指 `pinch`／`rotate`。

`make -C demos/showcase run-flutter`（iOS）／ `run-flutter-android`（Android）で実行します。

スコープ外（理由はロードマップ項目を参照してください）:

- **アプリ内 collector／receiver ライブラリを必要とする機能。** 2 つの機能は、`BajutsuKit`（iOS）／ `BajutsuAndroid`（Android）がアプリにリンクされていることに依存します。
  Flutter アプリは、プラグインなしを保つためこれらをリンクしていません。
  - **`network` の捕捉と `mocks`** は、アプリ内のインターセプタ（iOS は `BajutsuKit` の `URLProtocol`、Android は `BajutsuAndroid` の OkHttp インターセプタ）に通信を通します。
    Flutter の Dart `HttpClient` はそのどちらも通らないので、`network` 証跡と `mocks` は Flutter の通信を観測しません。
    アプリの `*.status` ミラーは、シナリオが依拠する決定論的な wait／assert を引き続き駆動します。
    Dart の HTTP をネイティブのスタックへ通すこと（`cupertino_http`／`cronet_http` 経由）は後続作業です。
  - **Android の device-control `clipboard`** は、`BajutsuAndroid` のアプリ内レシーバ（BE-0233）を往復します。
    そのため、`device.yaml` と `text_selection_android.yaml` の `setClipboard`／`clipboard` ステップは Flutter Android ターゲットで失敗します。
    iOS の device-control クリップボードは、アプリの協力なしに simctl を通るので、Flutter iOS ターゲットでは動きます。この差は Android だけのものです。
  - **Android の `push` ステップ**は、BajutsuAndroid のプッシュレシーバに届きます（BE-0498）。Flutter アプリは BajutsuAndroid をリンクしていないため、Flutter Android のレーンは `push` を除外します。

  これらを除けば、Flutter ターゲットはネイティブ双子が回すのと同じ実機シナリオ群を通ります。
  外れるのは、Flutter とは無関係にプラットフォームで制限されるものだけです。

  - マルチタッチ（`gestures_multitouch`）は、adb では root 化したエミュレータを要します（ネイティブ Android アプリと同様）。
  - `text_editing` は、ネイティブのスイートでも iOS 専用です。
- **ディープリンクからタブへのルーティング。** Flutter ターゲットは、フレーバごとのスキームを登録します（Android の `VIEW` intent-filter、iOS の `CFBundleURLTypes`）。
  ネイティブ双子は、URI をタブへルーティングします。タブを選び、ルートまで戻し、開いているモーダルを閉じます。
  Flutter アプリは、まだ受け取った URI を処理しません。
  スキームを登録しているのは、BE-0007 のディープリンク実行の後続スライスが `am start -a VIEW -d <scheme>://<tab>` や `simctl openurl` で駆動できるようにするためです。
  アプリ側のハンドラは、そのスライスで入ります。
  リテラルスキームのディープリンクを駆動する共有シナリオは今はなく（`navigation.yaml` や `notices.yaml` は launch env とタップだけで駆動します）、実機検証には影響しません。
- **iOS の `copy` ステップ。** XCUITest ドライバは、UIKit の編集メニューを使って選択とコピーをします（[BE-0493](../../roadmaps/BE-0493-ios-edit-menu-text-selection/BE-0493-ios-edit-menu-text-selection-ja.md)）。
  Flutter は、編集メニューの代わりに独自のテキスト選択ツールバーを描きます。
  このツールバーも「Select All」と「Paste」のラベルを持つので、Flutter の iOS ターゲットでも `select`、`clear`、`paste` は動きます。
  ただし、「Select All」で文字列を選択するとツールバーが閉じ、そのあと「Copy」項目が出ないので、`copy` は `ElementNotFound` で失敗します。
  `run-flutter` は、コピーするシナリオを含む `paste.yaml` と `text_editing.yaml` を、`textselection` タグで実行から外します。
- **Flutter Web（CanvasKit）。** canvas へ描き、要素を DOM に出さないので、Playwright バックエンドでは解決できません。
- **iOS の `noax` 双子。** a11y ビルドが公開の実証です。identifier を持たない別の iOS バンドルには、Flutter フレーバによる bundle id の分離が要り、後続作業とします。
  Android の `noax` 双子は同梱します（`showcase-flutter-android-noax`）。Gradle のプロダクトフレーバでビルドします。

## Playwright（web）

Playwright backend は、Playwright（Python）によるヘッドレス Chromium で駆動します。
Mac も Simulator も要らず Linux で動くため、`make check` と同じツールチェーンに収まります。
実装: `common/drivers/playwright.py`（ロードマップ [BE-0041](../../roadmaps/BE-0041-web-playwright-backend/BE-0041-web-playwright-backend-ja.md)）。

- `query()`: 文書ごと（メインページ、続いて各 iframe）に 1 本の `evaluate()` が、可視、操作可能、アクセシビリティ関連の DOM ノードを走査します。
  純粋なパーサ（`parse_dom`）が各ノードを `Element` に写像します。id 規約は iOS の accessibilityIdentifier の web 版です。
  - `data-testid` → `Selector.id`。
  - `driver.idAttributes`（BE-0543）→ `Selector.id` の読み取り元になる、優先順の属性リスト（例：`[data-testid, id]`）。
  - ARIA `role`（またはタグ）→ `traits`。
    ネイティブの checkbox と radio は、タグではなく type を報告。どちらも ARIA の checkbox や radio の role と同じ `switch` trait。
  - accessible name → `label`。フォームの入力要素での優先順位は `aria-label`、関連付いた最初の `<label>` のテキスト、要素自身のテキストの順。
    ボタンのようなそれ以外の要素では、`<label>` より要素自身のテキストが優先。
    `el.labels` には、`for` 属性で結ばれた `<label>` と、要素を包む `<label>` の両方が並ぶ仕組み。
    コンポーネントライブラリが装飾したチェックボックスも、利用者が読む文字列で指定可能。
    `<label>` の付いた control では、`<label>` 自身も同じ名前のテキスト要素として出現（[BE-0523](../../roadmaps/BE-0523-web-tap-through-owning-label/BE-0523-web-tap-through-owning-label-ja.md)）。
    control を選ぶには、セレクタに control の `id` か次の trait を追加。
    - チェックボックスとラジオ：`switch`
    - `<input>`：`textField`
    - `<textarea>`：`textView`
    - `<select>`：`button`
  - `value` は、タグごとに異なる出どころから読みます。`<a>` は `href`、`<img>` は `src`、`<time>` は `datetime` です。
  - `<input>`、`<select>`、`<textarea>`、`<meter>`、および `value` 属性を持つ `<progress>` は、`role` を併せ持つ場合でも、その時点の `value` プロパティを読みます。
    これらの `aria-valuenow` は実際の値に追いつかないことがあるためです。
  - `value` 属性を持たない `<progress>` と、`role="slider"` のように明示的な `role` を持つそれ以外の要素は、`aria-valuetext`（ないか空なら `aria-valuenow`）を読みます。
- **プレーンテキスト**: `query()` は、上の規則のどれにも当てはまらないものの自分のテキストを持つ要素（見出し、段落、`<span>` など）も返します。
  ラベルはその要素のテキストで、トレイトは `staticText` 1 つだけです。
  `staticText` は、iOS がラベルに付けるトレイトと同じ名前です。
  そのため、`{ label: Welcome, traits: [staticText] }` のようなセレクタは、両方のプラットフォームで同じ意味になります。
  iOS の WebView ブリッジも同じスクリプトを実行するので、ハイブリッドアプリの WebView でもプレーンテキストを同じように読みます。
  次の 2 種類のテキストは返しません。どちらも、これまで 1 つの要素に解決していたセレクタを複数の要素に一致させてしまうからです。
  - 操作できるコントロール（ボタン、リンク、入力欄）の中のテキストです。コントロールのラベルがすでにそのテキストを含んでいます。
  - もっとも近い祖先のうち `data-testid` か `role` を持つ要素と、同じラベルになるテキストです。

  ページ内の別の場所にある同じテキストは、除外の対象になりません。
  たとえば「Sign in」という見出しとボタンが同じページにあると、`tap: { label: Sign in }` は両方に一致して失敗します。iOS でも同じ結果になります。

  テキスト要素のラベルには、その中にあるコントロールのテキストも含まれます。
  そのため、「Terms」というリンクを含む段落は、リンクと並んで `labelMatches: Terms` に一致し、そのパターンに対する `count` も 1 つ増えます。
  目的の要素を指すには、`traits: [button]`、`within`、`index` のいずれかを加えます。

  テキスト要素も、文書順で `index` の数に入ります。
  そのため、これまで「Settings」という見出しを飛ばしていた `{ label: Settings, index: 1 }` は、エラーを出さないまま、その見出しを指します。
  `index` は `traits` と組み合わせて使います。
- **iframe**: `query()` は、入れ子を含むすべての iframe の文書も読み、その要素を同じスナップショットに加えます。
  - ドライバーは親ページの `contentDocument` ではなく Playwright のフレームツリーをたどるので、クロスオリジンの iframe にも届きます。
  - 各要素の frame は、iframe のコンテンツボックスの原点の分だけずらします。その結果、ほかの要素と同じくメインページの CSS ピクセルで表されます。
  - iframe の表示領域の外へスクロールした要素は画面上にないので、スナップショットに含めません。
  - 平行移動以外の CSS の transform がかかった iframe（拡大縮小したデバイスプレビューや左右反転した表示など）は、まったく読みません。
    中の座標が画面と一致せず、tap がエラーなしに別の場所へ当たってしまうからです。
  - クロスオリジンの iframe から読んだ要素には `crossOriginFrame: true` が付きます。
    セレクタとアサーションは、ほかの要素と同じように扱います。
    一方、`doctor` の採点と crawl の画面モデルからは除きます。埋め込んだ外部のページには、アプリ側では id を付けられず、探索もできないからです。
  - セレクタはスナップショット全体に対して解決します。2 つの iframe に同じ `data-testid` の要素があると、セレクタは両方に一致します。`index` を指定すれば 1 つに絞れます。
    外部サービスの埋め込みも同じ扱いです。動画プレイヤーの「Share」ボタンがあると、アプリ側の `{ label: Share }` が曖昧になることがあります。
    その場合は `within` か `traits` でアプリ側に絞ります。
  - `tap` と `selectOption` は、`elementFromPoint` によるヒットテストを要素自身の文書の中で行います。
    その前に、点が外側の各 `<iframe>` に当たっているかをドライバーが確かめます。
    iframe の上にオーバーレイがあると `ElementNotTappable` になり、エラーがそのオーバーレイを名指しします。
  - 点が対象自身の `<label>` に当たった場合は命中扱い。ブラウザが `<label>` へのクリックを、関連付いた control へ転送するため。
    コンポーネントライブラリには、ネイティブの `input` を見えないように切り抜き、その位置に `<label>` を描く作りも存在。利用者が押すのはその `<label>`。
    このときのステップの記録は `owningLabel` の置き換え。
    ほかの control に属する `<label>` と、対象自身の `<label>` の中にあるリンクのような操作可能な要素は、引き続き覆いの扱い。
    リンクへのクリックはリンク自身の動作を起こすだけで、control へは転送されないため。
- `tap(sel)`: adb バックエンドと同様、`query()` のスナップショットに対し共有の `resolve_unique`/`find_all` で要素を**一意に**確定し、**frame 中心**を座標クリック（`page.mouse.click`）します。
  Playwright 自身の `get_by_test_id().click()` は**あえて使いません**。これによりセレクタの意味が他のどの backend ともバイト単位で一致します。
- `read_attributes(reads)`（BE-0466）は `attribute` アサーションを支えます。アサーションのブロックに含まれる `(sel, name)` の組をすべてまとめて受け取ります。
  1 回の `page.evaluate` で `QUERY_JS` と同じ走査を行い、各レコードに要求された名前すべての `getAttribute` の値を持たせます。
  そのため、ブロック全体を同じ時点の値で読めます。
  各 `sel` は、タップと同じ `resolve_unique` で解決します。
  組ごとに、値、属性がないときの `None`、セレクタが送出した `SelectorError` のいずれかを返します。
  `SelectorError` は送出せずに値として返すので、ほかの組の読み取り結果は失われません。
  iframe 内の要素、ほかの要素に覆われた要素、ビューポートの外にある要素も、列挙されるほかの要素と同じく読み取れます。
  ほかのバックエンド（XCUITest、adb、iOS の WebView コンテキスト）は `UnsupportedAction` を送出します。
- `type_text` は `page.keyboard` で入力します（オーケストレータが先に `into` をタップしてフィールドにフォーカスします）。
  `screenshot` は `page.screenshot`、`wait_for` は `find_all` による単発です。
  どの backend も同様で、締め切りまでのポーリングは共有ヘルパ `base.wait_until` が担います。
- ライフサイクルは driver が所有します。新しい `BrowserContext` が `erase` 相当、`navigate()`（`page.goto(subject.url)`）が `launch`、`close()` でブラウザを破棄します。
  simctl のデバイスは無いので、run はダミーのリースを使い、device control は持ちません。
- **デバイスモード**（BE-0228）: web ターゲットの `runsOn.browser.emulate` 設定が、各 `BrowserContext` の生成のしかたを選びます。
  値は、`desktop`（省略時の既定で、素のデスクトップコンテキスト。従来と変わりません）か、Playwright のデバイスプリセット名（例 `iPhone 13`）です。
  - プリセットは `playwright.devices` に対して解決します。
    その記述子（viewport / `device_scale_factor` / `is_mobile` / `has_touch` / `user_agent`）を `reduced_motion="reduce"` と並べて `new_context(**kwargs)` にマージするので、ターゲットをそのモバイル端末として駆動します。
  - 記述子は**遅延**して解決し（config 読み込みが Playwright を import することはありません）、記憶します。
    そのため、`reset_context`（クロールのクリーンな起点）と `relaunch`（BE-0077）は、同一のコンテキストを組み直します。
    モードはブラウザのライフサイクル全体を通して安定します。エンジンや `reduced_motion` が既に守っているのと同じ不変条件です。
  - 不明なプリセットは、ドライバー起動時に `ValueError` で明示的に失敗します。
  - これは**デスクトップ級ブラウザでのエミュレーション**です。デスクトップ級ブラウザの中でモバイルの viewport とタッチ入力を用いる、Chrome DevTools のデバイスツールバーが行うのと同じものです。
    実機のモバイルブラウザやデバイスクラウドではありません。本物のモバイル OS が必要なら、Android バックエンドが経路です。
- **明示的なサイズ**（BE-0528）: `runsOn.browser` の `viewport` と `deviceScaleFactor` を、`new_context` に渡します。
  ほかのエミュレーション項目は設定しません。
  ユーザーエージェント、`is_mobile`、`has_touch` はデスクトップの値のままです。
  `reset_context` と `relaunch` も同じコンテキストを組み直すので、どのシナリオもターゲットのサイズで始まります。
  プリセットと併用すると、config の読み込みで拒否します。
  `setViewport` ステップは、動いているページを `set_viewport_size` でリサイズし、`window.innerWidth` と `window.innerHeight` が新しいサイズを返すまで待ちます。
- **方向指定の `swipe` はスクロールになる**（BE-0227）: 方向指定形式 `swipe: { on, direction }` の意味は「スクロール」であり、マウスドラッグは web ページをスクロールしません。
  そこで web バックエンドは、実際にスクロールを起こす入力プリミティブへ、コンテキストの入力モード（上記の `runsOn.browser.emulate`）に応じて振り分けます。
  - **デスクトップ**（ポインター）コンテキストでは、ジェスチャーの起点で `page.mouse.wheel(...)` を発火します。
    wheel の移動量は travel の符号を反転したものなので、`up` の swipe はページを**下へ**スクロールさせ、トラックパッドやホイールとまったく同じ挙動になります。
  - **タッチ**コンテキスト（モバイルの `runsOn.browser.emulate`）では、CDP による 1 本指の本物のタッチドラッグ（`pinch` / `rotate` と同じ経路）を使い、ページのタッチリスナとスクロールリスナが発火します。
  - **座標**形式 `swipe: { from, to }` は変わりません。canvas やマップのパン、ドラッグハンドルのための素のドラッグの最終手段として、`page.mouse` のドラッグのままです。
  - `codegen` も、方向指定形式にはデスクトップの wheel スクロールを出力します。
    生成された Playwright テストは、従来の何も動かないドラッグではなく、物理的に正しい向きへスクロールします。
    codegen には `amount` を掛ける viewport がないため、距離は既定の固定値です。
  - 別途用意した `drag` アクション（要素アンカーのポインタドラッグ。リサイズ用の仕切りやスライダーなど）は、ドライバーの `swipe` に振り分けられます。
    web では、掴んだ要素を実際に**動かす** `page.mouse` のドラッグになります。スクロールするだけの方向指定 `swipe` とは対照的です。
- **マルチタッチ**（BE-0054）: `pinch` / `rotate` は、Chromium DevTools プロトコル（`Input.dispatchTouchEvent`）で 2 本指のドラッグとして合成します。
  `mouse` は単一ポインタなので、ジェスチャは CDP 経由（実際のタッチと同じ経路）で送り、ページのタッチリスナが発火します。
  要素の中心を 2 本指の基準点とし、`scale` が指の間隔を広げ/狭め、`radians` がその中心まわりに回転させます。
- **ネイティブネットワーク**（BE-0054）: Playwright はページが出すすべてのリクエストを見られるので、`--network` はアプリ側の協力なしに web でも動きます。
  `network_collector()` がページの `requestfinished` イベントを iOS と同じ `NetworkExchange` に変換するため、`request` アサーションも `network.json` 証跡もそのまま使えます。
  シナリオの `mocks` は `page.route` でその場で fulfill します。一致したリクエストには既定のレスポンスを返し、`mocked: true` を立てて記録します。
  一致判定は決定論的な `request` マッチャを再利用し、モデルは一切使いません。
- **コンソール / ページエラー、動画の証跡**（BE-0054）: `deviceLog` キャプチャ種別は、ブラウザのコンソールと未捕捉のページエラーを `<scenario>/device.log` にストリームします。
  `video` は、シナリオ全体を録画します。どちらも simctl ではなく Playwright ネイティブで、iOS の os_log / simctl 動画に相当します。
  - 録画は、シナリオの `capture` に `video` があるときだけ有効化します（`BrowserContext` を `record_video_dir` 付きで生成）。
    `video` インターバルが、context クローズ時に `<scenario>/scenario.webm` へ確定させます。
  - Playwright の録画機能は、常に Matroska/WebM を書き出します。
    そのため `PlaywrightDriver.video_extension` は、他のバックエンドが使う `.mp4` を借用せず、実際のコンテナに合わせてアーティファクト名を決めます。
    simctl と adb は本物の mp4 を書き出すため、そちらは従来どおり `.mp4` のままです。
  - プールは、ドライバの `driver_interval`（adb バックエンドと共有する、driver 供給の区間証跡 seam）を `FileSink` に注入します。`video_extension` も同様に注入します。
    バックエンド非依存の同じ `capture` ポリシーが両方を運びつつ、各アーティファクトは自分の中身を正直に名乗ります。

> `playwright` は**遅延 import** されます（実際にブラウザを起動するときだけ読み込む）。そのため既定の CLI パスには決して載りません（`tests/serve/test_import_guard.py` で固定）。
> インストールは `uv sync --extra web` ＋ `uv run playwright install chromium` です。
> `demos/web` のデモ（`make -C demos/web e2e`）が、小さな静的 web アプリを端から端まで駆動します。

## FakeDriver

実機なしで orchestrator / runner / record をテストするためのインメモリ実装です。実装: `common/drivers/fake.py`。

- `screen`（`Element` のリスト）を保持し、`query()` で返します。
- `tap` / `long_press` は本物同様 `resolve_unique` を通します（曖昧 / 不在は `SelectorError`）。
- `react` コールバックで「操作に応じて画面が変わる」動作をスクリプトできます。
- `actions` に実行した操作を記録します（検証用）。

```python
def react(driver, kind, arg):
    if kind == "tap":
        driver.screen = [...]  # タップ後の画面に差し替える
FakeDriver(screen=[...], react=react)
```

## バックエンド選択と actuator

実装: `bajutsu/common/backends.py`。

```python
PLATFORMS = {                              # プラットフォームトークンは actuator 列へ展開（安定度順）
    "ios":     ("xcuitest",),              #   BE-0290 で idb を撤去して以来、iOS の唯一の actuator
    "android": ("adb",),                   #   Android の唯一の actuator（BE-0007）
    "web":     ("playwright",),            #   実装済み（BE-0041）
    "fake":    ("fake",),                  #   メモリ上のテスト/デモ用ドライバ
}
COST_ORDER: dict[str, tuple[str, ...]] = {}  # 空。どのプラットフォームもコスト順が安定度順と食い違わない
IMPLEMENTED = {"fake", "playwright", "xcuitest", "adb"}  # 今日ドライバがある actuator

def default_available(actuator) -> bool:   # 実装済みかつ裏のツールがあるか（playwright はパッケージ import、fake は常に可）
def resolve_actuators(backends) -> list:   # 各トークン（プラットフォーム/actuator）を actuator 列へ展開
def select_actuator(backends, available) -> str:  # 安定度順で最初の「実装済み かつ 利用可能」
def select_actuator_cost_first(backends, available) -> str:  # シナリオ無しで、最も安い利用可能な actuator（BE-0267）
def select_actuator_for_scenario(backends, scenario, available, caps) -> str:  # 利用可能かつ十分な、最も安い actuator（BE-0240）
def make_driver(actuator, udid, *, base_url=None, runner_port=None) -> Driver:  # "xcuitest"→XcuitestDriver, "playwright"→PlaywrightDriver, "fake"→FakeDriver
```

- **プラットフォームが actuator を決めます。** target の必須キー `platform`（`ios` / `android` / `web` / `fake`）が actuator を決めます。
  config の `backend:` キーは [BE-0452](../../roadmaps/BE-0452-target-config-restructure/BE-0452-target-config-restructure-ja.md) で取り除きました。
  現状は、どのプラットフォームも単一の actuator に解決します。
  `ios` は `xcuitest`（BE-0290 で idb を撤去しました）、`android` は `adb`、`web` は `playwright` です。
  - `--backend`（とサーバのリクエスト本文の `backend`）は、順序付きのフォールバックのリストではなく、検査です。
    target のプラットフォーム、そのプラットフォームの actuator 名、`fake` のいずれかを受け付けるので、`--backend ios` と `--backend xcuitest` は等価です。
    それ以外の値やカンマ区切りのリストは、終了コード 2 で終了します。
  - `--backend fake` は、どの target も fake ドライバで動かします。
    fake ドライバには読み取るデバイスがないので、`runsOn` の条件を照合せず、run も増やしません。
    そのことを、呼び出しが 1 回だけ通知します（[configuration](configuration.md#デバイスの条件runson)）。
  - `serve --backend` と `provision --backend` は、それぞれ独自の意味を保ちます。
  - **actuator を複数持つ**プラットフォームのための仕組み（シナリオごとのコスト順解決。BE-0240）は、将来のプラットフォームに備えて残しています。今それを使うプラットフォームはありません。
- **二つの順序が二つの問いに答えます。**
  - **安定度順**（`PLATFORMS`、最も高機能なものから。[concepts](concepts.md#5-安定度順ラダーstability-ladder)）は、`select_actuator` を駆動します。
    これは、まだシナリオが手元に無くコストも問わない場面で使う、可用性だけの選択です。
    場面は、`doctor`、プールの起動時セットアップ、明示的な単一 actuator の固定です。
  - **コスト順**（`COST_ORDER`、最も安いものから）は、`select_actuator_for_scenario` と `select_actuator_cost_first` の両方を駆動します。
    両者は候補解決の前段（`_cost_ordered_available`）を共有します。
    `COST_ORDER` が空になった今、プラットフォームのコスト順は安定度順そのものなので、いずれも単一候補に落ち着きます。
  - `select_actuator_for_scenario` は、さらに `capability_preflight.unsupported`（BE-0082）を各候補の能力集合に対して再利用します。
    利用可能で、かつそのシナリオのステップに十分な最初の候補を返します。
  - `select_actuator_cost_first` は、同じコスト優先の選択をシナリオ無しで行うものです。
    能力の昇格判定なしに「立ち上げられる中で最も安い actuator」だけが必要な場面（serve の Author タブの **Capture** と **Enrich**。BE-0267）で使います。
  - どちらも、解決した候補が 1 つに収まる場合は `select_actuator` に委譲します（その診断メッセージを保ちます）。現状はどのプラットフォームも単一 actuator なので、常にそうなります。
  - 利用可能なものが無ければ `RuntimeError` になります（CLI は終了コード 2）。
- `web` は `playwright` に、`android` は `adb` に解決され、どちらも**実装済み**です
  （[vision → reach](vision.md#1-reachより多くのプラットフォームと面)）。
- 可用性判定 `available` は注入可能です（テストで差し替え可）。既定は `shutil.which` です。
  `fake` は実行ファイル不要で、常に利用可能です。
- actuator は**シナリオごと**に 1 つ確定し、そのシナリオの実行のあいだ固定です（BE-0240）。
  どの瞬間もリースしたデバイスを操作する actuator はちょうど 1 つで、実行の途中で切り替わりません。
  これは従来の「run ごとに固定」という単位をシナリオ単位へ狭めたもので、単一 actuator の規則を緩めるものではありません。

操作は単一の actuator にとどまります。リスト内の非 actuator バックエンドは、**read-only な証跡フォールバック**として機能します
（DESIGN §9、[BE-0020](../../roadmaps/BE-0020-multi-backend-evidence-fallback/BE-0020-multi-backend-evidence-fallback-ja.md)）。

- その種別の provider には、actuator が欠く能力（例: `Capability.NETWORK`）を `capabilities()` で表明する同一プラットフォームのバックエンドを充てます。
- フォールバックには、狭い `EvidenceProvider` Protocol 経由でのみアクセスします。tap/type/swipe は型レベルで不可能です。
- gap を埋めるバックエンドがない場合は、理由を記録して skip します（`SkippedCapture`）。なだらかな劣化であり、run の失敗にはなりません。
- この方法で埋められるのは `network` だけです。
  区間証跡の種別（`video`、`deviceLog`、`appTrace`）は、[BE-0467](../../roadmaps/BE-0467-environment-specific-settings/BE-0467-environment-specific-settings-ja.md) 以降それぞれが独立した能力です。
  これらは actuator のルートだけで判定し、そのルートで記録できなければ skip します。

来歴の詳細は[証跡の provider](evidence.md#アーティファクトの来歴provider)を参照してください。

## 環境管理（simctl）

実装: `bajutsu/common/backend_cli/simctl.py`。コマンドビルダは純関数（単体テスト済み）で、実行は注入可能な `RunFn` 経由です。

| メソッド | コマンド | 備考 |
|---|---|---|
| `erase()` | `simctl erase <udid>` | クリーン環境 |
| `boot()` | `simctl boot <udid>` | 既に boot 済みなら冪等（エラーを握りつぶす） |
| `launch(bundle, args, env)` | `simctl launch --terminate-running-process <udid> <bundle> <args>` | env は `SIMCTL_CHILD_*` で注入 |
| `terminate(bundle)` | `simctl terminate <udid> <bundle>` | 未起動でも無視 |
| `openurl(url)` | `simctl openurl <udid> <url>` | deeplink |
| `screenshot(path)` | `simctl io <udid> screenshot <path>` | — |

> **すべての呼び出しに期限があります**（[BE-0363](../../roadmaps/BE-0363-simctl-subprocess-timeout/BE-0363-simctl-subprocess-timeout-ja.md)）:
> 共有のランナーは、一回きりの `simctl` サブプロセスすべてに期限を渡します。
> 値はコマンド自身から選ばれます。所要時間を simctl ではなくデバイスやアプリが決めるコマンド（`bootstatus`、`boot`、`erase`、`install`、`uninstall`、`privacy`、`shutdown`、`terminate`）には長い側を、それ以外には短い側を当てます。
> クリップボードを読む `pbpaste` には、さらに短い期限を当てます。書き込み側の `pbcopy` と同じく、simctl が一時的に返す exit 60 では読み直します。
>
> 返ってこない呼び出しは、CoreSimulator が固まったときに観測される症状です。
> この呼び出しは、CI がジョブ全体を原因不明のまま打ち切るまでハングするのではなく、超過した期限とコマンドを名前で示す `simctl.DeviceTimeout` を送出します。
> `DeviceTimeout` は `DeviceError` の派生なので、デバイス障害を変換している既存のハンドラは変更なしで動きます。
>
> `DeviceTimeout` は、プラットフォーム中立な `device_errors.DeviceTimeout` も継承します
> （[BE-0374](../../roadmaps/BE-0374-device-timeout-crash-retry-policy/BE-0374-device-timeout-crash-retry-policy-ja.md)）。
> 置き換えではなく 2 つ目の基底として足します。
> そのため、バックエンドに依存しない run パイプラインは、捕まえる例外に名前を付けるためだけに iOS バックエンドのモジュールを読み込むことなく、固まったホストに対処できます。
> そこへ再試行する代わりにシナリオを失敗させる、という対処です。
> adb 側はまだどのコマンドにも期限を渡していないため、この基底の下に置くタイムアウト型を持ちません。adb の呼び出しに期限を与えるのは別項目の仕事です。
>
> どこで受け止めるかは、呼び出し側で異なります。
> ベストエフォートのプローブ（`device_booted`、`device_available`、`device_catalog` など）は、文書化されたフォールバックへ畳み込んだうえでログに残します。復旧ラダーは、観測結果で判断し続けられます。
> それ以外の呼び出しは送出します。冪等な `shutdown` / `boot` / `uninstall` / `terminate` も同様です。これらが握りつぶすのは失敗した呼び出しであって、ハングした呼び出しではありません。

> **launch env の注入**: アプリへ渡す env 変数は、親プロセスに `SIMCTL_CHILD_<NAME>` として設定すると、子（アプリ）に `<NAME>` で渡ります。
> `child_env()` がこの変換を行います。showcase アプリの `SHOWCASE_UITEST` 等の launch hook は、この仕組みを使います（[showcase](showcase.md#起動環境フック)）。

`video` / `deviceLog` の区間録りも `simctl io recordVideo` / `simctl spawn log stream` を使いますが、これらは証跡サブシステム側（`evidence/intervals.py`）に置かれています（[evidence](evidence.md#区間証跡video--devicelog--apptrace)）。
