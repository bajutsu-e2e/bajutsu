[English](BE-XXXX-devicefarm-runson-device-selection.md) · **日本語**

# BE-XXXX — runsOn の条件で Device Farm のデバイスを選ぶ

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-XXXX](BE-XXXX-devicefarm-runson-device-selection-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **承認済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-XXXX%22) |
| トピック | デバイスクラウド実行 |
| 関連 | [BE-0336](../BE-0336-serve-device-farm-bounded-fan-out/BE-0336-serve-device-farm-bounded-fan-out-ja.md), [BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch-ja.md), [BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure-ja.md), [BE-0468](../BE-0468-runson-family-and-any-of/BE-0468-runson-family-and-any-of-ja.md), [BE-0469](../BE-0469-runson-destination-blocks/BE-0469-runson-destination-blocks-ja.md), [BE-0484](../BE-0484-job-group-lease/BE-0484-job-group-lease-ja.md), [BE-0518](../BE-0518-android-routes-and-kind-any/BE-0518-android-routes-and-kind-any-ja.md), [BE-0557](../BE-0557-devicefarm-ios-simulator/BE-0557-devicefarm-ios-simulator-ja.md) |
<!-- /BE-METADATA -->

## はじめに

本項目は、Device Farm の job がターゲットの `runsOn` 条件を守れるようにします。`runsOn` ブロックは、OS バージョンやモデルなど、run に必要なデバイスを指定します。現在の Device Farm provider は、条件を持つ job を submit の時点ですべて拒否します。本項目では、worker が AWS Device Farm のデバイス一覧を読みます。そして条件に合うデバイスから1台を予約します。デバイス上の run も同じ条件をもう一度確認します。予約した1台で満たせない条件を、引き続き拒否する点は変わりません。

この提案は [issue #2405](https://github.com/bajutsu-e2e/bajutsu/issues/2405) への回答です。

## 動機

OS バージョン、モデル、デバイスの family を固定するターゲットは、Device Farm で一切実行できません。provider はプラットフォームと kind だけでデバイスを予約するため、条件との一致を保証できないからです。そこで [BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure-ja.md) は、条件を無視せず拒否する方針を選びました。デバイスを選ぶ手段がなかった間は、この方針が正しいものでした。しかし Device Farm はこれらの属性でデバイスを選べます。現在の拒否は、クラウド側で可能な作業を止めています。

この不足は試行回数も無駄にします。[BE-0484](../BE-0484-job-group-lease/BE-0484-job-group-lease-ja.md) は `run-set` の job をプラットフォームで振り分けます。そのため条件を持つ job が Device Farm の worker に届き、submit で失敗して試行回数を1回消費することがあります。

本項目の出荷後に観測できる違いは次のとおりです。

- `runsOn.ios.os: "18"` を持つターゲットは、iOS 18 の Device Farm デバイスを使う。
- run が使ったバージョンは manifest に残る。
- 一覧のどのデバイスも条件を満たさなければ、upload の前に job が止まる。メッセージは条件と、Device Farm が返すバージョンやモデルを示す。
- Device Farm が守れない条件を持つ `run-set` の job は、Device Farm の worker に lease されない。

## 詳細設計

### 1台の予約で満たせる条件

Device Farm の job はデバイスを1台予約します（[BE-0336](../BE-0336-serve-device-farm-bounded-fan-out/BE-0336-serve-device-farm-bounded-fan-out-ja.md)）。一方で条件によっては複数の run が生まれ、run ごとに別のデバイスが必要になります（[`runs.py`](../../bajutsu/common/devices/runs.py)）。本項目は、run がちょうど1つになる条件だけを受け付けます。判定は core の純粋な関数1つに置き、サーバと worker の結論がずれないようにします。

| `runsOn` の条件 | Device Farm での扱い |
|---|---|
| `ios.os`、`android.apiLevel` | 両端のある範囲が1つのメジャーに収まる場合（`"18"`、`">=18.2 <19"`）と、片側が開いた範囲は受理 |
| `ios.os`、`android.apiLevel` | 両端のある範囲が2メジャー以上の場合と、開いた範囲との混在は拒否 |
| `ios.model` | モデル1つは受理し、2つ以上のリストは拒否 |
| `ios.family` | 優先順位のリストも含めて受理 |
| `ios.kind` | 単一の kind は現在と同じくターゲットの駆動方法を表し、2つ以上のリストと `any` は拒否 |
| `android.kind` | `device` は受理し、`emulator`、2つ以上のリスト、`any` は拒否 |
| `android.avd` | Device Farm の Android は実機なので拒否 |

片側が開いた範囲は、予約した1台で run を1つ作ります。ローカルのプールなら、保有するメジャーごとに run を作ります。

### デバイスの選び方

worker は条件を Device Farm のフィルタ演算子へ翻訳せず、自分でデバイスを照合します。

1. プロジェクトとプラットフォームを指定して `ListDevices` を呼ぶ。
2. ターゲットの kind で、全条件を満たすデバイスを残す。比較にはローカル実行と同じ規則を使い、バージョンの文法は [`version.py`](../../bajutsu/common/devices/version.py) に従う。iOS のバージョンは、ローカル実行の読み方に合わせて `major.minor` に切り詰める。
3. `family` の優先順位リストでは、デバイスがある最初の family を残す。`PHONE` は `iphone`、`TABLET` は `ipad` と読む。
4. 既存の `PLATFORM` と `DEVICE_TYPE` のフィルタに、残したデバイスの `ARN IN [...]` を加え、`maxDevices: 1` で `ScheduleRun` を呼ぶ。

割り当てるデバイスは、残した中から Device Farm が選びます。条件のない job は `ListDevices` を呼ばず、現在と同じ指定を送ります。worker の AWS ロールには `devicefarm:ListDevices` が必要です。

前節の表に照らす検査が、`_check_no_conditions` を置き換えます。`locale` と `seedPhotos` はデバイスの状態なので、引き続き許可します。

### 一致するデバイスや空きがない場合

| 状況 | 挙動 |
|---|---|
| 一覧のどのデバイスも条件を満たさない | upload の前に job を失敗させ、条件と Device Farm が返す値を示す |
| 一致するデバイスがすべて使用中 | run を schedule して、Device Farm の待ち行列で待つ |
| いずれかの上限を超えた | Device Farm の run を停止してから job を失敗させる |

1行目の扱いは、開いた範囲にも適用します。ローカルのプールは、そうした run を not applicable と記録します。Device Farm の job はシナリオ1つだけを持ち、ローカルのプールを持ちません。黙ってスキップすると、一度も実行されない条件が隠れます。

現在は、150分の上限1つが待ち時間と実行時間の両方を含みます。長く待つと、実行が途中で打ち切られます。本項目は待ち時間に専用の上限（同じく150分）を設けます。実行の上限は、`GetRun` の返す状態が待機を抜けた時点から数えます。

worker は `AVAILABILITY` フィルタを加えません。submit の時点で使用中のデバイスも、数分後には空くことがあるからです。

### API レベル

`ListDevices` が返すのは `14` のような Android のバージョンで、API レベルではありません。そこで core に、Android のバージョンから API レベルへの静的な表を置きます（`13` は33、`14` は34）。表が古くても誤ったデバイスを通さないよう、次の3つを守ります。

- 表にないバージョンのデバイスは対象外。不一致のメッセージがそのバージョンを示すので、欠落に気付ける。
- デバイス上の run は `ro.build.version.sdk` を読み、その数値で条件を確認する。表の行が誤っていれば job は失敗する。
- Android の新しいリリースは、通常の pull request で1行追加する。

1つのバージョン文字列が2つの API レベルにあたる場合（Android 12 と 12L）は、単位 1 で Device Farm の返す値を記録します。表には曖昧さのない読み方だけを残します。

### デバイス上の確認

パッケージ内の run は `devicefarm-host` 環境で動きます。[`remote_condition_problems`](../../bajutsu/common/config/preconditions.py) はこの環境をリモートとみなすため、現在は条件をすべて拒否します。本項目は、予約したデバイスを1台だけのプールとして扱います。run はデバイスの情報を読み、ローカル実行と同じように条件を照合します。条件を満たさないデバイスでは run が失敗します。

Device Farm で使う Android のターゲットは、現在と同じく `runsOn.android.kind: device` を宣言します。submit はこの値を読みませんが、端末上の run は読みます。[`_require_kind`](../../bajutsu/common/platform_lifecycle/environments/android/android_environment.py) が `emulator` のターゲットをそこで止めます。Device Farm の端末はすべて実機ですが、スキーマのデフォルト値は `emulator` だからです。`emulator` のターゲットの条件は、宣言の有無を問わず拒否します。

### iPhone 実機に対する条件

スキーマは、実機で動きうるターゲットの `ios.model` と `ios.os` を拒否します。実機には照合するプールがなかったからです。Device Farm はそのプールを提供します。本項目は単一の `kind: device` に限って読み込み時の規則を外し、実行時の拒否は残します。そのターゲットのローカルの run は、同じ理由でデバイス操作の前に失敗します。`any` と kind のリストには読み込み時の規則を残します。どちらも Device Farm が拒否する指定です。この変更がなければ、2つの条件は Device Farm の Simulator でしか使えません。

この変更の前提は、テスト用マシンが iPhone 実機の情報を読めることです。単位 1 で読めないと判明した場合は、この変更を取り下げます。その場合に限り、Device Farm は `family` を含む iPhone 実機への条件をすべて拒否します。worker も `kind: device` の family トークンを広告しません。条件はデバイス上でも確認するため、一覧の照合だけでは足りません。

### `run-set` の job の振り分け

デバイスクラウドの worker は、現在 family のトークンを広告しません。そのため `family` を指定する job は、この worker に届きません。`model`、`os`、`avd`、`apiLevel` を指定する job には、その条件を表すトークンが付きません。本項目は `match:` 接頭辞のトークンを追加し、ほかの接頭辞と同じく予約します。

| worker | 広告するトークン |
|---|---|
| `local` | `match:pool` |
| `devicefarm` | `match:catalog` と、`kinds` の各 kind の family トークン |
| `leased`、`appium` | どちらも条件を拒否するので、広告しない |

サーバは、iOS か Android のターゲットが条件を宣言する場合に限り、グループの job にトークンを要求します。web の job の振り分けは現在のままです。トークンは、条件を守れる環境を表します。2つ以上ある場合は any-of グループにします（[BE-0468](../BE-0468-runson-family-and-any-of/BE-0468-runson-family-and-any-of-ja.md)）。

| 条件を守れる環境 | 要求するトークン |
|---|---|
| ローカルのプールと Device Farm | `anyof:match:catalog\|match:pool` |
| ローカルのプールだけ（`android.avd` など） | `match:pool` |
| Device Farm だけ（iPhone 実機の `os` など） | `match:catalog` |
| どちらも不可 | 要求をステータス400で拒否 |

本項目より前の worker は `match:` トークンを広告しません。条件を持つ job は、トークンを持つ worker が現れるまで queue に残ります。この待ちは、文書化された[更新手順](../../docs/guides/self-hosting/operations.md#upgrade)（サーバが先、次に全 worker）のままで吸収できます。条件のない job の振り分けは、現在と変わらないままです。トークンは job に provider 名を書かないので、[BE-0484](../BE-0484-job-group-lease/BE-0484-job-group-lease-ja.md) の実行環境を指定しない要求は保たれます。

### 基本原則との整合

- **AI は判定しない**：選択と照合は通常のコードで行う。
- **決定性を最優先する**：条件は適用してデバイス上で確認するか、拒否する。無視はしない。
- **アプリに依存しない**：条件の置き場所は `targets.<name>` のまま。

### 作業分解

1. **AWS の事実確認**：実アカウントを使い、`ListDevices` が返すモデル名と OS の文字列、Simulator の区別方法を記録する。`ARN IN` の値の上限と、一致する全台が使用中の場合の挙動と、そのとき `GetRun` が返す状態も記録する。テスト用マシンが読めるデバイス情報、特に iPhone 実機の場合を確認する。以降の単位はこの結果に依存する。
2. **受理の判定と API レベルの表**：最初の表にあたる純粋な関数と、バージョンの表。
3. **一覧からの選択**：`DeviceFarmClient` への `ListDevices` の追加、照合、`ARN IN` の指定、不一致の失敗、上限到達時の停止。
4. **デバイス上の確認**：`devicefarm-host` の run が、1台のデバイスに条件を照合する。
5. **スキーマの規則**：iPhone 実機の拒否を、読み込み時から実行時へ移す。
6. **振り分け**：`match:` 接頭辞、worker のトークン、family トークン、グループの job の要求。
7. **ドキュメント**：デバイスクラウドのガイド、設定リファレンス、worker の振り分けの説明、用語集、生成リファレンス。

用語集：**device catalog**（`ListDevices` がプロジェクトに返すデバイス群）は、ドライバとプラットフォームのページに追加します。**match token**（worker の条件照合の方法を示す capability token）は、サーバと worker のページに追加します。

対象外は、job あたり複数台の予約、Device Farm での `kind: any` と kind のリスト、静的プールを使うスクリプト [`devicefarm_submit.py`](../../scripts/devicefarm_submit.py) の変更です。このスクリプトはプールと、デフォルトの worker 環境を使い続けます。そのため、このスクリプトの run では iPhone 実機への条件が拒否のままです。

## 検討した代替案

- **条件を `OS_VERSION`、`MODEL`、`FORM_FACTOR` のフィルタに翻訳する。** issue が提案する対応付けで、`ListDevices` の呼び出しは不要になる。しかしフィルタはすべて同時に満たす条件になるため、`||` の範囲を表せない。優先順位のリストも表せない。さらに Device Farm の比較が、各条件の2つ目の定義になる。
- **Bajutsu 側で空きを待つ。** worker が schedule の前に `ListDevices` で空きを確認し続ける。Device Farm にはすでに run の待ち行列があり、二重の待ち行列になる。
- **一致する全台が使用中なら失敗させる。** job の結果が submit した時刻に左右され、再試行は利用者の負担になる。
- **条件の組ごとに Device Farm の run を作る。** 2メジャーの範囲は、1つの job で run を2つ schedule する。1つの job が判定を2つ持つことになる。後続の項目で追加できる。
- **サーバが組ごとに job を作る。** サーバはデバイス一覧を読む必要があるが、AWS のロールを持たない（[BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch-ja.md)）。
- **API レベルの表を利用者が設定に書く。** 表は Android の事実であり、個別のアプリの差ではないので、設定に置く理由がない。
- **iPhone 実機のスキーマ規則を残す。** 変更は小さくなるが、`ios.os` は Simulator でしか使えない。実機の OS バージョン固定は、デバイスクラウドを使う主な理由の1つである。
- **条件のフィールドごとにトークンを作る。** worker は `ios.os` などを広告する。守れるかどうかは値で決まるため、フィールド名では足りない。
- **すべての条件を拒否し続ける。** [BE-0484](../BE-0484-job-group-lease/BE-0484-job-group-lease-ja.md) はその範囲内でこの状態を受け入れた。条件を持つターゲットはローカル専用のままになる。
- **条件の組ごとに静的な device pool を作る。** pool は保有する全台で実行するため、[BE-0336](../BE-0336-serve-device-farm-bounded-fan-out/BE-0336-serve-device-farm-bounded-fan-out-ja.md) の1台という枠に反する。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [ ] 単位 1 — AWS での事実確認
- [ ] 単位 2 — 受理の判定と API レベルの表
- [ ] 単位 3 — 一覧からの選択
- [ ] 単位 4 — デバイス上の確認
- [ ] 単位 5 — スキーマの規則
- [ ] 単位 6 — 振り分け
- [ ] 単位 7 — ドキュメント

## 参考

- [Issue #2405](https://github.com/bajutsu-e2e/bajutsu/issues/2405)
- [AWS Device Farm `DeviceFilter`](https://docs.aws.amazon.com/devicefarm/latest/APIReference/API_DeviceFilter.html)
- [`device_farm_batch_provider.py`](../../bajutsu/serve/batch_provider/device_farm_batch_provider.py)
- [`_functions.py`](../../bajutsu/common/cloud/devicefarm/_functions.py)
- [`capabilities.py`](../../bajutsu/serve/capabilities.py)
- [`ios.py`](../../bajutsu/common/config/schema/platform/ios.py)
- [BE-0336](../BE-0336-serve-device-farm-bounded-fan-out/BE-0336-serve-device-farm-bounded-fan-out-ja.md)
- [BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch-ja.md)
- [BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure-ja.md)
- [BE-0468](../BE-0468-runson-family-and-any-of/BE-0468-runson-family-and-any-of-ja.md)
- [BE-0469](../BE-0469-runson-destination-blocks/BE-0469-runson-destination-blocks-ja.md)
- [BE-0484](../BE-0484-job-group-lease/BE-0484-job-group-lease-ja.md)
- [BE-0518](../BE-0518-android-routes-and-kind-any/BE-0518-android-routes-and-kind-any-ja.md)
- [BE-0557](../BE-0557-devicefarm-ios-simulator/BE-0557-devicefarm-ios-simulator-ja.md)
