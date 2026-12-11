[English](BE-XXXX-iphone-duo-posture-step.md) · **日本語**

# BE-XXXX — setPosture ステップで iPhone Duo シミュレータの姿勢を再現する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-XXXX](BE-XXXX-iphone-duo-posture-step-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **承認済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-XXXX%22) |
| トピック | プラットフォーム対応 |
| 関連 | [BE-0212](../BE-0212-granular-device-control-capabilities/BE-0212-granular-device-control-capabilities.md), [BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md) |
<!-- /BE-METADATA -->

## はじめに

`setPosture` ステップを加えます。iPhone Duo シミュレータを、名前付きの姿勢かヒンジ角まで折りたたみ、
開きます。シナリオは、姿勢ごとのアプリのレイアウトを検証できます。Device Hub を人がクリックする必要は
ありません。

ステップはバックエンドに依存しない1つの操作です。端末の姿勢を決める手段は、設定で選ぶ戦略（strategy）が
担います。Xcode 27.3 にはネイティブの手段 `XCUIDevice.shared.hinge` があります。Xcode 27.1 と 27.2 には
代替が要るため、ステップを1つの API に結び付けません。

対象はシミュレータに限ります。物理の Duo は対象外です。

2つのディスプレイを持つ端末では、スクリーンショットの経路も壊れます。本提案は、点灯しているディスプレイを
撮るようにこの経路を直します。

## 動機

iPhone Duo は 2026年11月に Xcode 27.1 とともに開発者へ届きました。Apple のガイドは、アプリを
「閉じた状態、開いた状態、途中まで折りたたんだ状態」でテストするよう求めています。各姿勢で端末を回転
させることも求めています（[Preparing your app for iPhone Duo](https://developer.apple.com/documentation/technologyoverviews/preparing-your-app-for-iphone-duo.md)）。
今の Bajutsu のシナリオは、これを3つの理由で行えません。

- **端末の姿勢を決めるコマンドがない。** `xcrun simctl` と `devicectl` は、折りたたみ、ヒンジ、姿勢のコマンドを持たない。公式の操作は、画面上のボタンである Device Hub だけである。
- **テスト用 API の登場が遅い。** Xcode 27.2 の XCUITest に、ヒンジの API はない。27.3 beta の解説記事は
  `XCUIHinge` クラスを挙げる。クラスは `XCUIDevice.shared.hinge` の先にあり、単位はラジアンである
  （[ideaxecution](https://www.ideaxecution.com/xcode-27-3-beta-aea-xcuihinge-ui-tests/)）。
  この記事は二次情報で、Apple のリファレンスとはまだ照合していない。
- **回転も効かない。** `XCUIDevice.shared.orientation` は、Duo で成功を返しながら何も変えない。
- **証跡の経路が壊れる。** `simctl io screenshot` は、Duo で「Cannot choose between 2 displays」と失敗する。
  端末が開いているあいだは外側のディスプレイが暗く、閉じた姿勢では内側が暗い
  （[shaman #710](https://github.com/jake-tucker/shaman/issues/710)）。

Xcode 27.2 でも、GUI なしでシミュレータの姿勢を決めるコミュニティのツールがあります。
[duoctl](https://github.com/skarol/duoctl) は 27.1 と 27.2 での検証を報告しています。Appium は、
setter の結果を 27.2 と 27.3 で 0.1度以内に読み戻せると報告しています
（[appium #22857](https://github.com/appium/appium/issues/22857)）。

どちらも、Device Hub が送るのと同じイベントを送ります。このイベントは、非公開のインタフェースに載る
Human Interface Device（HID）のレポートです。目標には届きます。ただし手段は Xcode のバージョンごとに
異なり、使い続けられる期間もわかりません。

完了後に確認できる成果は1つです。iPhone Duo シミュレータで、`setPosture: { pose: open }` を実行します。続けて、開いたレイアウトの要素を `expect` します。このシナリオが、Xcode 27.2 と 27.3 の両方で通ります。実行の証跡には、
各姿勢で点灯しているディスプレイのスクリーンショットが残ります。姿勢を決められないバックエンドでは、
このステップを含むシナリオが preflight で失敗します。

## 詳細設計

作業は互いに重ならない7つの単位に分かれます。単位1を最初に行います。測定の結果が単位4と単位5の
デフォルトを決めるためです。

**単位1：Mac で各手段を測定する。** 作りたての Duo シミュレータで、Xcode 27.2 と 27.3 の両方について
各手段を試します。結果は本項目の *進捗* のログに記録します。

- 手段が Device Hub の窓やアクセシビリティ権限を要するか
- 30度、90度、128度、150度での読み戻しの誤差
- 閉じた状態から開いた状態への瞬間的なジャンプの影響

候補は、27.3 の `XCUIDevice.shared.hinge` と、Runner 側から送る HID です。後者は Appium のドライバを
手本にします。外部コマンドの duoctl と devicehubctl も加えます。この単位では、`XCUIHinge` の名前と単位も
Apple の SDK ヘッダと照合します。上の解説記事は二次情報だからです。

**単位2：ステップと capability。** `setLocation` の隣に `setPosture` をシナリオのモデルとして加えます。
フィールドは次の2つから1つを取ります。

```yaml
- setPosture: { pose: open }          # closed | partiallyOpen | open
- setPosture: { angle: 128 }          # 度、0 から 180
```

姿勢は、シミュレータが報告する 0度、128度、180度に対応させます。capability のトークン
`deviceControl.posture` を、[BE-0212](../BE-0212-granular-device-control-capabilities/BE-0212-granular-device-control-capabilities.md)
の操作別トークンの隣に加えます。

preflight（[BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md)）は、
トークンを持たないバックエンドでは、端末へ触れる前にステップを拒否します。トークンを宣言するのは、
iPhone Duo シミュレータの target だけです。`DeviceControl` プロトコルに `set_posture(angle)` と
`get_posture()` を加え、`make docs-reference` で参照ドキュメントを再生成します。

**単位3：`xcuitest-hinge` 戦略。** `PostureStrategy` は端末の姿勢を決め、角度を読み戻します。
`xcuitest-hinge` は、Runner から `XCUIDevice.shared.hinge` を呼びます。Runner はすでに
`XCUIDevice.shared.location` を同じ形で呼んでいます。

守りは2つあります。Swift 側では、`#if canImport(XCUIAutomation, _version: 25511)` でビルドを分けます。
参照した事例が、同じ API にこの条件を使っています。実行時には、判定を置いて、戦略が使えないことを
クラッシュではなく報告します。対象はシミュレータです。物理の Duo は対象外で、preflight がステップを拒否します。

**単位4：`runner-hid` 戦略。** Xcode 27.1 と 27.2 向けです。Runner が、Device Hub と同じ HID イベントを
送ります（usage page `0xFF61`、usage `0x5B`）。角度はモーションサービスから読み戻します。この非公開の
インタフェースは、Xcode の更新で Apple がいつでも変えられます。

そのため、戦略は明示的に選ぶ形にします。単位1で決めたバージョンの許可リストを持たせ、検証済みの
バージョンを警告に示します。閉じた姿勢と開いた姿勢のあいだを跳ぶ要求は、0.4秒以上のスイープに
分割します。iOS 27.1 では、瞬間的なジャンプのあとでシミュレータが画面を切り替えられなくなります。
戻すには作り直す必要があります。

**単位5：`external-command` 戦略。** target の設定にコマンドのテンプレートを書きます。チームは
duoctl、devicehubctl、自前のツールのどれでも使えます。Bajutsu は非公開のインタフェースを同梱しません。

```yaml
targets:
  duo:
    posture:
      strategy: external-command
      command: "duoctl -d {udid} hinge {angle}"
      readback: "duoctl -d {udid} state"
```

戦略を指定しない target は、順に試します。まず `xcuitest-hinge`、次に `runner-hid`、最後に
`external-command` です。アプリごとの違いは `targets.<name>` に置きます。App-agnostic の指針が
求める形です。

**単位6：決定的な待機。** 姿勢を決めたあと、ステップは条件を待ちます。読み戻した角度が要求の許容範囲に
入り、レイアウトの変化が止まった状態です。許容範囲は、報告がすべて正確な値を示す 0度と 180度でゼロです。
それ以外のデフォルトは 10度です。duoctl は、iOS 27.2 で 135度の要求に対して 128度から 138度が
返ると報告しています。

待機にはタイムアウトを置き、固定の待ちは置きません。タイムアウトを過ぎると、ステップは最後に読み戻した
角度を添えて失敗します。そのあと、シナリオはアプリ自身の UI を assert します。Apple が、角度だけから
レイアウトを推測しないよう案内しているためです。

**単位7：点灯しているディスプレイの取得。** シミュレータのスクリーンショットと動画の経路は、姿勢で
ディスプレイを選びます。現状、`bajutsu/common/backend_cli/simctl/_functions.py` の `screenshot_cmd` は
ディスプレイを指定しません。報告では、閉じた姿勢でディスプレイ 1、開いた姿勢でディスプレイ 3 が点灯します。

XCUITest のスクリーンショットにも同じ規則を使います。端末が開いているあいだは
`XCUIScreen.main.screenshot()` が暗くなるためです。ピクセルを読むコードは、画像の向きを適用します。
内側ディスプレイのビットマップは、報告されるサイズと回転が異なるためです。Duo での
`simctl io screenConfig power` は、再起動まで SpringBoard がクラッシュし続けるので、ランナーが実行を
防ぎます。

**テストとドキュメント。** fake ドライバが `setPosture` の呼び出しを記録します。ゲートは、モデル、
preflight、戦略の選択を検証します。待機のロジックも、Simulator なしで検証します。実機相当の確認は、
ほかのシミュレータ向けステップと同じく手動です。ステップは
`docs/reference/scenario/steps-app-device.md` に、戦略とディスプレイの規則は
`docs/internals/drivers.md` に書きます。

## 検討した代替案

- **AppleScript で Device Hub の窓を操作する。** 非公開の HID イベントは要らない。一方で、
  アクセシビリティの権限、ロック解除された画面、現在の Space にある窓が要る。ボタンのラベルが変わると
  壊れる。デフォルトの順序には入れず、`external-command` として使う余地を残す。
- **`XCUIDevice.shared.orientation` か `devicectl` を使う。** Duo では、どちらも成功を返しながら何も
  変えない。回転には別の手段が要る。本項目は回転を後続の項目に任せ、ヒンジだけを扱う。
- **Xcode 27.3 を待ち、ネイティブの API だけを使う。** 最終形としてはもっともきれいで、戦略の順序も
  そこで終わる。ただし Appium の保守者は、27.3 beta で中間角度の誤差を報告している。27.2 を使うチームには
  ほかの手段がなく、待てばステップを使えないままになる。
- **duoctl をリポジトリに取り込む。** 外部への依存は消える。一方で、非公開のインタフェースが Bajutsu
  自身のツールとドライバのコードに入る。設定で指定するコマンドなら、そのリスクは選んだチームが負う。
- **iPad のウィンドウ幅を変えて折りたたみを模す。** size class の検証にとどまる。ヒンジ角、
  reserved region、2つのディスプレイは検証できない。Duo の代わりにはならない。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [ ] 単位1：Xcode 27.2 と 27.3 で各手段を測定する
- [ ] 単位2：ステップと capability
- [ ] 単位3：`xcuitest-hinge` 戦略
- [ ] 単位4：`runner-hid` 戦略
- [ ] 単位5：`external-command` 戦略
- [ ] 単位6：決定的な待機
- [ ] 単位7：点灯しているディスプレイの取得

## 参考

- [Preparing your app for iPhone Duo](https://developer.apple.com/documentation/technologyoverviews/preparing-your-app-for-iphone-duo.md)（Apple）：2つのディスプレイ、reserved region、各姿勢のテストの案内。
- [Xcode 27.3 beta: XCUIHinge](https://www.ideaxecution.com/xcode-27-3-beta-aea-xcuihinge-ui-tests/)：ネイティブのヒンジ API（二次情報）。
- [Foundation-Models-Framework-Lab #235](https://github.com/rudrankriyam/Foundation-Models-Framework-Lab/pull/235)：ヒンジの UI テスト（コンパイルのみで未実行）。
- [appium #22857](https://github.com/appium/appium/issues/22857)：Appium の手段、27.2 と 27.3 での読み戻しの結果、物理端末の制約。
- [duoctl](https://github.com/skarol/duoctl) と [devicehubctl](https://github.com/ChrisThoma/devicehubctl)：シミュレータの姿勢を決める外部コマンド。
- [shaman #710](https://github.com/jake-tucker/shaman/issues/710)：Duo でのディスプレイ番号とスクリーンショットの挙動。
- [Maestro #3617](https://github.com/mobile-dev-inc/maestro/issues/3617)：実装のない、同種の要望。
