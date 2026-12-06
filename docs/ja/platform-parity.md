[English](../platform-parity.md) · **日本語**

# iOS と Android のドライバの機能差

Bajutsu は、プラットフォームごとに別の[バックエンド](glossary.md#driver-backend-actuator-platform)で動きます。
iOS は `xcuitest` で、Android は `adb` で動きます。2つのバックエンドが対応する機能には違いがあります。
このページは、2つのバックエンドの差をすべて挙げます。差はそれぞれ、今後埋める予定の不足か、
そのプラットフォームに不要な機能のどちらかです。ページには、どちらにあたるかも記録します。
このページは、不足を埋める作業の一覧として使います。

1つ目の表は、テストで正しさを保ちます。テストは、表の印を各ドライバが宣言する能力と突き合わせます。
そのため、このページを書き換えずに不足が増えたり埋まったりすることはありません。

## 3つの表が扱う範囲

**能力**（capability）は、バックエンドが `Driver.capabilities()` で宣言する名前付きの機能です。
たとえば `multiTouch` や `handleNotificationBanner` があります。実行前の事前チェック（preflight）は、
デバイスを確保する前に走ります。ここで止まるのは、ゲート対象の構文を、その能力を持たないバックエンドで使うシナリオです。
すべての能力がゲート対象ではありません。`conditionWait`、`network`、`semanticTap`、`webView`、区間の証跡の能力は、
コアが別の手段で満たすので、意図的にゲートしていません。
能力の一覧とそれぞれの意味は、[ドライバ](drivers.md#能力capability)に載っています。

3つの表は、差の種類で分かれています。

- **能力の対応表**：バックエンドごとに印を1つ付けた、すべての能力の一覧。テストで検証する対象
- **起動時の設定**：アプリの起動前に実行が整える設定の一覧。これもテストで検証する対象
- **振る舞いの差**：どの能力の名前にも表れない差の一覧。両方のバックエンドで宣言済みでも、
  片方だけ振る舞いの異なる機能が対象。人が手で保守する表

iOS の列は iOS シミュレータを、Android の列は Android エミュレータを指します。
iOS の実機では、`simctl` が提供する能力がなくなります。この絞り込みは
[iOS を実機とデバイスクラウドで動かす](ios-device-cloud.md)で説明しています。

## 印の読み方

能力の対応表の各セルには、次の4つの印のどれか1つだけを書きます。詳しい説明は備考の列に書きます。

| 印 | 意味 |
|---|---|
| ✅ | バックエンドがその能力を宣言しています。 |
| gap | まだ宣言していませんが、プラットフォームとしては対応できます。備考に実現の方法を書きます。 |
| n/a | そのバックエンドには不要か、プラットフォームとして提供できません。備考に理由を書きます。 |
| per-run | 静的には宣言していませんが、アプリ側の準備があれば実行ごとに付与されます。 |

## 能力の対応表

<!-- parity-table -->
| 能力 | iOS | Android | 備考 |
|---|---|---|---|
| `query` | ✅ | ✅ | |
| `elements` | ✅ | ✅ | |
| `screenshot` | ✅ | ✅ | |
| `semanticTap` | ✅ | gap | adb は、ホスト側の問い合わせで特定した要素の枠の中心をタップします。デバイス上のステップ実行器（[BE-0410](../../roadmaps/BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md)）が実現の道筋です。 |
| `conditionWait` | ✅ | gap | adb は、Bajutsu を動かすマシンから要素ツリーを繰り返し読んで待ちます。BE-0410 で待ちをデバイス側へ移します。 |
| `network` | n/a | n/a | この能力は、プロセス内でのネイティブな通信観測を指し、web バックエンドだけが持ちます。モバイルの2つのバックエンドは、アプリ側のコレクタで `request` アサーションに答えます。 |
| `video` | ✅ | ✅ | |
| `deviceLog` | ✅ | ✅ | |
| `appTrace` | ✅ | ✅ | iOS はアプリの `os_log` を取り込みます。Android は `logcat` からアプリ自身のログ行をタグで絞って読みます（[BE-0478](../../roadmaps/BE-0478-android-device-control-parity/BE-0478-android-device-control-parity-ja.md)）。 |
| `multiTouch` | ✅ | ✅ | Android は常駐 UI Automator サーバーで 2 本の指を注入します。サーバーがないときは、root 化した端末が必要です。 |
| `textSelection` | ✅ | ✅ | Android 12 以降が必要です。振る舞いの差の表を参照してください。 |
| `pressKey.Enter` | ✅ | ✅ |  |
| `pressKey.Escape` | gap | ✅ | Simulator での計測で、このキーはアプリに何の変化も起こしませんでした（[BE-0527](../../roadmaps/BE-0527-press-key-step/BE-0527-press-key-step-ja.md)）。振る舞いの差の表を参照してください。 |
| `pressKey.Tab` | gap | ✅ | Simulator での計測で、このキーはアプリに何の変化も起こしませんでした（[BE-0527](../../roadmaps/BE-0527-press-key-step/BE-0527-press-key-step-ja.md)）。振る舞いの差の表を参照してください。 |
| `pressKey.Space` | ✅ | ✅ |  |
| `pressKey.Backspace` | ✅ | ✅ |  |
| `pressKey.Delete` | gap | ✅ | Simulator での計測で、このキーはアプリに何の変化も起こしませんでした（[BE-0527](../../roadmaps/BE-0527-press-key-step/BE-0527-press-key-step-ja.md)）。振る舞いの差の表を参照してください。 |
| `pressKey.ArrowUp` | gap | ✅ | Simulator での計測で、このキーはアプリに何の変化も起こしませんでした（[BE-0527](../../roadmaps/BE-0527-press-key-step/BE-0527-press-key-step-ja.md)）。振る舞いの差の表を参照してください。 |
| `pressKey.ArrowDown` | gap | ✅ | Simulator での計測で、このキーはアプリに何の変化も起こしませんでした（[BE-0527](../../roadmaps/BE-0527-press-key-step/BE-0527-press-key-step-ja.md)）。振る舞いの差の表を参照してください。 |
| `pressKey.ArrowLeft` | gap | ✅ | Simulator での計測で、このキーはアプリに何の変化も起こしませんでした（[BE-0527](../../roadmaps/BE-0527-press-key-step/BE-0527-press-key-step-ja.md)）。振る舞いの差の表を参照してください。 |
| `pressKey.ArrowRight` | gap | ✅ | Simulator での計測で、このキーはアプリに何の変化も起こしませんでした（[BE-0527](../../roadmaps/BE-0527-press-key-step/BE-0527-press-key-step-ja.md)）。振る舞いの差の表を参照してください。 |
| `pressKey.Home` | gap | ✅ | Simulator での計測で、このキーはアプリに何の変化も起こしませんでした（[BE-0527](../../roadmaps/BE-0527-press-key-step/BE-0527-press-key-step-ja.md)）。振る舞いの差の表を参照してください。 |
| `pressKey.End` | gap | ✅ | Simulator での計測で、このキーはアプリに何の変化も起こしませんでした（[BE-0527](../../roadmaps/BE-0527-press-key-step/BE-0527-press-key-step-ja.md)）。振る舞いの差の表を参照してください。 |
| `pressKey.PageUp` | gap | ✅ | Simulator での計測で、このキーはアプリに何の変化も起こしませんでした（[BE-0527](../../roadmaps/BE-0527-press-key-step/BE-0527-press-key-step-ja.md)）。振る舞いの差の表を参照してください。 |
| `pressKey.PageDown` | gap | ✅ | Simulator での計測で、このキーはアプリに何の変化も起こしませんでした（[BE-0527](../../roadmaps/BE-0527-press-key-step/BE-0527-press-key-step-ja.md)）。振る舞いの差の表を参照してください。 |
| `webView` | per-run | per-run | iOS では、アプリが BajutsuKit の WebView ブリッジを組み込んでいるときに付与されます。Android では、デバッグ可能なビルドが `Bajutsu.enableWebViewDebugging` を呼んでいるときに付与されます。run はそのページに Chrome DevTools Protocol で到達します（[BE-0482](../../roadmaps/BE-0482-android-webview-cdp/BE-0482-android-webview-cdp-ja.md)）。振る舞いの表も参照してください。 |
| `selectOption` | n/a | n/a | web ページの `<select>` 要素を設定する能力で、web バックエンドだけが持ちます。 |
| `chooseFiles` | n/a | n/a | OS のファイルダイアログを開かずに、web ページのファイル入力へファイルを設定する能力です（[BE-0535](../../roadmaps/BE-0535-file-upload-http-web/BE-0535-file-upload-http-web-ja.md)）。ファイル入力は web の要素なので、web バックエンドだけが持ちます。 |
| `urlNavigation` | n/a | n/a | シナリオの途中でブラウザに web アドレスを開かせる能力です。モバイルの2つのバックエンドは、代わりに `openUrl` でシナリオの任意の時点に Uniform Resource Locator（URL） を OS へ渡します。 |
| `viewportResize` | n/a | n/a | `setViewport` でシナリオの途中にブラウザのページのサイズを変える能力です。端末やエミュレータの画面のサイズは固定なので、モバイルの2つのバックエンドには相当する能力がありません。 |
| `openUrl` | ✅ | ✅ | その時点でシナリオが操作しているアプリに向けて、URL を OS へ渡す能力です（[BE-0487](../../roadmaps/BE-0487-mobile-open-url-step/BE-0487-mobile-open-url-step-ja.md)）。iOS は 16.4 以降が必要です。web バックエンドは代わりに `navigate` でページを開きます。 |
| `elementAttribute` | n/a | n/a | web ページの要素の属性を読む能力で、web バックエンドだけが持ちます。 |
| `cssSelector` | n/a | n/a | web ページに対して Cascading Style Sheets (CSS) のセレクタを解決する能力で、web バックエンドだけが持ちます（BE-0525）。 |
| `fullPageScreenshot` | n/a | n/a | 全ページの `visual` アサーションのために、スクロールできる web ページ全体を取得する能力です（[BE-0536](../../roadmaps/BE-0536-web-full-page-visual/BE-0536-web-full-page-visual-ja.md)）。ネイティブアプリには、この意味でスクロールできるページがありません。 |
| `handleSystemAlert` | ✅ | n/a | Android のシステムダイアログは取得した要素ツリーに現れるので、通常の `tap` で操作できます。 |
| `resolveAlerts` | ✅ | n/a | `handleSystemAlert` と同じ理由です。 |
| `pickerWheel` | ✅ | ✅ | 常駐サーバーが Android の `NumberPicker` を 1 行ずつ回します。スピナー表示の `DatePicker` と `TimePicker` のホイールも含みます（BE-0480）。Jetpack Compose が自前で描くホイールは、Compose に標準のホイールがないため対象外です。 |
| `appContext` | ✅ | ✅ | Android は別のパッケージのランチャーアクティビティを `am start` で起動し、そのパッケージが resumed のアクティビティを持つまで待ちます。UI Automator は前面にあるアプリのウィンドウを読みます。 |
| `selectPhotos` | ✅ | ✅ | adb は Android 13 以降の写真選択画面のセルと追加ボタンを resource id で探すので、同じステップが両プラットフォームで動きます。iOS では、Apple Silicon のシミュレータで実行時にこの能力が外れます。 |
| `handleTipkitTip` | ✅ | n/a | TipKit は iOS のフレームワークです。 |
| `handleNotificationBanner` | ✅ | ✅ | Android は、ヘッドアップ通知を SystemUI 自身のウィンドウから読みます。常駐 UI Automator サーバーの読み取りは、アプリのツリーと並べてこのウィンドウも運びます（[BE-0496](../../roadmaps/BE-0496-android-heads-up-notification-dismiss/BE-0496-android-heads-up-notification-dismiss-ja.md)）。サーバーがない場合は `uiautomator dump` で読みます。`uiautomator dump` はアクティブなウィンドウしか見ないため、バナーのガードは働きません。 |
| `deviceGroup` | ✅ | ✅ | |
| `renderGrid` | ✅ | ✅ | 描画された画面を、デバイス側のサーバーが計算する輝度グリッドとして取得します。iOS は Simulator のみで、実機は未計測です。Android では常駐サーバーが必要です（[BE-0547](../../roadmaps/BE-0547-rendered-screen-settle-signal/BE-0547-rendered-screen-settle-signal-ja.md)）。 |
| `deviceControl.setLocation` | ✅ | ✅ | ローカルのエミュレータ以外では、Android のアプリに BajutsuAndroid ライブラリが要ります。振る舞いの差の表を参照してください。 |
| `deviceControl.clipboard` | ✅ | ✅ | Android ではアプリに BajutsuAndroid ライブラリが必要です。振る舞いの差の表を参照してください。 |
| `deviceControl.push` | ✅ | ✅ | Android のアプリに BajutsuAndroid ライブラリが要ります。振る舞いの差の表を参照してください。 |
| `deviceControl.clearKeychain` | ✅ | n/a | Android には iOS の Keychain にあたる仕組みがありません。アプリの Android Keystore の鍵は、クリーンな再インストールでデータと一緒に消えます。 |
| `deviceControl.background` | ✅ | ✅ | Android はホームキー（`KEYCODE_HOME`）を送ります（BE-0478）。アプリのプロセスは生きたままです。その後、アプリが前面のアクティビティでなくなるまで待ちます。 |
| `deviceControl.foreground` | ✅ | ✅ | |
| `deviceControl.statusBar` | ✅ | ✅ | Android は SystemUI のデモモードを使います（BE-0478）。ステップが指定しない項目はデモモードの固定値になります。`time` は `H:MM` か `HH:MM` の形だけを受け付けます。 |
| `deviceControl.permissions.location` | ✅ | ✅ | |
| `deviceControl.permissions.camera` | ✅ | ✅ | |
| `deviceControl.permissions.microphone` | ✅ | ✅ | |
| `deviceControl.permissions.contacts` | ✅ | ✅ | |
| `deviceControl.permissions.photos` | ✅ | ✅ | |
| `deviceControl.permissions.calendar` | ✅ | ✅ | |
| `deviceControl.permissions.notifications` | n/a | ✅ | iOS は通知の許可を、`simctl privacy` が編集するプライバシーのデータベースの外で管理しているので、このコマンドでは操作できません。代わりに `handleSystemAlert` ステップで許可ダイアログに答えます。 |

## 起動時の設定

**起動時の設定**は、アプリが起動する前にデバイスへ届く設定です。たとえば、クリーンな再インストールや、写真ライブラリへの画像の事前投入があります。
プラットフォームのルートが適用できる設定は、対応表 `settings_support.py` で管理しています。
ルートが適用できない設定を必要とする実行は、デバイスでの作業より前の段階で失敗します。
ターゲットは、理由を添えて設定を `runsOn.ignoredSettings` に挙げれば、その設定なしで実行を進められます。

権限の設定は能力の対応表で扱うので、この表には含めません。✅ は、ルートがその設定を適用することを表します。

<!-- settings-table -->
| 設定 | iOS | Android | 備考 |
|---|---|---|---|
| `erase` | ✅ | ✅ | Android にはデバイス全体を初期化する手段がありません。`erase` はアプリをアンインストールし、`pm clear` でデータを消します。 |
| `install` | ✅ | ✅ | |
| `seedPhotos` | ✅ | ✅ | Android では、共有ストレージにある Bajutsu 専用のディレクトリを空にしてから画像を置き、再スキャンします（[BE-0479](../../roadmaps/BE-0479-android-seed-photos/BE-0479-android-seed-photos-ja.md)）。 |
| `locale` | ✅ | ✅ | Android は `runsOn.android.locale` をアプリごとの言語設定として適用します。Android 13、すなわち Application Programming Interface（API）レベル 33 以降が対象です（BE-0478）。システムダイアログはエミュレーターの言語のままです。 |
| `launchEnv` | ✅ | ✅ | Android では、変数を intent の extra としてアプリに渡します。 |
| `launchArgs` | ✅ | n/a | `am start` は起動引数を受け取りません。アプリへ値を渡すには `launchEnv` を使います。 |
| `deeplink` | ✅ | ✅ | |

## 振る舞いの差

次の差は、ここまでの2つの表には表れません。どれも、両方のバックエンドが宣言している機能の内側にあるか、
2つの表が扱う範囲の外にあります。

| 振る舞い | iOS | Android | 現時点での影響 |
|---|---|---|---|
| 入力欄の文字 | 要素の `value` に文字が入ります。 | `value` にも文字が入ります（#2388）。ただし差が 2 つ残ります。`uiautomator dump` によるフォールバックのダンプには `hint` 属性がないので、空の入力欄のヒントを値として読みます。また、どのダンプにも `isShowingHintText` がないので、ヒントと同じ文字は値なしとして読みます。 | フォールバックの経路では、空の入力欄に対する `value` アサーションがヒントを読みます。ヒントと同じ文字が入った入力欄では、`clear` ステップが何もしません。詳しくは [drivers](drivers.md) を参照してください。 |
| `select` と `copy` | XCUITest は、フィールドに出した編集メニューの「Select All」項目をタップします。`copy` は、その項目に代わって現れる「Copy」項目をタップします。`paste` と同じく、ドライバーは UIKit のラベルをどの言語でも受け付けます。 | adb は `input keycombination` で Ctrl+A と Ctrl+C を送ります。Android 12 以降が必要です。Compose のフィールドは、選択が反映される前に届いたコピーを捨てます。そのため、常駐 UI Automator サーバーから端末の時計を読めるとき、`copy` は Ctrl+A の後のアクセシビリティイベントを待ってから Ctrl+C を送ります。 | iOS では Cmd+A と Cmd+C を使いません。iOS Simulator では、アプリ以外のプロセスが pasteboard に書き込むと（`setClipboard` で入れた場合など）、SpringBoard が再起動するまで両方とも効かなくなるためです（[BE-0493](../../roadmaps/BE-0493-ios-edit-menu-text-selection/BE-0493-ios-edit-menu-text-selection-ja.md)）。Android の end-to-end（E2E）レーンが、Compose と Views の両方でこの2つを実行します。コピーした文字列はクリップボードから読み戻して確かめます。 |
| `paste` | XCUITest は、フィールドの長押しで出る編集メニューの「Paste」項目をタップします。メニューはアプリのローカライズに従うので、ドライバーは UIKit の Paste ラベルをどの言語でも受け付けます。 | adb は `input keycombination` で Ctrl+V を送ります。Android 12 以降が必要です。 | iOS では Cmd+V を使いません。`setClipboard` で入れた内容のように、別のプロセスが書いたクリップボードを Cmd+V では貼り付けられないためです。Simulator のビルドによっては編集メニューからの貼り付けで同意ダイアログが出るので、`paste` のシステムアラートの指定で応答します。iOS のレーンは `paste.yaml` を `text_editing.yaml` より前に実行します。`paste.yaml` の `setClipboard` のあとでも `select` と `copy` が動くことを、これで確かめます。 |
| `press` | ランナーが、キーに対応する `XCUIKeyboardKey` をアプリへ入力します。標準のキーボード設定の Simulator でアプリに届いたのは、`Enter`、`Space`、`Backspace` だけでした。カーソル移動のキー、`Delete`、`Tab` は届いても何も変えず、`Escape` はシートの上でキーボードのフォーカスを見つけられませんでした。実機はキーを 1 つも宣言しません。 | adb は `input keyevent` でキーコードを送ります。14 個すべてに対応します。 | バックエンドが宣言しないキーは preflight が拒否するので、iOS のシナリオでは `Escape` や矢印キーを押せません。ハードウェアキーボードを接続すると端末全体で画面のキーボードが隠れるため、Bajutsu は Simulator のこの設定を変えません（[BE-0527](../../roadmaps/BE-0527-press-key-step/BE-0527-press-key-step-ja.md)）。 |
| `setLocation` | シミュレータ上で `simctl` が設定します。 | ローカルのエミュレータではコンソールが設定します。それ以外では、adb が mock location の app-op を許可したあと、アプリ内のレシーバが `gps` と `network` の provider を mock します（[BE-0481](../../roadmaps/BE-0481-android-device-set-location/BE-0481-android-device-set-location-ja.md)）。 | iOS はまだ実機で位置を設定できず、[BE-0475](../../roadmaps/BE-0475-ios-runner-set-location/BE-0475-ios-runner-set-location-ja.md) が扱います。Android の実機では、BajutsuAndroid を組み込んでいないアプリはこのステップで失敗します。 |
| `web:` ブロック | ブリッジが `within` の最初の id で `WKWebView` を探します。タップはスクリプトによるクリックです。 | `within` が解決したフレームを矩形に含むページを、run が選びます。タップは信頼されたタッチで、ページにクリックが届いた時点で終わります。 | 同じ `web:` ブロックが両方で動きます。Android では、重なり合う 2 つの WebView はあいまいとしてステップを失敗させます。リリースビルドはデバッグ用ソケットを開きません。[シナリオ](scenarios.md#webwebview-の-dom-コンテキストに入る)を参照してください。 |
| `push` | `simctl push` が Apple Push Notification service（APNs）のペイロードを届けます。 | bajutsu がペイロードをタイトル、本文、データのマップに変換します。そのあとアプリ内のレシーバが、アプリのハンドラを呼ぶか、ローカル通知を出します（[BE-0498](../../roadmaps/BE-0498-android-push-notification/BE-0498-android-push-notification-ja.md)）。 | Android では、アプリが起動していて、BajutsuAndroid をリンクしている必要があります。ハンドラのない経路には `notifications` の許可が要ります。API 34 のエミュレータでは、`background` ステップのあとのプッシュも遅れずに届きました。 |
| クリップボードのステップ | `simctl` がペーストボードを読み書きします。 | アプリ内の受信部が処理します。アプリが BajutsuAndroid をリンクしている必要があります。Android 10 以降は、フォーカスを持つアプリしかクリップボードを読めません。 | BajutsuAndroid のないアプリでは、クリップボードのステップはすべて失敗します。アプリがバックグラウンドにあるときの読み取りも失敗します。 |

## テストによる表の検証

`tests/test_platform_parity.py` は、`parity-table` の目印より後の行を読みます。
読む対象は、このページと英語版のページです。`make check` のたびに、次の4点を確かめます。

- 行が、能力の名前を過不足なくすべて挙げていること
- セルが ✅ になるのは、バックエンドの `CAPABILITIES` 定数がその能力を含むときだけであること
- ✅ 以外の印には、必ず備考が付いていること
- 英語版と日本語版で、印が一致していること

バックエンドが新しい能力を宣言するように変わると、セルを ✅ に直すまでテストは失敗します。
逆向きも同じです。能力の名前を新しく足したときは、行を足すまでテストは通りません。

`settings-table` の目印より後の行も、同じ方法で検証します。照合先は、設定の対応表にある `ios-simulator` と `android-emulator` のルートです。
ルートが設定を適用するか、すでに満たしているときに、セルは ✅ になります。
設定の名前を新しく足したときは、行を足す必要があります。ルートが新しく設定を適用するようになったときは、セルを ✅ に直す必要があります。

同じテストで、[ドライバ](drivers.md#能力capability)のページにある4つのバックエンドの能力表も検証します。
この表にも、すべての能力の行が必要です。✅ の印は、`xcuitest`、`adb`、`playwright`、`fake` の宣言と一致しなければなりません。
