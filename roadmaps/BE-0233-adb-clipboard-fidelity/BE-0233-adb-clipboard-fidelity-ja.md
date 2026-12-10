[English](BE-0233-adb-clipboard-fidelity.md) · **日本語**

# BE-0233 — adb クリップボードの実機での忠実性

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0233](BE-0233-adb-clipboard-fidelity-ja.md) |
| 提案者 | [@hirosassa](https://github.com/hirosassa) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0233") |
| 実装 PR | [#949](https://github.com/bajutsu-e2e/bajutsu/pull/949) |
| トピック | プラットフォーム対応 |
| 関連 | [BE-0211](../BE-0211-android-device-control/BE-0211-android-device-control-ja.md)、[BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci-ja.md) |
<!-- /BE-METADATA -->

## はじめに

[BE-0211](../BE-0211-android-device-control/BE-0211-android-device-control-ja.md) は、デバイス制御ファミリの
エミュレータ対応部分を、adb バックエンドに追加しました。対応部分は二つです。

- `setLocation`（`emu geo fix` 経由）
- クリップボード操作（`setClipboard` / `getClipboard` / `clearClipboard`。`cmd clipboard
  set/get/clear-primary-clip` を土台にしています）

バックエンドは、`DC_SET_LOCATION` と `DC_CLIPBOARD` の両方を capability として宣言しています。そのため、
操作ごとの preflight（[BE-0212](../BE-0212-granular-device-control-capabilities/BE-0212-granular-device-control-capabilities-ja.md)）は、クリップボードのステップとクリップボードの読み戻し assertion を
受け入れます。

クリップボードの側は、実機で動きません。google_apis API 34 のエミュレータイメージでは、`cmd clipboard
set/get-primary-clip` が `No shell command implementation` を返します。`clipboard` のシステムサービス自体は
存在し、`cmd -l` にも載ります。ただし、これらのビルダが叩くシェルコマンドのインタフェースを実装していません。
そのため、`setClipboard` は何も書き込まないまま黙って成功し、クリップボードの読み戻しは空を返します。

本項目は、宣言している `DC_CLIPBOARD` capability を実態に合わせます。方法は二つあります。

- 実機で動く仕組みで、クリップボードを操作する。
- capability を狭め、クリップボードのステップを assertion の時点で失敗させる代わりに、preflight で拒否する。

## 動機

バックエンドが宣言していながら実現できない capability は、宣言していない capability よりたちが悪いものです。
preflight（[BE-0212](../BE-0212-granular-device-control-capabilities/BE-0212-granular-device-control-capabilities-ja.md)）は、未対応のステップを使うシナリオを、実行の前に速く明確な理由で失敗させるために存在
します。そうでなければ、シナリオは実行の奥深くで、満たしようのない assertion に当たって失敗します。adb の
`DC_CLIPBOARD` は、この約束を裏切ります。

クリップボードに値を書き込んで読み戻しを検証するシナリオは、preflight を通過して実行に入ります。そのうえで、
`clipboard was ''` という assertion で失敗します。これは、バックエンドの制約ではなく、アプリの不具合のように
見えてしまいます。

このギャップが見えていなかったのは、[BE-0211](../BE-0211-android-device-control/BE-0211-android-device-control-ja.md) のクリップボード往復が、注入した **fake の `run`** に対してしか
実行されていなかったためです。`test_android_device_control.py` の `fake_run` は、文字列を dict に格納して返し、
デバイスには触れません。fake は、コマンドの**ビルダ**と委譲の配線を証明します。デバイスがそのコマンドを実際に
受け付けることは、証明しません。

このギャップは、[BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci-ja.md) のデバイス制御レーンのスライスを出荷する過程で、実機上で見つかりました
（[PR #934](https://github.com/bajutsu-e2e/bajutsu/pull/934)）。この PR は、クリップボードの側を落とし、
`setLocation` だけを出荷しています。

これは、一つのエミュレータイメージにとどまる問題ではありません。デバイス制御ファミリは、バックエンドを
またぐ面です。idb は `simctl` でフルセットを、adb はエミュレータ対応部分を担います。assertion の一種
（`clipboard`）は、読み戻しの動作に依存しています。`DC_CLIPBOARD` を「宣言しているのに壊れている」まま放置
すると、このツールをバックエンド非依存に保つ capability モデルへの信頼が損なわれます。

このモデルの土台は、`CLAUDE.md` の「platform is a backend」という前提です。この前提は、アプリごとの差異
（`targets.<name>`）を扱う原則 3 とは別のものです。原則 3 が扱うのは、バックエンドごとの非依存ではなく、
アプリごとの非依存です。

## 詳細設計

### 作業分解（MECE）

1. **実機のベースラインを確立する。** プロジェクトが対象とする API レベル（少なくとも CI レーンの x86_64
   API 34 とローカルの arm64 API 34）にわたって、シェル uid のプロセスが実際に駆動できるクリップボードの
   仕組みを見極めます。候補は次のとおりです。
   - `cmd clipboard` のサブコマンド
   - 生のパーセルによる `service call clipboard`
   - アプリ内の小さなレシーバへの broadcast

   どれが、どこで動くのかを記録します。ユニット 2 の判断が、一つのイメージの挙動ではなく証拠に基づくように
   するためです。

2. **判断する。修復か、狭めるか。** ユニット 1 に基づいて、次のどちらかを選びます。
   - *修復*：`cmd clipboard` のビルダを、実機で動く仕組みに置き換えます。`DeviceControl` のインタフェース
     （`set_clipboard` / `get_clipboard` / `clear_clipboard`）と `DC_CLIPBOARD` capability はそのままにして、
     シナリオに手を入れずに済ませます。
   - *狭める*：adb バックエンドの宣言する capability から `DC_CLIPBOARD` を外し、preflight がクリップボードの
     ステップを明確な理由で拒否するようにします。あわせて、adb の `DeviceControl` のクリップボードの
     メソッドが `UnsupportedAction` を送出するようにします。他の未対応の操作がすでに使っている、実行時の
     バックストップです。idb は capability を保ちます。

   判断は本項目に記録します。capability の面が変わる場合は、`DESIGN.md` と `docs/architecture.md` にも記録
   します（[BE-0113](../BE-0113-design-doc-realignment/BE-0113-design-doc-realignment-ja.md)）。

3. **選んだ方向を実装する。** `bajutsu/adb.py`、`bajutsu/platform_lifecycle.py`、`bajutsu/drivers/adb.py` に
   手を入れます。変更は adb バックエンドの内側にとどめ、バックエンドをまたぐ変更は生じさせません。

4. **fake だけでなく、デバイスに対してテストする。** 今回のギャップを捕まえられたはずのカバレッジを追加します。
   一つ目の選択肢は、起動したエミュレータで実際のクリップボード経路を実行するテストです。他の実機チェックと
   同じく、速い Linux ゲートには載せないようガードします。ユニット 2 で狭めた場合は、代わりにゲート内のテストを
   置きます。preflight が adb でクリップボードのステップを拒否し、メソッドが送出することを確認するテストです。
   fake ランナーのテストは残しますが、実機の証明の代わりにはしません。

5. **e2e レーンと整合させる。** 動作は、ユニット 2 の結果によって決まります。
   - ユニット 2 で*修復*した場合は、[BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci-ja.md) の `device_android` シナリオを拡張して、クリップボードを書き込み
     読み戻します。PR #934 が求めていた強い assertion です。復旧したカバレッジを [BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci-ja.md) に記録します。
   - *狭めた*場合は、`device_android` を `setLocation` だけのままにします。クリップボードのステップが adb では
     設計上未対応であることを記録します。

## 検討した代替案

- **現状のまま（宣言しているが壊れている）にする。** 却下します。preflight の約束に反し、実機ではアプリの
  不具合のように見えます。capability モデルの要点は、バックエンドごとに速く正直に失敗することにあります。
- **[BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci-ja.md) のレーン PR の中で直す。** 却下します。[BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci-ja.md) は CI の e2e レーンについての項目であり、adb の
  デバイス制御の実装そのものではありません。あそこでドライバに手を入れると、レーンをまたいでしまいます。
  変更は [BE-0211](../BE-0211-android-device-control/BE-0211-android-device-control-ja.md) の面に属するからです。そのため、レーン PR は `setLocation` だけを出荷し、クリップボードは
  本項目に先送りしました。
- **root 前提の `service call clipboard` によるクリップボード。** ユニット 1 と 2 の候補となる仕組みであって、
  ここでの判断ではありません。生のパーセル呼び出しは、API レベルやエンコーディングをまたぐと脆いものです。
  狭める選択肢より優先して採用する前に、ユニット 1 のベースラインが要ります。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] ユニット 1 — 対象の API レベル / ABI にわたって、実機のクリップボードのベースラインを確立する。
- [x] ユニット 2 — 修復か狭めるかを判断し、その判断を記録する（capability の面が変わる場合は
  DESIGN / architecture も）。
- [x] ユニット 3 — 選んだ方向を adb バックエンドの内側で実装する。
- [x] ユニット 4 — ギャップを捕まえられたはずの、実機（または preflight での拒否）のカバレッジを追加する。
- [x] ユニット 5 — 結果に合わせて [BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci-ja.md) の `device_android` レーンのシナリオを整合させる。

**ログ**

- ユニット 1（ベースライン、arm64 API 34 エミュレータ）：`cmd clipboard set/get-primary-clip` は
  `No shell command implementation` を返して exit 0 になります（黙って何もしません）。`service call
  clipboard` は `ClipData` のパーセルを手組みする必要があり、トランザクションコードは API レベルを
  またぐと変わり、`ClipboardService.checkAndSetPrimaryClip` を通るため脆く、採れません。shell uid の
  プロセスからはそもそもクリップボードに到達できません（Android 10 以降はフォアグラウンドのアプリと
  既定の IME に限られます）。この結果は ABI ではなくプラットフォーム実装に由来し、PR #934 が x86_64
  イメージで観測したものと一致します。
- ユニット 2（判断）：**修復**を選びました（狭めません）。シェルの手段がどれも動かないので、シナリオ
  実行中は対象アプリがフォアグラウンドにあることを使い、クリップボードをアプリの内側から操作します。
  これはアプリに組み込む一律の opt-in な SDK を活用する方式で、どのアプリも同じライブラリを埋め込む
  ため per-app の設定差ではなく、アプリ非依存を保ちます。iOS で BajutsuKit が通信捕捉に使うのと同じ
  モデルです。`DC_CLIPBOARD` は adb で宣言し続けます（idb のクリップボードが simctl に乗るのと同じく、
  協調するアプリがあればバックエンドが駆動できます）。capability モデルに関するこの整理は `DESIGN.md`
  §8 と `docs/architecture.md` / `docs/drivers.md` に記録しました（[BE-0113](../BE-0113-design-doc-realignment/BE-0113-design-doc-realignment-ja.md)）。
- ユニット 3（PR #949）：再利用可能なライブラリ `BajutsuAndroid/`（`BajutsuKit/` の Android 版）を
  新設し、クリップボードの `BroadcastReceiver` を置きました。`bajutsu/adb.py` が順序付き `am broadcast`
  で駆動し（両方向を base64 で運び、アプリにレシーバがなければ明確に失敗します）、
  `platform_lifecycle.android_device_control` が package を渡し、`drivers/adb.py` は `DC_CLIPBOARD` を
  維持します。
- ユニット 4：fast ゲートのテストで broadcast のビルダ、結果のパース（base64 と loud-fail）、fake の
  レシーバに対する往復、維持した capability と preflight の admit を確認します。実機では
  `device_android` のクリップボード読み戻しがローカルの arm64 API 34 エミュレータで通ります。
- ユニット 5（PR #949）：`device_android.yaml` にクリップボードの書き込みと読み戻しが戻りました
  （PR #934 が求めていた強い assertion です）。showcase の compose / views アプリは debug ビルドで
  レシーバを組み込みます。

## 参考

[BE-0211：Android のデバイス制御](../BE-0211-android-device-control/BE-0211-android-device-control-ja.md)、
[BE-0208：CI での Android 実機 e2e](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci-ja.md)、
[PR #934](https://github.com/bajutsu-e2e/bajutsu/pull/934)、
`bajutsu/adb.py`、`bajutsu/platform_lifecycle.py`、`bajutsu/drivers/adb.py`、
`bajutsu/capability_preflight.py`
