[English](BE-0585-simulator-orientation-step.md) · **日本語**

# BE-0585 — setOrientation ステップでシミュレータとエミュレータを回転させる

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0585](BE-0585-simulator-orientation-step-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0585%22) |
| 実装 PR | [#2960](https://github.com/bajutsu-e2e/bajutsu/pull/2960), [#2961](https://github.com/bajutsu-e2e/bajutsu/pull/2961) |
| トピック | プラットフォーム対応 |
| 関連 | [BE-0582](../BE-0582-iphone-duo-posture-step/BE-0582-iphone-duo-posture-step-ja.md), [BE-0567](../BE-0567-maestro-flow-run/BE-0567-maestro-flow-run-ja.md) |
<!-- /BE-METADATA -->

## はじめに

`setOrientation` ステップを追加します。iOS Simulator と Android Emulator を 4 つの向きのいずれかに
回転させ、シナリオがアプリの横向きレイアウトを検証できるようにします。

```yaml
- setOrientation: landscapeLeft   # portrait | portraitUpsideDown | landscapeLeft | landscapeRight
- wait: { for: { id: sidebar }, timeout: 5 }
- setOrientation: portrait
```

ステップは、アプリの画面がデバイスの向きに追従すると成功します。追従しなければ失敗します。
また、どのシナリオも `portrait` の状態で始まります。

次の項目は対象外です。

- **Web**：ブラウザには回転させるデバイスがありません。preflight がステップを拒否します。
- **実機**：`ios-device` と `android-device` は preflight でステップを拒否します。
- **画面が固定されていることの検証**：固定された画面ではステップが失敗するため、この期待は書けません。
- **録画の向きの補正**：録画は、各プラットフォームの録画機能が出力する向きのまま保存します。

## 動機

現在のシナリオはデバイスを回転できないため、横向きレイアウトはどの実行でも検査されません。
確認するには、人がシミュレータを手で回して目視することになります。
[BE-0582](../BE-0582-iphone-duo-posture-step/BE-0582-iphone-duo-posture-step-ja.md) は折りたたみシミュレータの姿勢指定を追加し、回転は後続の項目に残しました。
[BE-0567](../BE-0567-maestro-flow-run/BE-0567-maestro-flow-run-ja.md) の Maestro 実行も、`setOrientation` を使うフローを未対応として報告します。

実現後の成果は次の形で確認できます。シナリオが `landscapeLeft` を指定し、横向きレイアウトにしかない
要素を待つと、両プラットフォームで成功します。縦固定のアプリで同じシナリオを実行すると、
`setOrientation` ステップで失敗します。

## 詳細設計

作業は重複のない 8 つの単位に分かれます。後続の単位が頼る判定材料を確定させるため、単位 1 を最初に
実施します。

### ステップの意味

値はデバイスの向きを表し、意味は `XCUIDevice` に合わせます。`landscapeLeft` はホームインジケータが
右に来る向きです。Android の回転番号は、デバイス本来の向きを起点に数えます。本来の向きは、
スマートフォンでは縦、多くのタブレットでは横です。そのため Android の実装は本来の画面サイズを読み、
そこから番号を導きます。

### 単位 1：Mac での実測

iPhone、iPad、iPhone Duo の各シミュレータと、スマートフォンおよびタブレットのエミュレータで次を測り、
結果を *進捗* に記録します。

- 対応する各 iOS ランタイムで、`XCUIDevice.shared.orientation` がアプリを回転させるかどうか。
  [BE-0582](../BE-0582-iphone-duo-posture-step/BE-0582-iphone-duo-posture-step-ja.md) の実測では、iOS 27.2 の iPhone Duo では成功扱いのまま何も変わらず、
  iOS 27.3 では動作しました。
- iOS で 4 つの向きを区別できる情報。ウィンドウの縦横比は縦と横を区別できますが、半回転は区別できません。
- 4 つの値それぞれに対応する Android の回転番号。
- 回転後のスクリーンショットと録画の向き。

完了条件は、各結果がログに記載されていることです。

### 単位 2：ステップ、capability、preflight

シナリオモデルの `setPosture` の隣に、スカラー値の `setOrientation` ステップを追加します。
capability トークン `deviceControl.orientation` と、preflight の表の行も追加します。
このトークンを持つのは `ios-simulator` と `android-emulator` の経路です。`ios-device`、
`ios-managed-simulator`、`ios-live`、`android-device`、`web` は持ちません。managed simulator は、
ホストでの手動実行で確認できた device-control capability だけを宣言します。

このトークンは `DEVICE_CONTROL_ALL` に含めないため、3 つの経路で名前を指定して除きます。
`ios-device` と `ios-managed-simulator` は XCUITest の集合から派生します。2 つの Android 経路は
現在同じ集合を共有するので、`android-device` が 3 つ目です。`DeviceControl` プロトコルには `set_orientation` と
`get_orientation` を追加します。

完了条件は、次の 2 点をユニットテストで示すことです。未知の値は読み込み時に失敗します。対象外の経路は
デバイスを操作する前にステップを拒否します。

### 単位 3：iOS

Runner の `openapi.yaml` に `/orientation` の経路を追加します。`POST` が向きを設定し、`GET` が読み取り
ます。XCUITest のドライバと環境は呼び出しを中継します。古い Runner は `unknown endpoint` を返し、
ドライバは `/posture` と同じく再ビルドを促します。

Runner はアプリのフレームを初回の読み取りでキャッシュします
（`BajutsuKit/Runner/Sources/XcuitestElementProvider.swift`）。回転すると幅と高さが入れ替わるため、
この経路でキャッシュを破棄します。破棄しないと、ヒットテストとスクロールが古い画面サイズを使います。
また `XcuitestDriver.viewport()` は `/screen` の結果を保持し続けるので、ステップはこの
キャッシュも破棄します。破棄しないと、スクロールと画面内判定が縦向きのサイズを使い続けます。

完了条件は、シミュレータで回転後の画面サイズが横長になり、右端付近の要素をタップできることです。

### 単位 4：Android

`settings put system accelerometer_rotation 0` で自動回転を切ってから、`user_rotation` を設定します。
適用された回転は window manager から読み戻します。

adb ドライバは `wm size` を viewport としてキャッシュし、実行中は変わらないものとして扱います。
`wm size` が返すのは本来の向きのサイズなので、回転中の viewport は幅と高さを入れ替える必要があります。

完了条件は、次の 3 点をユニットテストで固定することです。発行するコマンド、2 種類の本来の向きでの番号の
対応、回転後の viewport です。

### 単位 5：完了待ちと初期化

向きを設定した後、ステップは固定の待ち時間を使わず、タイムアウト付きで次の条件を待ちます。

1. デバイスから、指定した向きが読み戻せる。
2. アプリの画面がその向きと一致する（判定には単位 1 の情報を使う）。
3. 要素の読み取りが 2 回続けて一致する。

タイムアウトするとステップは失敗し、最後に読み取った状態を示します。単位 1 で半回転を区別する情報が
iOS に見つからない場合があります。その場合、iOS の `portraitUpsideDown` と、左右の横向き同士の切り替えは
条件 1 と 3 だけを確認し、その旨をステップのドキュメントに記載します。

各シナリオがアプリを起動する前に、runner は capability を持つ経路を `portrait` にします。
ただし `/orientation` 経路を持たないビルドの iOS Runner では、この初期化を省きます。ここで失敗
させると、回転を使わないシナリオも含めて iOS の全シナリオが止まるためです。`setOrientation`
ステップは、この場合も再ビルドを促して失敗します。

この初期化が確認するのはデバイスの向きだけで、アプリの画面は確認しません。そのため横向き専用の
アプリも起動できます。初期化の後、エミュレータの自動回転は切れたままになります。

完了条件は、記録用の `DeviceControl` テストダブルで次を確認することです。成功、条件ごとのタイムアウト、
横向きのまま失敗したシナリオの次の初期化です。古い Runner で初期化を省くことも確認します。

### 単位 6：codegen

XCUITest の出力は `XCUIDevice.shared.orientation` へ代入します。UI Automator の出力は、対応する
freeze 定数を渡して `uiAutomation.setRotation` を呼びます。完了条件は、両方の出力で 4 つの値を
codegen のテストが固定していることです。

### 単位 7：Maestro

変換器は `PORTRAIT`、`UPSIDE_DOWN`、`LANDSCAPE_LEFT`、`LANDSCAPE_RIGHT` を 4 つの値に対応させます。
左右の名前が同じ向きを指すことは、単位 1 の実測で確認します。完了条件は、変換器のテストが通り、
フローが `setOrientation` を未対応と報告しなくなることです。

### 単位 8：サンプルアプリとドキュメント

showcase の iOS アプリは縦向きしか許可していないため、横向きを追加します。
シナリオ `demos/showcase/scenarios/orientation.yaml` も追加します。

ステップの説明は
`docs/reference/scenario/steps-app-device.md` に書きます。
プラットフォーム固有の事項は `docs/internals/drivers.md` に書き、`make docs-reference` を実行します。

完了条件は、新しいシナリオが
iOS Simulator と Android Emulator の両方で成功し、`make check` が通ることです。

## 検討した代替案

| 案 | 採らなかった理由 |
|---|---|
| `portrait` と `landscape` の 2 値 | センサーハウジングが左右どちらにあるかの確認には、横向きの 2 値が要ります。Maestro のフローも 4 値を使います。 |
| デバイスの向きが変われば成功とする | 縦のままの画面が、横向きの検証として気付かれずに通ります。 |
| 固定された画面を許容するオプション | 必要とするシナリオがまだありません。スカラー形式を壊さずに後から追加できます。 |
| 回転したシナリオの終了時に戻す | プロセスが強制終了されると戻らず、次の実行が横向きで始まります。 |
| エミュレータコンソールの `rotate` | 現在の状態からの相対回転なので、結果が直前までの操作に依存します。 |
| viewport の入れ替えによる Web 対応 | 変わるのはサイズだけで、`setViewport` 相当の操作で足ります。デバイスの回転は発生しません。 |

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 単位 1：Mac での実測
- [x] 単位 2：ステップ、capability、preflight
- [x] 単位 3：iOS
- [x] 単位 4：Android
- [x] 単位 5：完了待ちと初期化
- [x] 単位 6：codegen
- [x] 単位 7：Maestro
- [x] 単位 8：サンプルアプリとドキュメント

ログ：

- [#2960](https://github.com/bajutsu-e2e/bajutsu/pull/2960) で iOS 側を実装しました。対象は単位 3 と単位 7、および単位 1、2、5、6、8 の iOS 分です。
  `android-emulator` はまだ capability を宣言しないので、Android ではステップを preflight が
  拒否します。UI Automator の出力、Android の初期化、Android の実測と実行は残っています。
- 単位 1 の iOS の実測結果です（Xcode 27.2）。
  - iOS 27.3 の iPhone 17、iPad Pro 11 インチ、iPhone Duo（閉じた状態と開いた状態）では、
    `XCUIDevice.shared.orientation` でアプリが回転しました。iOS 27.2 の iPhone Duo では、
    端末の読み戻し値だけが変わってアプリは動かないため、ステップは失敗します。
  - 縦向きと横向きは、ウィンドウの縦横比で区別できます。ただし iPhone Duo の内側の画面は、
    縦向きでも横長です。折りたたみ端末では、縦横比が入れ替わったかどうかで判定します。
  - 半回転を示す画面上の手がかりはありません。iPhone の UI は元のまま変わらず、iPad の UI は
    縦向きになります。
  - 横向きのアプリを `app.screenshot()` で撮ると、黒い背景に画面の一部だけが残ります。Runner は
    横向きのアプリを画面全体から撮ります。録画は縦向きの枠のままです。
- コールドスタートは Runner 自身がアプリを起動するため、起動前の `portrait` への初期化も
  Runner が受け持ちます。ウォーム再開ではホストが初期化します。
- [#2961](https://github.com/bajutsu-e2e/bajutsu/pull/2961) で Android 側を実装し、単位 1、2、4、5、6、8 が完了しました。
  `android-emulator` は capability を宣言し、`android-device` は宣言しません。UI Automator の出力は
  対応する回転に固定します。各シナリオがアプリを起動する前に、環境は縦向きの回転を指定し、
  ウィンドウマネージャがその値を保持するまで待ちます。Compose 版のショーケースアプリには
  `layout.landscape` を追加し、Compose の E2E レーンで `orientation.yaml` を実行します。
- 単位 1 の Android の実測結果です（Pixel 9 と Medium Tablet のエミュレータ、API 35）。
  - `wm size` はどの回転でも自然な向きの寸法を返します。`dumpsys window displays` は、
    自然な向きの寸法を `init=`、アプリの領域を `app=`、実際に適用された回転を
    `mCurrentRotation`、指定された回転を `mUserRotation` として出力します。
  - スマートフォンでは、回転 1 のとき 3 ボタンのナビゲーションバーが右側に来ます。したがって
    `landscapeLeft` は 1、`portraitUpsideDown` は 2、`landscapeRight` は 3 です。タブレットは
    自然な向きが横向き（2560x1600）で、ウィンドウマネージャは縦向きに 270、逆さまに 90、
    横向きに 0、逆の横向きに 180 を割り当てます。実装の対応表はこれと一致します。
  - アプリは半回転を含む 4 つの回転すべてに追従しました。一方、縦向きに固定されたランチャーが
    前面にあるときは、`mUserRotation` が変わっても適用される回転は 0 のままでした。そのため
    ステップは適用された回転で判定し、初期化は指定した回転で判定します。
  - `screencap` は回転後の画面を正立した向き（2424x1080）で撮ります。`screenrecord` は開始時の
    縦向きの枠を保ち、回転後の内容を余白付きで縮小して収めます。
  - `orientation.yaml` は両方のエミュレータで成功しました。1 回の回転にかかった時間は、
    resident チャネルで 1.4〜2.2 秒、`uiautomator dump` の経路で約 6.7 秒でした。

## 参考

- [BE-0582](../BE-0582-iphone-duo-posture-step/BE-0582-iphone-duo-posture-step-ja.md)：折りたたみシミュレータの姿勢指定と、iPhone Duo での回転の実測。
- [BE-0567](../BE-0567-maestro-flow-run/BE-0567-maestro-flow-run-ja.md)：Maestro フローの実行。
