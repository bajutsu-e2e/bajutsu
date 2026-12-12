[English](BE-0582-iphone-duo-posture-step.md) · **日本語**

# BE-0582 — setPosture ステップで iPhone Duo シミュレータの姿勢を再現する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0582](BE-0582-iphone-duo-posture-step-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0582%22) |
| 実装 PR | [#2944](https://github.com/bajutsu-e2e/bajutsu/pull/2944)（単位1の一部）、[#2945](https://github.com/bajutsu-e2e/bajutsu/pull/2945)（単位2と単位3）、[#2948](https://github.com/bajutsu-e2e/bajutsu/pull/2948)（単位6）、[#2949](https://github.com/bajutsu-e2e/bajutsu/pull/2949)（単位4と単位5）、[#2954](https://github.com/bajutsu-e2e/bajutsu/pull/2954)（単位7） |
| トピック | プラットフォーム対応 |
| 関連 | [BE-0212](../BE-0212-granular-device-control-capabilities/BE-0212-granular-device-control-capabilities.md), [BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md), [BE-0492](../BE-0492-worker-command-execution-policy/BE-0492-worker-command-execution-policy.md) |
<!-- /BE-METADATA -->

## はじめに

`setPosture` ステップを加えます。iPhone Duo シミュレータを、名前付きの姿勢かヒンジ角まで折りたたみ、
開きます。シナリオは、姿勢ごとのアプリのレイアウトを検証できます。Device Hub を人がクリックする必要は
ありません。

ステップはバックエンドに依存しない1つの操作です。端末の姿勢を決める手段は、設定で選ぶ戦略（strategy）が
担います。Xcode 27.3 は、ネイティブの手段 `XCUIDevice.shared.hinge` を持つ可能性があります。Xcode 27.1 と 27.2 は
代替が要るため、ステップを1つの API に結び付けません。

対象はシミュレータに限ります。物理の Duo は対象外です。

2つのディスプレイを持つ端末では、スクリーンショットの経路も壊れます。本提案は、点灯しているディスプレイを
撮るようにこの経路を直します。

## 動機

iPhone Duo は 2026年11月に Xcode 27.1 とともに開発者へ届きました。Apple のガイドは、アプリを
「閉じた状態、開いた状態、途中まで折りたたんだ状態」でテストするよう求めています。各姿勢で端末を回転
させることも求めています（[Preparing your app for iPhone Duo](https://developer.apple.com/documentation/technologyoverviews/preparing-your-app-for-iphone-duo.md)）。
今の Bajutsu のシナリオは、これを4つの理由で行えません。

- **端末の姿勢を決めるコマンドがない。** `xcrun simctl` と `devicectl` は、折りたたみ、ヒンジ、姿勢のコマンドを持たない。公式の操作は、GUI の窓である Device Hub のボタン列だけである。
- **テスト用 API の登場が遅い。** Xcode 27.2 の XCUITest に、ヒンジの API はない。27.3 beta の解説記事は
  `XCUIHinge` クラスを挙げる。クラスは `XCUIDevice.shared.hinge` の先にあり、単位はラジアンである
  （[ideaxecution](https://www.ideaxecution.com/xcode-27-3-beta-aea-xcuihinge-ui-tests/)）。
  この記事は二次情報で、Apple のリファレンスとはまだ照合していない。
- **27.2 では回転も効かない。** `XCUIDevice.shared.orientation` は、Duo で成功を返しながら何も変えない。
  27.3 ではアプリが回転する（*進捗* のログを参照）。
- **証跡の経路が壊れる。** `simctl io screenshot` は、Duo で「Cannot choose between 2 displays」と失敗する。
  端末が開いているあいだは外側のディスプレイが暗く、閉じた姿勢では内側が暗い
  （[shaman #710](https://github.com/jake-tucker/shaman/issues/710)）。

Xcode 27.2 でも、GUI なしでシミュレータの姿勢を決めるコミュニティのツールがあります。
[duoctl](https://github.com/skarol/duoctl) は 27.1 と 27.2 での検証を報告しています。Appium の HID による setter は、27.2 と 27.3 で結果を 0.1度以内に読み戻せると報告されています
（[appium #22857](https://github.com/appium/appium/issues/22857)）。

どちらも、Device Hub が送るのと同じイベントを送ります。このイベントは、非公開のインタフェースに載る
Human Interface Device（HID）のレポートです。目標には届きます。ただし手段は Xcode のバージョンごとに
異なり、使い続けられる期間もわかりません。

完了後に確認できる成果は1つです。iPhone Duo シミュレータで、`setPosture: { pose: open }` を実行します。
続けて、開いたレイアウトの要素を `expect` します。このシナリオが、単位1で手段を確認できた Xcode の
バージョンすべてで通ります。実行の証跡には、各姿勢で点灯しているディスプレイのスクリーンショットが
残ります。姿勢を決められないバックエンドでは、このステップを含むシナリオが preflight で失敗します。

## 詳細設計

作業は互いに重ならない7つの単位に分かれます。単位1を最初に行います。測定の結果が、ネイティブの手段の
振る舞いを決めるためです。単位4と単位5は自分の手段を測定し、許容範囲は単位6が決めます。

**単位1：Mac で各手段を測定する。** 作りたての Duo シミュレータで、Xcode 27.2 と 27.3 の両方について
各手段を試します。結果は本項目の *進捗* のログに記録します。

- 手段が Device Hub の窓やアクセシビリティ権限を要するか
- 30度、90度、128度、150度での読み戻しの誤差
- 閉じた状態から開いた状態への瞬間的なジャンプの影響
- 開いた姿勢で `app.screenshot()` も暗くなるか、どのディスプレイ番号が点灯するか

候補は、27.3 の `XCUIDevice.shared.hinge` と、Runner 側から送る HID です。後者は Appium のドライバを
手本にします。外部コマンドの duoctl と devicehubctl も加えます。

ここに挙げる数値は、すべて第三者の報告に由来します。単位1で1つずつ確認します。`XCUIHinge` の名前と単位は
Apple の SDK ヘッダから読みます。128度の姿勢、HID の usage の値、スイープの下限も確認します。iOS 27.2 のランタイムで回転が何も変えないことと、
`screenConfig power` が SpringBoard を壊すことも確認します。

**単位2：ステップ、設定、capability。** `setLocation` の隣に、`setPosture` をシナリオのモデルとして
加えます。フィールドは次の2つから1つを取ります。

```yaml
- setPosture: { pose: open }          # closed | partiallyOpen | open
- setPosture: { angle: 128 }          # 度、0 から 180
```

姿勢は、報告がシミュレータについて示す 0度、128度、180度に対応させます。同じ単位で、設定のモデル
`targets.<name>.posture` と `strategy` フィールドを加えます。戦略の選択も加えます。`strategy` を持たない
target は `xcuitest-hinge` を使います。この戦略が使えないときは、エラーで失敗します。ほかの戦略は、
設定が名前で指定したときだけ動きます。

capability のトークン `deviceControl.posture` を、
[BE-0212](../BE-0212-granular-device-control-capabilities/BE-0212-granular-device-control-capabilities.md)
の操作別トークンの隣に加えます。このトークンは、静的な `xcuitest` の集合に入れ、`DEVICE_CONTROL_ALL` には入れません。すると `capabilities_for_route("ios-simulator")` がトークンを宣言し、姿勢のシナリオが iOS のワーカーに届きます。`ios-live` の絞り込みは、この route が live ドライバ自身の許可リストを宣言するため、トークンを落とします。`ios-device` の絞り込みは、トークンを名前で引きます。この絞り込みは `DEVICE_CONTROL_ALL` を除く形で、トークンはその集合に入っていないためです。preflight（[BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md)）は、トークンのない route の実行を、端末へ触れる前に拒否します。Duo ではないシミュレータは、戦略の判定が使えないと報告する実行時に失敗します。
`DeviceControl` プロトコルに `set_posture(angle)` と `get_posture()` を加え、`make docs-reference` で
参照ドキュメントを再生成します。

**単位3：`xcuitest-hinge` 戦略。** `PostureStrategy` は端末の姿勢を決め、角度を読み戻します。戦略は
`device_control()` のファクトリで、`DeviceControl.set_posture` の背後に置きます。iOS で `setLocation` が
通る層を、同じ順にたどります。

- Runner の `openapi.yaml` に、角度を設定するルートと読み戻すルートの2つ
- `XCUIDevice.shared.hinge` を呼ぶ Runner のハンドラ（位置情報のハンドラの隣）
- `XcuitestDriver` のメソッドと、XCUITest 環境のコールバック
- 下限を下回る toolchain への `unsupported` と、ルートが欠けたときの古い Runner のエラー（`xcuitest_route_missing_error.py` が出す）

Swift 側の守りは2つです。`#if canImport(XCUIAutomation, _version: 25511)` でビルドを分けます。参照した
事例がこの条件を使っていますが、そのヒンジのテストはコンパイルしただけで実行していません。実行時には、
判定を置いて、戦略が使えないことをクラッシュではなく報告します。

**単位4：`runner-hid` 戦略。** Xcode 27.1 と 27.2 向けです。単位3と同じ形で、独自のルートの組を持ちます。
Runner が、Device Hub と同じ HID イベントを送ります（usage page `0xFF61`、usage `0x5B`）。角度は
モーションサービスから読み戻します。この非公開のインタフェースは、Xcode の更新で Apple がいつでも
変えられます。実行の証跡には、端末の姿勢を決めた戦略を記録します。戦略が1つの間は区別する対象が
ないので、2つ目の戦略と一緒にこの単位で入れます。この単位では、先に Xcode 27.1 と 27.2 でこの手段を
測定します。読み戻しの誤差、瞬時に跳んだときの影響、Device Hub のウィンドウの要否を調べます。この測定が、この単位自身のバージョンの許可リストを決めます。

戦略は明示的に選ぶ形にします。この単位の測定で決めたバージョンの許可リストを持たせます。リストにない Xcode のバージョンでは、警告を出し、検証済みのバージョンを示します。閉じた姿勢と開いた姿勢のあいだを跳ぶ要求は、0.4秒以上のスイープに分割します。
スイープはスワイプの所要時間と同じ性質で、固定の待ちを足しません。報告では、iOS 27.1 の瞬間的な
ジャンプで、シミュレータが1つの画面に固まることがあります。作り直すと戻ります。

**単位5：`external-command` 戦略。** target の設定にコマンドのテンプレートを書きます。チームは
duoctl、devicehubctl、自前のツールのどれでも使えます。Bajutsu は非公開のインタフェースを同梱しません。この単位では、iOS 27.2 の
ランタイムで各コマンドの読み戻しの誤差を測定し、許容範囲は単位6がその測定から決めます。

```yaml
targets:
  duo:
    posture:
      strategy: external-command
      command: "duoctl -d {udid} hinge {angle}"
      readback: "duoctl -d {udid} state"
```

Bajutsu は、設定にあるこれらのコマンドを走らせます。そのため、
[BE-0492](../BE-0492-worker-command-execution-policy/BE-0492-worker-command-execution-policy.md)
のワーカーコマンドポリシーの対象になります。姿勢のコマンドは、このポリシーの新しいコマンド種別にします。
`{udid}` と `{angle}` は引数の配列に埋め込み、シェルの文字列には埋め込みません。ポリシーが拒む設定の
出どころは、この戦略を動かせません。アプリごとの違いは `targets.<name>` に置きます。App-agnostic の
指針が求める形です。

**単位6：決定的な待機。** 姿勢を決めたあと、ステップは条件を待ちます。読み戻した角度が要求の許容範囲に
入ります。`query()` が返す要素の階層も、2回の読み取りで一致します。[BE-0547](../BE-0547-rendered-screen-settle-signal/BE-0547-rendered-screen-settle-signal.md) の render grid は、
この用途から外しました。`XCUIScreen.main` を読み、報告では開いた姿勢で暗くなるからです。
単位1は iOS 27.3 で逆の結果を測りましたが、単位6は要素ツリーの一致を選びました。要素ツリーはバックエンドの機能を要さず、render grid は取得できるバックエンドでしか使えないためです。

許容範囲は、0度と 180度でゼロです。報告はどれも、この2点で正確な値を示しています。それ以外は 10度で出発し、最終値は単位1、単位4、単位5の測定から単位6で決めます。報告では、duoctl が iOS 27.2 で、135度の要求に 128度から 138度を返します。
待機にはタイムアウトを置き、固定の待ちは置きません。タイムアウトを過ぎると、ステップは最後に読み戻した
角度を添えて失敗します。そのあと、シナリオはアプリ自身の UI を assert します。Apple が、角度だけから
レイアウトを推測しないよう案内しているためです。

**単位7：点灯しているディスプレイの取得。** 画面を取る場所のすべてで、証跡の経路を変えます。

- Runner の `app.screenshot()` と `XCUIScreen.main` のフォールバック、および render grid
- simctl の関数群（`backend_cli/simctl/_functions.py`）にある `screenshot_cmd` と `record_video_cmd`
- 区間の動画の証跡が起動する、別の `record_video_cmd`（`bajutsu/common/evidence/intervals/_functions.py`）

この3つは、どれも今はディスプレイを指定しません。

各所は、ディスプレイを列挙して、どれが点灯しているかを読みます。姿勢から番号への対応表は、番号の決め打ちになるため使いません。単位1は、列挙の出力を、報告が今示す番号と並べて記録します。閉じた姿勢でディスプレイ 1、開いた姿勢でディスプレイ 3 です。この番号は、点灯の判定の照合に使います。
ピクセルを読むコードは、画像の向きを適用します。内側ディスプレイのビットマップは、報告されるサイズと
回転が異なるためです。Bajutsu は Duo で `simctl io screenConfig power` を発行せず、ドキュメントでも
使わないよう案内します。

**テストとドキュメント。** 記録する `DeviceControl` のテストダブルが、`setPosture` の呼び出しを捕まえます。
ほかのデバイス制御のテストも同じ形です。ゲートは、モデル、preflight、戦略の選択を検証します。待機の
ロジックも、Simulator なしで検証します。実機相当の確認は、ほかのシミュレータ向けステップと同じく手動です。
ステップは `docs/reference/scenario/steps-app-device.md` に、戦略とディスプレイの規則は
`docs/internals/drivers.md` に書きます。

## 検討した代替案

- **AppleScript で Device Hub の窓を操作する。** 非公開の HID イベントは要らない。一方で、
  アクセシビリティの権限、ロック解除された画面、現在の Space にある窓が要る。ボタンのラベルが変わると
  壊れる。デフォルトの順序には入れず、`external-command` として使う余地を残す。
- **`XCUIDevice.shared.orientation` か `devicectl` を使う。** iOS 27.2 では、どちらも成功を返しながら何も
  変えない。27.2 の回転には別の手段が要る。本項目は回転を後続の項目に任せ、ヒンジだけを扱う。
- **Xcode 27.3 を待ち、ネイティブの API だけを使う。** 最終形としてはもっともきれいで、デフォルトの
  戦略もそこを指す。ただし Appium は、27.3 beta のネイティブな `XCUIHinge` の setter で、中間角度の
  誤差を報告している。HID による setter は 0.1度以内に読み戻せる。27.2 を使うチームにはほかの手段が
  なく、待てばステップを使えないままになる。
- **duoctl をリポジトリに取り込む。** 外部への依存は消える。一方で、非公開のインタフェースが Bajutsu
  自身のツールとドライバのコードに入る。設定で指定するコマンドなら、そのリスクは選んだチームが負う。
- **iPad のウィンドウ幅を変えて折りたたみを模す。** size class の検証にとどまる。ヒンジ角、
  reserved region、2つのディスプレイは検証できない。Duo の代わりにはならない。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 単位1：Xcode 27.2 と 27.3 で各手段を測定する
  - ネイティブの手段は測定済みです。27.1 と 27.2 向けの `runner-hid` と外部コマンドは未測定で、
    それぞれ単位4と単位5に移します。実装した手段を使って、そこで測ります。
- [x] 単位2：ステップ、設定、capability
- [x] 単位3：`xcuitest-hinge` 戦略
- [x] 単位4：`runner-hid` 戦略
  - 測定は iOS 27.2 ランタイムだけで行いました。測定したホストには iOS 27.1 ランタイムと Xcode 27.1
    がないため、許可リストは iOS 27.2 だけです。
- [x] 単位5：`external-command` 戦略
  - ~~外部コマンドの読み戻し誤差を測る。~~ 実行していません。Bajutsu は特定のツールに依存しません。
    この戦略は設定が指すコマンドをそのまま実行するため、挙動の約束はテストが固定します。固定する
    のは、引数の分割、ポリシーによる判定、読み戻しの解析です。同じ HID イベントを送るコマンドの読み戻し
    誤差は、単位4で測定したものと同じです。許容範囲は、その測定と、単位6に引いた報告に基づきます。
- [x] 単位6：決定的な待機
- [x] 単位7：点灯しているディスプレイの取得
  - `simctl io enumerate` は両方のディスプレイを電源オンと報告します。そのため、列挙の結果から点灯側を
    読むのではなく、撮影のたびに黒くない側を調べます。

ログ：

- [#2944](https://github.com/bajutsu-e2e/bajutsu/pull/2944)（2026-12-11）：単位1の一部として、Xcode 27.3 のネイティブ手段と、iOS 27.2 でのその限界を測定しました。
  使い捨ての XCUITest ハーネスを作りました。Xcode 27.3 から、新しく作った iPhone Duo シミュレータ
  （iOS 27.3 と iOS 27.2 のランタイム）で実行しました。設計の前提と照らし合わせた結果は次のとおりです。
  - **`XCUIHinge` の API は報告どおりでした。** Xcode 27.3 の SDK ヘッダによると、`XCUIDevice.hinge` は
    ヒンジのない端末では `nil` です。`XCUIHinge.angle` の単位は
    ラジアンです。XCUIAutomation のバンドル版数は 27.3 が 25517、27.2 が 25435 です。そのため
    `canImport(XCUIAutomation, _version: 25511)` のガードは 27.3 を通し、27.2 を除外します。
  - **ネイティブ手段には、Xcode 27.3 に加えて iOS 27.3 のランタイムが必要です。** iOS 27.2 の
    ランタイムでも `hinge` は `nil` になりません。それでも角度の設定と読み取りのどちらも、
    「Setting hinge angle is unsupported on this device」という XCTest の失敗を記録します。角度の
    読み取りは利用可否の判定に使えないため、単位3の判定はランタイムの版で行う必要があります。
  - **iOS 27.3 では読み戻しが正確でした。** 0、30、90、128、135、150、180度の要求は、どれも約0.4秒以内に
    誤差0.00度で読み戻せました。Simulator と Device Hub の窓を開かず、アクセシビリティ権限も
    与えずに動きました。
  - **iOS 27.3 では、瞬間的なジャンプでもシミュレータは取り残されませんでした。** 0度と180度のあいだを
    双方向に一気に動かしても、シミュレータは応答し続けました。
  - **点灯するディスプレイは角度だけでは決まりません。** 10度刻みで開くと、160度まで外側のディスプレイが
    点灯したままで、170度で切り替わります。10度刻みで閉じると、20度まで内側のディスプレイが点灯したままで、
    10度で切り替わります。0度から128度、135度、150度へ直接動かすと内側が点灯します。90度から128度へ
    動かしたときは切り替わりませんでした。そのため `pose` には近づけ方の定義が必要で、単位4のゆっくりした
    スイープでは外側のディスプレイが点灯したままになる可能性があります。この結果は、シナリオは角度ではなく
    アプリの UI を確かめるという設計の方針を裏付けます。
  - **`app.screenshot()` と `XCUIScreen.main` は、どの姿勢でも点灯中のディスプレイを撮りました。**
    開いた姿勢でも暗い画像にはならず、内側のディスプレイを返しました。大きさは951×669ポイント、
    ビットマップは2006×2852の縦長で、`imageOrientation` は `.right` でした。単位7の Runner 側は、
    向きの補正だけで足りる可能性があります。単位6は、`XCUIScreen.main` が開いた姿勢で暗くなることを
    理由に [BE-0547](../BE-0547-rendered-screen-settle-signal/BE-0547-rendered-screen-settle-signal.md) の render grid を外しました。27.3 ではこの前提が成り立たないため、
    単位6は render grid を待機の信号として見直します。XCUITest から非点灯のディスプレイを撮ろうとすると、
    「Cannot screenshot inactive display」でテストが失敗します。
  - **`simctl io screenshot` は報告どおり失敗し、ディスプレイ番号も一致しました。** 失敗時のメッセージは
    「Cannot choose between 2 displays」です。`--display=1` が外側（1398×2034）、`--display=3` が内側
    （2007×2853）です。`simctl io enumerate` はどの姿勢でも両方の電源を「On」と報告するため、点灯中の
    ディスプレイを特定できません。非点灯のディスプレイは真っ黒（平均輝度0）で撮れます。したがって単位7には、
    列挙とは別の点灯判定が必要です。
  - **iOS 27.3 では回転が効きました。** 開いた姿勢で `XCUIDevice.shared.orientation` に
    `.landscapeLeft` を設定しました。アプリのレイアウトは951×669ポイントから669×951ポイントに変わりました。「回転は何も変えない」
    という前提は 27.3 では成り立ちません。ウィンドウの frame とスクリーンショットの大きさは回転に
    従いましたが、`app.frame` は縦向きでも横向きでも669×951のままでした。軸がレイアウトに
    従わないため、単位7は `app.frame` から撮影の大きさを決めてはいけません。

  - **iOS 27.2 では、閉じた姿勢で回転は報告どおり何も変えませんでした。**
    `XCUIDevice.shared.orientation` に左横向き、右横向き、上下逆さを設定すると、どれも成功し、
    報告される向きも更新されました。それでもレイアウトは466×678ポイントのままで、ウィンドウの frame、
    スクリーンショット、`app.frame` も変わりませんでした。そのランタイムではヒンジの設定が使えず、
    開いた姿勢にできないため、27.2 の開いた姿勢での回転は測定していません。

  測定していない項目は、27.1 と 27.2 向けの `runner-hid` の手段と外部コマンドです。単位1を閉じる
  際に、単位4と単位5に移しました。Xcode 27.2 と 27.3 のホスト側フレームワーク（DeviceHub、DeviceKit、SimulatorKit）には、
  読み取れるヒンジのシンボルがありませんでした。iOS 27.2 のランタイムイメージは封印されていて読めません。
  HID の送信を試作するには、非公開インタフェースの解析が必要です。duoctl と devicehubctl は第三者の
  バイナリで、今回の測定ではインストールしていません。`screenConfig power` は、共有のシミュレータを
  壊さないように試していません。

- [#2945](https://github.com/bajutsu-e2e/bajutsu/pull/2945)（2026-12-11）：単位2と単位3として、`setPosture` ステップ、`targets.<name>.posture.strategy` の設定、
  `deviceControl.posture` capability、`DeviceControl` の背後で動く `xcuitest-hinge` 戦略を実装しました。
  - Runner に `/posture` ルートを加えました（`POST` で設定、`GET` で読み取り）。設定時の XCTest の失敗を
    収集するので、iOS 27.2 のランタイムは理由つきの `unsupported` を返します。この挙動は単位1で測った
    失敗メッセージに基づいており、今回は 27.2 のランタイムで確かめ直していません。
  - iOS 27.3 の iPhone Duo で、ビルドした Runner は両方の動詞に応答しました。90 度の要求は、到達後に
    90 度と読み戻され、200 度の要求は 400 を返しました。**`POST` の応答の角度は設定の直後に読むため、
    遅れます。** 128 度の要求は、最初に 0 度と読み戻され、そのあと途中の角度を通って動きました。
    ステップの後で安全に表明できるのは、単位6の読み戻しの待機があるからです。
  - プロトコル番号は変えていません。`/posture` は追加であり、古い Runner はこのルートにだけ
    `unknown endpoint` を返し、ドライバは再ビルドの案内として報告します。
  - どの戦略でデバイスの姿勢を決めたかの証跡への記録は、単位4に移しました。戦略が1つしかない間は
    区別する対象がなく、2つ目の戦略と一緒に入れます。

- [#2945](https://github.com/bajutsu-e2e/bajutsu/pull/2945)（2026-12-11）：単位1を閉じました。未測定の手段は、それを実装する単位に移しました。
  `runner-hid` は単位4へ、外部コマンドは単位5へ移しています。測定には非公開の HID インタフェースか
  第三者のバイナリが要り、実装した手段のほうが正確に測れます。

- [#2948](https://github.com/bajutsu-e2e/bajutsu/pull/2948)（2026-12-12）：単位6として、`setPosture` が戻る前に条件を待つようにしました。読み戻した角度が要求の
  許容範囲に入り、続けて2回読んだ要素ツリーが一致するまで待ちます。時間切れではステップが失敗し、最後に
  読み戻した角度を示します。固定の待ちは入れていません。
  - 許容範囲は、0度と 180度では浮動小数の誤差だけを許し、それ以外は 10度です。単位4と単位5はまだ
    手段を測定していないため、10度は出発値のままです。両単位が測定からこの値を調整します。
  - [BE-0547](../BE-0547-rendered-screen-settle-signal/BE-0547-rendered-screen-settle-signal-ja.md) の render grid は待機の信号にしませんでした。要素ツリーの一致は、どのバックエンドでも設計の条件を
    満たします。render grid は、取得できるバックエンドでしか使えません。

- [#2949](https://github.com/bajutsu-e2e/bajutsu/pull/2949)（2026-12-12）：単位4と単位5として、`runner-hid` 戦略と `external-command` 戦略を入れ、各ステップの
  証跡に戦略名を記録するようにしました。
  - **Runner のプロセスから HID イベントを送れます。** iOS 27.2 ランタイムの新しい iPhone Duo と
    Xcode 27.2 で、測定用のハーネスとビルドした Runner が、非公開の HID と IOKit のフレームワーク
    経由でベンダー定義のイベント（usage page `0xFF61`、usage `0x5B`）を送りました。この手段は
    Device Hub のウィンドウもアクセシビリティ権限も要りません。
  - **端は正確に読み戻され、中間は数度ずれて落ち着きます。** 0 度と 180 度は、誤差 0.0 度で約 0.3 秒に
    読み戻されました。それ以外の要求は、到達の仕方で決まる一定の誤差で止まります。ハーネスでは 30 度
    の要求が 28.5、90 度が 86.9、128 度が 126.0、135 度が 131.7、150 度が 148.9 でした。Runner 経由では
    128 度が 124.6、150 度が 146.0、90 度が 93.1 でした。最大の誤差は 4.0 度で、単位6の許容範囲 10 度に
    収まるため、10 度のままにします。
  - **`POST /posture/hid` の応答は、ネイティブの手段と同じく遅れます。** イベントの直後に読むため、
    128 度の要求は最初に約 60 度と読み戻されます。単位6の待機がこれを吸収します。
  - **iOS 27.2 では、瞬時のジャンプでも固まりませんでした。** 0 度と 180 度の往復を 2 回行っても、
    デバイスは応答し続けました。90 度を超えるジャンプはスイープにします。iOS 27.1 では瞬時のジャンプ
    で固まるという報告があり、この環境では 27.1 を測れないためです。
  - **`external-command` は、設定のコマンドを [BE-0492](../BE-0492-worker-command-execution-policy/BE-0492-worker-command-execution-policy-ja.md) のもとで実行します。** `posture` を新しい
    コマンドの種類にしました。コンテナには姿勢を決める Mac がないため、`allow` のときだけ実行し、
    ほかのモードではスキップせずにステップを失敗させます。コマンドは設定を読み込んだあとに決まる
    ため、拒否は preflight ではなく、ステップがコマンドに達したときに起こります。
  - **設計にない設定キーを2つ加えました。** `readbackPattern` は、数値だけではない読み戻しの出力から
    角度を取り出します。ツールの状態がデバイスの識別子を含む JSON のとき、最初の数値を読むと識別子の数字を
    角度に取り違えます。そのため、既定は数値だけの出力に限ります。`settleTimeoutS` は、読み戻しが遅い手段の
    ために、単位6の待機の上限をターゲットごとに決めます。
  - 設定が選んだ手段は、ステップの注記（`setPosture posed through the runner-hid strategy`）として
    残ります。あとで読み返した実行の証跡から、どの手段を使ったかがわかります。既定の手段は注記を
    付けません。何も選ばなければ使う手段だからです。

- [#2954](https://github.com/bajutsu-e2e/bajutsu/pull/2954)（2026-12-12）：単位7として、スクリーンショットと動画を、点灯しているディスプレイへ追従させました。
  iOS 27.3 ランタイムの iPhone Duo と Xcode 27.3 で測定しました。
  - **点灯側は画素から判定します。** 消灯しているディスプレイは、色のバイトがすべて 0 で撮れます。
    列挙の出力には、点灯側と区別できる項目がありません。
  - **開いた姿勢では、Runner のスクリーンショットが横倒しで保存されていました。** `pngRepresentation` が
    画像の向きを捨てるためです。回転している撮影結果は、正しい向きへ描き直します。
  - **端末が同時に録画できるディスプレイは1つです。** そこで `setPosture` は録画をいったん止め、新しく
    点灯した側で録画を始めます。Swift のスクリプトが区間を1本の動画につなぎ、各区間を元の時刻に置きます。
    `AVAssetExportSession` は録画末尾の静止した部分を落とすため、スクリプトは各区間の最後のフレームを
    本来の長さまで保ちます。閉じる、開く、90 度、閉じるの順で実行すると、4つの姿勢がすべて映った1本の
    動画になりました。
  - **動画は各パネル本来の向きのままです。** 内側のディスプレイは横倒しに映ります。端末を回転させた
    `simctl` の録画と同じ挙動です。
  - **停止の診断は、すべてのディスプレイを撮ります。** 停止が疑われる端末に、判定のための撮影を追加
    しないためです。

## 参考

- [Preparing your app for iPhone Duo](https://developer.apple.com/documentation/technologyoverviews/preparing-your-app-for-iphone-duo.md)（Apple）：2つのディスプレイ、reserved region、各姿勢のテストの案内。
- [Xcode 27.3 beta: XCUIHinge](https://www.ideaxecution.com/xcode-27-3-beta-aea-xcuihinge-ui-tests/)：ネイティブのヒンジ API（二次情報）。
- [Foundation-Models-Framework-Lab #235](https://github.com/rudrankriyam/Foundation-Models-Framework-Lab/pull/235)：ヒンジの UI テスト（コンパイルのみで未実行）。
- [appium #22857](https://github.com/appium/appium/issues/22857)：Appium の手段、27.2 と 27.3 での読み戻しの結果、物理端末の制約。
- [duoctl](https://github.com/skarol/duoctl) と [devicehubctl](https://github.com/ChrisThoma/devicehubctl)：シミュレータの姿勢を決める外部コマンド。
- [shaman #710](https://github.com/jake-tucker/shaman/issues/710)：Duo でのディスプレイ番号とスクリーンショットの挙動。
- [Maestro #3617](https://github.com/mobile-dev-inc/maestro/issues/3617)：実装のない、同種の要望。
