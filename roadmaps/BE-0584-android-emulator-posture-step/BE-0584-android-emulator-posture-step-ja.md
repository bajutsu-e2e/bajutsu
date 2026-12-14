[English](BE-0584-android-emulator-posture-step.md) · **日本語**

# BE-0584 — setPosture ステップで Android のフォルダブルエミュレータの姿勢を再現する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0584](BE-0584-android-emulator-posture-step-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0584%22) |
| 実装 PR | [#2962](https://github.com/bajutsu-e2e/bajutsu/pull/2962) |
| トピック | プラットフォーム対応 |
| 関連 | [BE-0582](../BE-0582-iphone-duo-posture-step/BE-0582-iphone-duo-posture-step-ja.md), [BE-0212](../BE-0212-granular-device-control-capabilities/BE-0212-granular-device-control-capabilities-ja.md), [BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check-ja.md), [BE-0583](../BE-0583-toolchain-version-capability/BE-0583-toolchain-version-capability-ja.md) |
<!-- /BE-METADATA -->

## はじめに

[BE-0582](../BE-0582-iphone-duo-posture-step/BE-0582-iphone-duo-posture-step-ja.md) の
`setPosture` ステップを Android エミュレータにも広げます。横開きのフォルダブルエミュレータを、
名前付きの姿勢かヒンジ角度で開閉します。シナリオの YAML は、iPhone Duo シミュレータ向けと同じです。

対象は、ヒンジを 1 つ持つローカルエミュレータです（可動域は 0 度から 180 度）。Pixel Fold 系と
7.6in Foldable のプロファイルが該当します。実機、フリップ型と外折り型のプロファイル、テントと反転の
姿勢、背面ディスプレイモード、開閉をまたぐ動画は対象外です。

## 動機

Android のアプリは、フォルダブル端末の閉じた状態、半開き、開いた状態でレイアウトを変えるので、
それぞれで確認が必要です。現状の `setPosture` は Android で失敗します。adb の端末操作は
`UnsupportedAction` を送出し、事前検査もステップを拒否します。開いた画面を検証するには、人が
エミュレータのウィンドウでヒンジを動かすしかありません。

操作手段はエミュレータにすでにあります。コンソールの `sensor set hinge-angle0 <度>` でヒンジ
センサーを設定でき、`sensor get hinge-angle0` で読み戻せます
（[エミュレータのソース](https://android.googlesource.com/platform/external/qemu/+/refs/heads/emu-master-dev/android/android-emu/android/console.cpp)）。
角度の意味は iOS と同じなので、1 つのシナリオが両方のプラットフォームで使えます。

姿勢を変えるだけでは足りません。adb バックエンドは、画面が変わらないことを前提にしています。

- `AdbDriver` は `wm size` と `wm density` を一度だけ読み、実行の最後まで使います。
- `screencap` はディスプレイ ID を指定しないので、画面が 2 枚の端末では消灯側を撮る可能性があります
  （[screencap のソース](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/cmds/screencap/screencap.cpp)）。
- 端末を閉じると、デフォルトの「上にスワイプして続行」の設定ではロックされることがあります
  （[折りたたみ時のロック動作](https://source.android.com/docs/core/display/foldables/fold-lock-behavior-setting)）。

完成後は、Pixel Fold エミュレータで `setPosture: { pose: open }` を実行し、開いた画面の要素を
期待するシナリオが成功します。スクリーンショットの証跡には、どの姿勢でも点灯中の画面が写ります。

## 詳細設計

以下の事実は文書とエミュレータのソースから得たもので、実行して確認していません。そのため単位 1 を
最初に行います。

**単位 1：Mac で実測する。** Pixel Fold の AVD と 7.6in Foldable の AVD を 1 つずつ使い、
ウィンドウの有無の両方で調べて、*進捗* に記録します。

- ヒンジセンサーの設定だけでゲストの `cmd device_state print-state` が変わるか。状態名と切り替わる
  角度、開くときと閉じるときの差。
- 0、30、90、128、150、180 度の読み戻し値。
- 存在する物理ディスプレイ、点灯しているディスプレイ、固定の番号に頼らない判別方法。
- `wm size`、`wm density`、`uiautomator dump`、常駐サーバーが点灯中の画面に追従するか。
- 閉じた後も外側の画面でアプリを動かし続ける設定。
- アクティビティが再起動するか、`screenrecord` が開閉をまたいでどう振る舞うか。

7.6in のプロファイルでセンサーの設定がゲストに反映されない場合は、単位 2 でコンソールの
`posture` コマンドも併せて送ります。

**単位 2：姿勢を設定して読み戻す。** Android の `DeviceControl` は `_NoPosture` を置き換えます。
`set_posture` は `adb emu sensor set hinge-angle0` を送ります。`get_posture` は `sensor get` の
応答を解析します。エミュレータコンソールがない、AVD にヒンジがない、コンソールが `KO` を返す場合は、
理由を添えた `UnsupportedAction` を送出します。adb バックエンドは `deviceControl.posture` を
宣言し、`android-device` の経路はこの能力を除きます。能力の下限は、
[BE-0583](../BE-0583-toolchain-version-capability/BE-0583-toolchain-version-capability-ja.md) の
バージョン下限の表に行として追加します（`androidApi` が 31 以上で、`cmd device_state` が使えます）。
フォルダブルでないエミュレータは、Duo でないシミュレータと
同じく実行時に失敗します。

`targets.<name>.posture.strategy` は iOS の設定のままです。Android の経路は 1 つで、strategy を
読みません。ステップのモデルと 0 度から 180 度の範囲は変えません。

**単位 3：センサーではなくゲストの状態で待つ。** 待機は `wait_posture_settled` の 1 箇所のままにします。
コンソールは要求した角度をすぐに返すので、角度の確認だけでは古いレイアウトのまま成功します。
そこで `DeviceControl` に、ゲストが姿勢を反映したかを返す条件を追加します。iOS は常に真を返します。
Android は `device_state` の状態名を姿勢と照合し、0 度は `CLOSED`、180 度は `OPENED`、128 度は
`HALF_OPENED` を要求します。ほかの角度では、単位 1 でその角度と
移動方向について測った状態名を要求します。移動方向は、`set_posture` が先に現在の角度を読んで
判定します。角度が変わらない場合も、表の状態名を要求します。
方向はリース内で直前にヒンジを動かした向きとし、直前の移動がない場合はどちらの向きの状態名も
認めます。
状態名と境界値は単位 1 で確定します。角度が許容誤差内で、ゲストの条件が成り立ち、要素ツリーが
2 回の読み取りで一致すれば、ステップは成功します。固定の待ち時間は使いません。

**単位 4：閉じた後もアプリを前面に保つ。** Android の端末操作は、リース内で最初に姿勢を変える前に
折りたたみ時のロック設定を保存して変更します。姿勢を変えるたびに端末を起こし、キーガードを解除します。
リース終了時には、保存した設定と開始時のヒンジ角度を戻します。次のシナリオは元の状態の端末を
使えます。復元に失敗した場合は警告を記録し、判定は変えません（位置情報の模擬と同じ扱いです）。

**単位 5：画面情報のキャッシュを捨てる。** 姿勢を変えた後、`AdbDriver` は画面サイズ、表示倍率、
安定判定のキャッシュを破棄し、次に使うときに読み直します。

**単位 6：点灯中の画面を撮る。** 物理ディスプレイが 2 枚以上ある端末では、単位 1 で確認した方法で
点灯中のディスプレイを特定し、`screencap -d` に ID を渡します。姿勢を固定の番号に対応させることは
しません。ディスプレイが 1 枚の端末は今のコマンドのままです。動画は開閉に追従しないので、区間録画の
実行中に姿勢が変わった場合は警告を記録します。

**単位 7：テストと文書。** 応答の解析、能力の経路、待機条件、リース終了時の復元、キャッシュの破棄、
ディスプレイの選択を、adb の実行関数を差し替えたテストで確かめます。エミュレータは使いません。
`setPosture` のリファレンスと adb の内部設計のページを更新します。
`bajutsu/scenario_author_skill/references/` の写しも更新し、`make docs-reference` を実行します。2 つの AVD では、showcase のシナリオ 1 本を
手作業で確認します。

## 検討した代替案

- **`cmd device_state state` で状態を上書きする。** 実機のフォルダブルにも届く可能性があります。
  しかし、指定するのは角度ではなく AVD の型ごとに異なる状態 ID です。解除するまで上書きが残り、
  ヒンジセンサーも動きません。
- **コンソールの `fold`、`unfold`、`posture` を使う。** どれも姿勢ごとのデフォルト角度へ移るので、
  `angle` の指定を守れません。単位 1 の代替手段として残します。
- **両方の経路を strategy にする。** 手元で試せない端末向けに、実装と実測が倍になります。
- **`tent`、`flipped`、背面ディスプレイの姿勢を追加する。** iOS に対応する姿勢がないため、シナリオが
  プラットフォームに依存します。後続の項目で追加できます。
- **ロック解除と起床をシナリオに任せる。** 端末を閉じるシナリオのすべてに同じ解除手順が必要になり、
  手順の実行前に画面が消える場合もあります。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 単位 1：Mac で実測する
- [x] 単位 2：姿勢を設定して読み戻す
- [x] 単位 3：ゲストの状態で待つ
- [x] 単位 4：閉じた後もアプリを前面に保つ
- [x] 単位 5：画面情報のキャッシュを捨てる
- [x] 単位 6：点灯中の画面を撮る
- [x] 単位 7：テストと文書

単位 1 はウィンドウなしの Pixel Fold（API 34 と 35）と 7.6in Foldable（API 35）で実測しました。

| 項目 | 結果 |
|---|---|
| ヒンジセンサー単独の効果 | どちらのプロファイルも、0.3 秒以内に `cmd device_state print-state` が変わります。コンソールの `posture` コマンドは不要です。 |
| 状態と境界 | 30 度以下が `CLOSED`、150 度超が `OPENED`、その間が `HALF_OPENED` です。開くときと閉じるときで境界は同じです。150 度ちょうどは Pixel Fold では `OPENED`、7.6in Foldable では `HALF_OPENED` です。状態 ID はプロファイルごとに違い、名前は共通です。 |
| 読み戻し | コンソールは 128.7 や 200 を含め、指定した値をそのまま返します。ヒンジのない仮想デバイスは `KO` と答え、終了ステータスは 0 です。 |
| ディスプレイ | Pixel Fold は物理ディスプレイが 2 枚あり、`dumpsys display` の `state ON` が点灯中の画面です。ウィンドウなしの 7.6in Foldable は 1 枚で、サイズは変わりません。 |
| `wm size` と `uiautomator dump` | どちらも点灯中の画面に追従します。 |
| `screencap` | API 34 で `-d` を省くと、PNG の前に警告文が出てファイルが壊れます。 |
| アプリの前面維持 | どちらのイメージにも fold lock の設定はありません。閉じた後もアプリは resumed のままで、キーガードは出ません。 |
| 回転 | 内側の画面で固定した縦向きは、外側の画面では横向きになります。 |

ウィンドウありのエミュレータと Android 16 の fold lock は未計測です。開閉をまたぐ `screenrecord` と、API 33 の Pixel Fold も未計測です。API 33 のシステムイメージは、折りたたみのプロファイルに対応していません。

実装が *詳細設計* と異なる点は次のとおりです。

- 境界にヒステリシスがないため、直前に動かした方向は追跡しません。
- fold lock の設定は、キーがなくても書き込み、リース終了時に削除します。一度も変更していないデバイスにはキーがなく、ロックするデフォルトの動作になるのはそのときです。
- 開閉の後は、直前の向きを新しい画面の自然な向きに合わせて固定し直します。
- 手動の確認は showcase のシナリオではなく、システムの設定アプリで行いました。2 つの仮想デバイスですべての姿勢を通しています。

ログ：

- [#2962](https://github.com/bajutsu-e2e/bajutsu/pull/2962) で単位 1 から 7 を実装しました。

## 参考

- [エミュレータコンソール](https://developer.android.com/studio/run/emulator-console)（Android）：コンソールのコマンド。
- [Android CLI でのスクリーンショット](https://developer.android.com/google/play/requirements/screenshots-android-cli)（Android）：フォルダブルのディスプレイ ID とキーガードの扱い。
- [折りたたみに対応する](https://developer.android.com/develop/ui/compose/layouts/adaptive/foldables/make-your-app-fold-aware)（Android）：状態ごとのアプリからの見え方。
