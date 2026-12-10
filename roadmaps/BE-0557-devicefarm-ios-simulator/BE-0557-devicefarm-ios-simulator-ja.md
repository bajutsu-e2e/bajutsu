[English](BE-0557-devicefarm-ios-simulator.md) · **日本語**

# BE-0557 — AWS Device Farm の iOS Simulator で iOS シナリオを実行する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0557](BE-0557-devicefarm-ios-simulator-ja.md) |
| 提案者 | [@paihu](https://github.com/paihu) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0557") |
| 実装 PR | [#2755](https://github.com/bajutsu-e2e/bajutsu/pull/2755)（単位 4、5）、[#2758](https://github.com/bajutsu-e2e/bajutsu/pull/2758)（単位 1、2、3）、[#2763](https://github.com/bajutsu-e2e/bajutsu/pull/2763)（単位 6、7、8） |
| トピック | Device-cloud execution |
<!-- /BE-METADATA -->

## はじめに

2026-11-25 に、Amazon Web Services (AWS) Device Farm は iOS Simulator の提供を始めました。
Simulator は、実機と同じ Application Programming Interface (API)、テストタイプ、test spec で予約できます。一方、Bajutsu の iOS 向け
Device Farm ルートは、実機の iPhone だけを予約します。このルートには、署名済みの XCUITest runner と、
Device Farm が予約したデバイス向けに再署名する `.ipa` が必要です。

本項目は、`runsOn.ios.kind` が `simulator` の iOS [ターゲット](../../docs/reference/glossary.md)を、
Device Farm の Simulator で実行できるようにします。対象の入口は次の2つです。

- submitter スクリプト `scripts/devicefarm_submit.py`
- Device Farm worker を通した serve の fan-out

run は、アプリと runner の署名なしの Simulator ビルドをアップロードします。経路のどこにも、Apple の
署名用 ID は登場しません。

## 動機

現在、Device Farm で iOS の run を流すには、先に署名済みの成果物を2つ用意する必要があります。アプリの
`.ipa` は実機の iPhone にインストールできなければなりません。runner には開発用の署名が要ります
（[BE-0288](../BE-0288-ios-device-signing-batch-build/BE-0288-ios-device-signing-batch-build-ja.md)、
[BE-0456](../BE-0456-runner-device-signing-build/BE-0456-runner-device-signing-build-ja.md)）。
署名には、Apple の開発者証明書とプロビジョニングプロファイルをビルド環境に置く必要があります。
pull request の CI にこうした秘密情報を置かないチームは珍しくありません。

実機ルートには、実機ならではの影響もあります。

- 再署名で、Push や App Groups などの entitlement が外れる点
- `simctl` を使う step を含むシナリオを、preflight が skip する点
- runner とアプリが、usbmuxd のブリッジを通してテスト用マシンに届く点

Simulator の run では、この3つの影響がどれも生じません。Device Farm は Simulator ビルドを
再署名しないので、ビルドに署名は要りません。Simulator は、手元の Simulator と同じく、動いている
マシンのネットワークを共有します。さらに Device Farm によれば、最新の iOS の Simulator は30秒以内に
起動します。そのため Simulator は、pull request ごとの手早い確認に向きます。回帰テストやリリース前の
run には、引き続き実機ルートを使います。

変更の効果は、2つの観察で確かめられます。

1つ目に、Apple の署名用 ID を持たないオペレーターが、showcase のシナリオを Device Farm の Simulator で
実行できます。パッケージに署名ファイルは含まれず、判定は Bajutsu 自身の manifest から出ます。

2つ目に、オペレーターは手動の Device Farm workflow を pull request のブランチに対して起動できます。
Simulator の device pool を指定すれば、署名用の秘密情報なしで判定が返ります。

## 詳細設計

設計は、既存ルートの原則を1つ引き継ぎます。run の行き先はターゲットの設定が決め、ツール自体は
アプリに依存しません。行き先を決めるキーは `runsOn.ios.kind` です。このキーは、XCUITest の
destination を Simulator にするか実機にするかを、すでに決めています。以下の単位は互いに重ならず、
合わせて変更の全体を覆います。

### 1. デバイスの選択をターゲットの kind に合わせる

Device Farm は、各デバイスに `DEVICE_TYPE` 属性（`VIRTUAL` か `PHYSICAL`）を付けています。
1つの device pool や run に、両方を混ぜることはできません。serve の経路は、
`deviceSelectionConfiguration` でデバイスを予約します。現在の絞り込みは `PLATFORM` だけです。
この絞り込みに、ターゲットの kind から導いた `DEVICE_TYPE` の条件を加えます。

| `runsOn.ios.kind` | `DEVICE_TYPE` の条件 |
|---|---|
| `simulator`、または省略 | `VIRTUAL` |
| `device` | `PHYSICAL` |
| リスト、または `any` | 提出前に拒否 |

kind の省略は、Bajutsu のほかの場所でも `simulator` を意味します。表はその意味を保ちます。
1つのジョブが予約するのは、1種類のデバイス1台です。そのため worker は、リストや `any` を、
アップロードの前に拒否します。拒否のメッセージは、`runsOn` の条件に対する既存の検査と同じく、
フィールド名を示します。
機種と OS バージョンは、今と同じく Device Farm に任せます。

submitter は、デバイスの選択ではなく device pool の Amazon Resource Name (ARN) を受け取ります。
submitter は、アップロードの前に pool のルールを読みます。pool のデバイスの種類がターゲットの kind と
食い違えば、submitter は run を拒否します。拒否しなければ、食い違いは後になって `xcodebuild` の
destination のエラーとして表れます。

pool のルールに `DEVICE_TYPE` が含まれないことは少なくありません。デバイスの ARN を並べた固定の
一覧や、`PLATFORM` だけのルールがその例です。その場合 submitter は、pool のデバイスを解決して
`DEVICE_TYPE` を読みます。それでも種類を決められなければ、submitter は run を拒否せず、
今と同じように進めます。実機の showcase ルートは動き続け、食い違いはそこでも後になって表れます。
検査が拒否するのは、読み取れた種類が食い違うときだけです。

Android の選択は、当面 `PLATFORM` だけの絞り込みのままとします。この絞り込みが Android emulator にも
合うかは、単位6の未解決の問いです。合う場合は、`PHYSICAL` の条件を固定で加えます。Device Farm 向けの
Android ターゲットは `kind: device` を設定するからです。Android emulator は後続の項目で扱います。

### 2. test spec で Simulator の test host を固定する

test spec は、最上位の `ios_test_host` キーで、テストを動かす macOS マシン（test host）を選びます。
2026-12 時点で、Device Farm が iOS Simulator を動かす host は `macos_tahoe` だけです。
[iOS の custom host のガイド](https://docs.aws.amazon.com/devicefarm/latest/developerguide/custom-test-environments-hosts-ios.html)は、Simulator の run ではこの host を明示するよう求めています。
ガイドの `default` の対応表には Simulator の行がないので、Simulator の run 向けに生成する spec は
`ios_test_host: macos_tahoe` を固定します。この spec は、次の2か所が変わります。

| spec の部分 | 実機ルート | Simulator ルート |
|---|---|---|
| test host | 指定せず、Device Farm が legacy host に fallback する | `ios_test_host: macos_tahoe` |
| `pre_test` の確認 | `xcrun xctrace list devices` | 起動中デバイスの `simctl` による一覧 |

`default` でこの固定を置き換えられるかは、単位6の未解決の問いです。答えが是であれば、生成時の
固定をやめ、実機ルートと同じく host の選択を Device Farm に任せます。

run のコマンドは、`--backend xcuitest` と `--udid "$DEVICEFARM_DEVICE_UDID"` のままです。実機ルートの
spec は、ここでは今の形を保ちます。実機ルートを `default` に移す件は、
[#2740](https://github.com/bajutsu-e2e/bajutsu/issues/2740) で扱います。

### 3. パッケージに Simulator 用の runner を入れる

worker は、`XCTEST_UI` のテストタイプと、
[BE-0465](../BE-0465-serve-ui-device-farm-fan-out/BE-0465-serve-ui-device-farm-fan-out-ja.md)
のパッケージ構成を引き継ぎます。runner アプリはパッケージの最上位に置かれます。Bajutsu とジョブの
bundle は、`bajutsu-package/` ディレクトリに置かれます。run の前に、spec は Device Farm から
渡された runner を、ターゲットが指す runner のパスへコピーします。Device Farm は、`XCTEST_UI` の
パッケージに入った Simulator 用の runner を受け付けます。Simulator は再署名しないので、
コピーの手順はそのまま動きます。

Simulator のターゲットでは、2つの成果物が変わります。

| 成果物 | 実機ルート | Simulator ルート |
|---|---|---|
| runner | `runner-build-device`、署名あり | `runner-build`、署名なし、arm64 |
| アプリのアップロード | 実機用の `.ipa`、再署名あり | Simulator 用の `.app` を収めた `.ipa` |

Simulator 用の `.ipa` は、アプリを `Payload/<name>.app` に収めます。アプリと runner の
どちらのビルドにも、`macos_tahoe` のアーキテクチャである arm64 を含める必要があります。host を
固定するので、x86_64 は要りません。showcase のデモには、次の2つを加えます。

- Simulator 用の `.ipa` をビルドする make ターゲット
- ターゲットに `kind: simulator` を設定した Device Farm 用の設定ファイル

worker は、互換性キーが同じジョブの間でアプリのアップロードを使い回します
（[BE-0484](../BE-0484-job-group-lease/BE-0484-job-group-lease-ja.md)）。このキーは
すでに kind を区別します。`_compat_key` は設定ファイルの本文とターゲットをハッシュし、
`runsOn.ios.kind` はその設定ファイルにあるからです。そのため worker が、Simulator 用のビルドを実機のジョブに渡すことも、その逆もなくなります。

### 4. Simulator ルートが provider の準備状況の報告に従う

`devicefarm-host` のデバイス provider は、予約したデバイスを、起動済みでアプリもインストール済みの
状態として報告します。現在、この報告を読むのは Android の環境だけです。XCUITest の環境は、provider の
報告に関係なく、実機のときに限って立ち上げを省きます。Simulator での立ち上げは、次の作業を含みます。

- Simulator の起動とロケールの固定
- `subject.path` のインストールと、権限のリセットまたは付与
- 復旧の途中での、劣化した Simulator の消去、停止、置き換え

Device Farm のパッケージにはアプリが入っていないので、インストールだけでも run は止まります。
そこで XCUITest の環境にも、Android の環境と同じく準備状況の報告を渡します。

| 報告の項目 | Simulator での効果 |
|---|---|
| `boot_ready` | 起動とロケールの固定を省く |
| `app_preinstalled` | `subject.path` のインストールを省く |

この報告のもとでは、run は Device Farm が管理する Simulator に対して、消去、停止、置き換えの
いずれもしません。そうした操作が要る復旧の段階に来たら、run はインフラの障害として終わります。

Simulator は、動いているマシンのネットワークを共有します。runner の通信路とアプリ内の responder は、
手元の Simulator と同じくループバックで Bajutsu に届きます。usbmuxd のブリッジも、交換したアドレスも
使いません。`bajutsu doctor --environment-only` は、実機向けではなく Simulator 向けの検査をします。

### 5. 検証済みの capability だけを公開する

手元の Simulator では、XCUITest backend は `simctl` に頼るデバイス操作と権限の付与を公開します。
run の途中で `simctl` が拒否されると、step は遅れて壊れます。これは決定性を第一とする原則に反します。
そこで Device Farm の Simulator では、`devicefarm-host` の環境は概念実証でホスト上で確かめた capability だけを
公開し、残りを絞ります。preflight は、絞った capability を使うシナリオを、デバイスの作業を始める前に
理由を示して skip します。

概念実証では、`make run-swiftui` が流す showcase のシナリオ一式に、システムアラート系の4本を加えて
流し、それらのシナリオが使う capability の結果を確かめました。

| capability | Device Farm の Simulator での扱い | 根拠 |
|---|---|---|
| `deviceControl.setLocation` | 公開する | step が通った |
| 権限の付与 | 公開する | 権限のシナリオが通った |
| `deviceControl.push` | 公開する | push とバナーのシナリオが通った |
| `deviceControl.statusBar` | 公開する | `simctl status_bar` を直接呼んで動いた。showcase に使うシナリオはない |
| `video`、`appTrace`、`deviceLog` | 公開する | evidence のシナリオと、通った約25本のシナリオ |
| `deviceControl.clipboard` | 絞る | ホスト上で `simctl pbcopy` が `SIGSEGV` で落ちた |
| `deviceControl.background`、`deviceControl.foreground`、`deviceControl.clearKeychain` | 絞る | このレーンのシナリオでは使わず、まだ試していない |

クラッシュは検出できますが、ホストから `.ips` のファイルは取れません。run はクラッシュの証跡として
unified log を使います。手動の run で動くとわかった capability ごとに、後続の項目で絞り込みを外します。

### 6. 概念実証の結果と、残る2つの問い

2026-12-01 に手動の概念実証を行いました。署名のない showcase のビルドが、Device Farm の iPhone 16
Simulator で `firstlook.yaml` に合格しました。判定は、Bajutsu がテスト用マシンで書いた manifest から
出ています。この run と単位5の capability の確認で、Device Farm の文書が iOS について明らかにしていなかった事実が定まりました。

| 問い | 結果 | 定まるもの |
|---|---|---|
| `pre_test` の前に Simulator が起動し、アプリが入っているか | はい | 単位4のライフサイクル |
| `$DEVICEFARM_DEVICE_UDID` が Simulator を指すか | はい | 単位2の run のコマンド |
| spec から `xcrun simctl` を呼べるか | はい（`pbcopy` を除く） | 単位2の確認、単位4のデバイス情報、単位5の capability |
| `IOS_APP` のアップロード種別が Simulator 用の `.ipa` を受け付けるか | はい | 単位3のアプリのアップロード |
| Simulator での `XCTEST_UI` の run が独自の spec に従うか | はい | 単位3のテストタイプ |

未解決の問いが2つ残ります。

| 問い | 答えに左右されるもの |
|---|---|
| `ios_test_host: default` で、Simulator の `macos_tahoe` の固定を置き換えられるか | 単位2の固定した test host |
| `PLATFORM` だけの選択で Android emulator が予約されうるか | 単位1の Android の選択 |

概念実証は host を固定していたので、1つ目の問いには答えていません。2つ目は iOS の run では
答えられません。

この単位では、結果を [`docs/ja/devicefarm.md`](../../docs/guides/device-cloud.md) に、既存の2つの手動の
概念実証と並べて記録します。

### 7. worker が Simulator のジョブを受けると宣言する

現在の Device Farm worker は、ルーティングトークン `kind:device` を名乗ります。予約するデバイスが
すべて実機だからです。Simulator のターゲットの fan-out ジョブは `kind:simulator` を要求します。
そのため、このジョブを lease する Device Farm worker はまだありません。

すべての Device Farm worker に `kind:simulator` を名乗らせると、既存の run の行き先が変わります。
worker は、今はローカルの worker が処理している Simulator の fan-out を lease するようになります。
その結果、誰も Device Farm に送るよう頼んでいない run に課金が発生します。

そこで worker の `worker.yaml` に `kinds` のリストを加えます。`appium` のブロックと同じく、
このリストは `environment: devicefarm` のときだけ有効です。

```yaml
environment: devicefarm
kinds: [device, simulator]
```

既定値は `[device]` なので、既存の worker のトークンは変わりません。`simulator` を含めた worker は、
`kind:simulator` も名乗ります。宣言の場所を `worker.yaml` にするのは、`--capabilities` が `kind:` の
接頭辞を拒否し、ルーティングトークンは登録の時点で付くからです。

この方式には1つの妥協が残ります。Simulator の fan-out は、ローカルの worker と Device Farm worker の
どちらにも渡りえます。どちらで走るかは、先に lease した worker で決まります。run の来歴には
`workerEnvironment` がすでに記録され、レポートもその環境を示します。Simulator の fan-out をすべて
Device Farm で走らせたいオペレーターは、そのプラットフォームのローカルの Simulator worker を動かしません。

### 8. ドキュメントと workflow

[`docs/devicefarm.md`](../../docs/guides/device-cloud.md) には、iOS ターゲットの節の隣に iOS Simulator の節を
加えます。`docs/ja/` の対訳にも同じ節を加えます。Device Farm は iOS Simulator を従量制の
デバイス分単位でのみ課金します。新しい節は、この課金をジョブの予算の説明の横に記します。Device Farm worker が `kind:device` を名乗ると述べた
ルーティングの段落には、`kinds` による宣言を加えます。

手動の [`devicefarm.yml`](../../.github/workflows/devicefarm.yml) workflow には、Simulator ルートを
選ぶ入力を加えます。workflow の起動は `workflow_dispatch` だけのままで、マージの経路には乗りません。

### 基本原則との整合

| 原則 | 本項目での扱い |
|---|---|
| AI は判定しない | ルートはモデルを呼ばず、判定はテスト用マシンで `bajutsu run` が書く manifest から出ます |
| 決定性を第一にする | pool の検査と kind の拒否をアップロード前に済ませ、絞った capability はシナリオを最初に skip させます |
| アプリに依存しない | ルートを決めるのはターゲットの `runsOn.ios.kind` で、driver と runner は Device Farm を知りません |

ゲートは、メモリ上の Device Farm の fake で単位1から5と単位7を検証します。Simulator も AWS の
アカウントも要りません。

## 検討した代替案

### Simulator 用の runner を Appium のパッケージで運ぶ

パッケージは、[BE-0465](../BE-0465-serve-ui-device-farm-fan-out/BE-0465-serve-ui-device-farm-fan-out-ja.md) 以前の iOS ルートと同じく、runner の成果物を bundle の下に収めます。
テストタイプは `APPIUM_PYTHON` になります。この方式ではコピーの手順が要りません。ただし、iOS の
パッケージのコードが2つの構成に分かれます。概念実証で、Simulator での `XCTEST_UI` の run が独自の spec に
従うとわかったので、ルートは `XCTEST_UI` を使い続けます。

### 設定に Device Farm 用のキーを加える

`deviceType: virtual` のようなキーは、`runsOn.ios.kind` と食い違うおそれがあります。kind は、
すでに XCUITest の destination を決めています。食い違えば、Simulator を予約したうえで
`xcodebuild` の宛先が実機になってしまいます。キーが1つなら、食い違いは起きません。

### simctl の capability をすべて公開する

この方式なら、Simulator の capability の一覧を手元の Simulator と同じに保てます。しかし概念実証では、
ホスト上で `simctl pbcopy` が落ちました。クリップボードの step は run の途中で壊れ、決定性を第一とする
原則に反します。後続の項目が、手動の run で確かめた capability から順に絞り込みを外します。


### Android emulator を同じ項目で扱う

デバイスの選択の変更は、両方のプラットフォームに共通です。しかし Android のルートでは、上で挙げた
署名、runner、capability の作業が要りません。別の項目に分ければ、本項目のレビューを iOS に集中
できます。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 単位1：kind から `DEVICE_TYPE` の条件を導き、submitter の pool を検査する
- [x] 単位2：Simulator の run 向けに `ios_test_host` と Simulator の確認を生成する
- [x] 単位3：Simulator 用の runner とアプリをパッケージにし、アップロードのキーに kind を加える
- [x] 単位4：XCUITest の Simulator ルートが provider の準備状況の報告に従うようにする
- [x] 単位5：Device Farm の Simulator で、検証済みの `simctl` の capability を公開し、残りを絞る
- [x] 単位6：概念実証の結果を `docs/devicefarm.md` に記録する
- [x] 単位7：Device Farm worker の `worker.yaml` に `kinds` による宣言を加える
- [x] 単位8：ルートを両言語で文書化し、workflow に入力を加える

ログ：

- [#2755](https://github.com/bajutsu-e2e/bajutsu/pull/2755) — 単位 4 と 5。XCUITest の環境が `devicefarm-host` の準備状況の報告を受け取るように
  しました。準備済みの Simulator では、起動、ロケールの固定、アプリのインストールを行いません。消去、
  再起動、差し替えも行いません。`reinstall: clean` では、インストール済みのバンドルを複製して入れ直します。
  新しい設定の route `ios-managed-simulator` では、`clipboard`、`background`、`foreground`、
  `clearKeychain`、`deviceGroup` を外し、`erase`、`install`、`seedPhotos` を拒否します。provider ごとに
  capability を絞る仕組みがなかったため、この route をその仕組みとしました。
- [#2758](https://github.com/bajutsu-e2e/bajutsu/pull/2758) — 単位 1、2、3。Simulator のターゲットは `VIRTUAL` のデバイスを予約し、spec は
  `ios_test_host: macos_tahoe` を固定します。AWS のガイドが Simulator の run にこの host の明示を求め、
  `default` の対応表に Simulator の行がないためです。submit スクリプトは、別の種類のデバイスを予約する
  pool をアップロードの前に拒否します。互換性キーは kind を持つ設定ファイルをすでにハッシュしているので、
  変更は要りませんでした。実機の serve ルートも `PHYSICAL` を選ぶようになりました。
- [#2763](https://github.com/bajutsu-e2e/bajutsu/pull/2763) — 単位 6、7、8。Device Farm のワーカーの `worker.yaml` に `kinds` を加えました。既定は
  `[device]` で、`simulator` を挙げたワーカーは `kind:simulator` も広告します。手動の workflow には、
  macOS でビルドする `ios-simulator` のルートを加えました。プールは 1 つの種類のデバイスしか持てないので、
  このルートは専用の `DEVICEFARM_SIMULATOR_POOL_ARN` を読みます。`docs/devicefarm.md` には、Simulator の
  ターゲット、従量課金だけであること、概念実証の結果を記録しました。ワーカーは今も route のトークンを
  広告しないので、管理された route が拒否するシナリオは、ディスパッチではなく Device Farm のホストで止まります。

## 参考

- [AWS Device Farm now supports Android emulators and iOS simulators](https://aws.amazon.com/about-aws/whats-new/2026/11/device-farm-virtual-devices/)（2026-11-25）
- [Virtual devices](https://docs.aws.amazon.com/devicefarm/latest/developerguide/virtual-devices.html)（AWS Device Farm Developer Guide）
- [iOS custom test environments](https://docs.aws.amazon.com/devicefarm/latest/developerguide/custom-test-environments-hosts-ios.html)（AWS Device Farm Developer Guide）
- [Hosts for custom test environments](https://docs.aws.amazon.com/devicefarm/latest/developerguide/custom-test-environments-hosts.html)（AWS Device Farm Developer Guide）
- [Test spec reference and syntax](https://docs.aws.amazon.com/devicefarm/latest/developerguide/custom-test-environment-test-spec.html)（AWS Device Farm Developer Guide）
- [Apps in AWS Device Farm](https://docs.aws.amazon.com/devicefarm/latest/developerguide/apps.html)（AWS Device Farm Developer Guide）
- [BE-0235](../BE-0235-aws-device-farm-submitter/BE-0235-aws-device-farm-submitter-ja.md)：Device Farm の batch submitter
- [BE-0238](../BE-0238-ios-device-cloud-execution/BE-0238-ios-device-cloud-execution-ja.md)：デバイスクラウドでの iOS の実行
- [BE-0288](../BE-0288-ios-device-signing-batch-build/BE-0288-ios-device-signing-batch-build-ja.md)：batch ルート向けの実機署名ビルド
- [BE-0336](../BE-0336-serve-device-farm-bounded-fan-out/BE-0336-serve-device-farm-bounded-fan-out-ja.md)：serve から Device Farm への fan-out
- [BE-0465](../BE-0465-serve-ui-device-farm-fan-out/BE-0465-serve-ui-device-farm-fan-out-ja.md)：`XCTEST_UI` のパッケージ構成
- [BE-0484](../BE-0484-job-group-lease/BE-0484-job-group-lease-ja.md)：worker のジョブ間でのアップロードの共有
