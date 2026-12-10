[English](BE-0469-runson-destination-blocks.md) · **日本語**

# BE-0469 — runsOn を実行先ごとにまとめ、シナリオの runsOn を廃止する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0469](BE-0469-runson-destination-blocks-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0469") |
| 実装 PR | [#2235](https://github.com/bajutsu-e2e/bajutsu/pull/2235)（単位 1〜3） |
| トピック | Driver & backend architecture |
<!-- /BE-METADATA -->

## はじめに

ターゲットの `runsOn` は、そのターゲットを実行できる場所を限定します。本項目は、この限定を実行先ごとに
`runsOn.ios`、`runsOn.android`、`runsOn.browser` へまとめます。ブラウザのブロックは、すでに実行先を
名指ししています。iOS と Android のフィールドは、現在その隣にむき出しで並んでいます。

あわせて、シナリオから `preconditions.runsOn` を取り除きます。実行できる場所はターゲットが持つ性質だからです。
シナリオのデバイス状態（`locale`、`seedPhotos`）は `preconditions.device.ios` に移します。

移るフィールドで意味の変わるものはありません。ターゲットが書く条件はどれも、新しいパスから現在と同じように
デバイスを照合します。シナリオ自身の条件には、新しいパスがありません。代わりに、シナリオが名指しする
ターゲットに書きます。

## 動機

`runsOn` の形には一貫性がありません。`runsOn.browser` はブラウザを明示的に名指ししますが、
`runsOn.model` はどのプラットフォームかを言わずにモバイルデバイスを暗に指します。`runsOn.os: "18"` を
読んだ人は、ターゲットの `platform` を見てはじめて、この範囲が iOS のものだとわかります。

この隙間は、プラットフォームがフィールドを足すたびに広がります。対になる提案「runsOn で iOS の
デバイスファミリーと、デバイスやブラウザの種類の集合を指定できるようにする」は、2 つ足します。
実行先ごとにまとめれば、各フィールドが何を限定するかを自ら示します。`runsOn.ios.os` は iOS のバージョン、
`runsOn.browser.engine` はブラウザと読めます。

シナリオの `preconditions.runsOn` は、2 つの関心事を混ぜています。実行できる場所はターゲットの性質ですが、
シナリオはそれをフィールド単位で上書きできます。このリポジトリでこのブロックを使うシナリオは、条件を
1 つも書いていません。デモのシナリオ 4 本が書いているのは `locale` か `seedPhotos` です。どちらも
実行場所の限定ではなく、デバイスの状態です。

さらに上書きには、互いに排他な 2 つのフィールドをターゲットが得るたびに、層をまたぐ規則が要ります。
シナリオのブロックは、ターゲット自身の検証の後に平らな条件として畳み込まれるからです。
シナリオのブロックを取り除けば、「どこで」を言う場所は 1 つになります。デバイス状態には、それを名乗る
ブロックができます。

出荷後に確かめられる結果は具体的です。config の `runsOn` のフィールドはすべて実行先のキーの下に並びます。
`bajutsu config schema` は、各プラットフォームの限定を 1 つのブロックで示します。リポジトリのシナリオに
`runsOn` は残りません。旧書式は、置き換え先のパスを示して読み込みに失敗します。

## 詳細設計

### `runsOn` の形

各ターゲットが書く実行先のブロックは、多くても 1 つです。現在、iOS、Android、web の各プラットフォームは
実行先を 1 つだけ許し、`fake` は 1 つも許しません。

| プラットフォーム | ブロック | フィールド |
|---|---|---|
| iOS | `runsOn.ios` | `model`、`os`、`kind`、`locale`、`seedPhotos` |
| Android | `runsOn.android` | `avd`、`apiLevel` |
| web | `runsOn.browser` | `engine`、`version`、`emulate` |
| fake | なし | なし |

`platform` と `runsOn` は別のことを表します。`platform` はテストするアプリの種類を名指しします。
アプリの渡し方（`app.id` か `app.url` か）と、アプリを動かすドライバーも、`platform` が決めます。
`runsOn` は、そのアプリを実行できる場所を限定します。

現在はどのプラットフォームでも両者が一致しますが、一致する必要はありません。iOS Simulator のモバイル
Safari で動く web アプリは、`platform: web` で実行先が iOS です。Flutter のアプリなら、iOS と Android の
両方で動きます。そこでローダーは、2 つの名前が等しいかではなく、組が許されたものかを確かめます。

許される組は、上の表でブロックを名指しする 3 行です。`fake` には実行先がないので、`fake` のターゲットでは
どの実行先のキーも失敗します。たとえば `runsOn.browser` を書いた `platform: ios` のターゲットも失敗し、
エラーは `ios` が許す実行先を示します。後の提案は、`runsOn` の形を変えずにプラットフォームの実行先を
広げられます。

チームのデフォルト値は、[BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure-ja.md) が置いた `defaults.platforms.<platform>.runsOn` にとどまります。
それぞれの値は、そのプラットフォームの実行先のブロックを持つようになります。

[BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure-ja.md) は、
ターゲットの階層でプラットフォーム名をキーにする案を退けています。その案では `targets.web.web:` のように
同じ語が二重になり、キーが `platform` の代わりを務めていました。

本項目のキーは、1 段下の `runsOn` の内側にあります。`runsOn.browser` と同じく、実行される場所を名指しします。
キーは `platform` の代わりを務めません。`app` と `driver` の形を決めるのは、引き続きプラットフォームです。

`locale` と `seedPhotos` は、当面 iOS のフィールドと一緒に移します。どちらも実行場所の限定ではなく、
デバイスの状態です。ターゲットのデバイス状態を `runsOn` から外すかどうかは、別の提案で決めます。
本項目が移すのは、シナリオのデバイス状態だけです。

### シナリオは `runsOn` を書かない

`preconditions.runsOn` は、シナリオのスキーマから外れます。2 種類のフィールドは、それぞれ別の道をたどります。

- **条件**（`model`、`os`、`avd`、`apiLevel`、`browser.engine`、`browser.version`）には、シナリオ側の
  置き換え先がありません。iPad が必要なシナリオは、`targets: [app-ipad]` のように iPad で動くターゲットを
  名指しします。条件は、実行先についてのほかの限定と同じ場所にとどまります。リストや範囲で run を倍増
  させていたシナリオは、そのリストや範囲を書いたターゲットから同じ run を得ます。
- **デバイス状態**（`locale`、`seedPhotos`）は、`preconditions.device.ios` に移ります。意味は変わりません。
  シナリオの locale はターゲットのものを置き換え、異なるときはコールドリスポーンを強制します
  （[BE-0320](../BE-0320-ios-system-alert-locale-determinism/BE-0320-ios-system-alert-locale-determinism-ja.md)）。
  シナリオの `seedPhotos` はターゲットのリストを置き換え、有効な `run.erase` を必要とします。

シナリオのブロックがなくなると、`bajutsu/common/devices/runs.py` の `form_target_runs` に届く条件は、
`--browser` フラグを除けばターゲットのものだけになります。`bajutsu/common/config/preconditions.py` の
`effective_conditions` は、シナリオを畳み込まなくなります。`runs_on_problems` は、新しいデバイスの
ブロックの検査に置き換わります。複数のターゲットを持つシナリオは、従来どおり各ターゲットの run の
すべての組み合わせを実行します。

### 既存の config とシナリオの移行

旧書式は読み込みに失敗し、キーの移り先を示します。[BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure-ja.md) が自身の移動で採ったのと同じ方法です。
ローダーが両方の書式を受け付けることはないので、config の書き方は常に 1 通りです。

| 旧キー | 新キー |
|---|---|
| `runsOn.model`、`os`、`kind`、`locale`、`seedPhotos` | `runsOn.ios.<同じフィールド>` |
| `runsOn.avd`、`apiLevel` | `runsOn.android.<同じフィールド>` |
| `runsOn.emulate` | `runsOn.browser.emulate` |
| `preconditions.runsOn.ios.locale`、`seedPhotos` | `preconditions.device.ios.<同じフィールド>` |
| `preconditions.runsOn.<プラットフォーム>.<条件>` | その条件を書いたターゲット |

### 実行先ごとの書き方

```yaml
targets:
  app-sim:                     # Simulator
    platform: ios
    app: { id: com.example.app }
    runsOn:
      ios: { model: "iPhone 16", os: "18" }

  app-device:                  # 実機（--udid で渡す）
    platform: ios
    app: { id: com.example.app }
    runsOn:
      ios: { kind: device }

  site:                        # ブラウザ
    platform: web
    app: { url: https://example.com }
    runsOn:
      browser: { engine: firefox, emulate: "iPhone 15" }
```

シナリオは必要なターゲットを名指しし、デバイスの状態は `preconditions.device` に書きます。

```yaml
targets: [app-sim]
preconditions:
  device:
    ios: { locale: ja_JP }
```

### スキーマとドキュメント

- `bajutsu/common/config/schema/platform/` のプラットフォームの registry は、各プラットフォームの
  `runsOn` のモデルを実行先のキーで包みます。`emulate` は `WebRunsOn` から `browser` のブロックへ移ります。
- シナリオのスキーマから `preconditions.runsOn` を外し、`preconditions.device.ios` を加えます。
- `bajutsu config schema` は、実行先のブロックを出力します。
- [設定](../../docs/reference/config.md)と英語版には、新しい形、移行の表、
  例を載せます。[CLI](../../docs/reference/cli.md)からは、シナリオの `runsOn` の節を外します。
  [シナリオ](../../docs/reference/scenario/README.md)のシナリオのスキーマからは、`preconditions.runsOn` の項目群を
  外します。どちらも英語版を一緒に変えます。[アーキテクチャ](../../docs/internals/architecture.md)では、
  `common/config/` の行を更新します。
- [run-loop](../../docs/internals/run-pipeline.md)と `demos/showcase/SPEC.ja.md` は、地の文で
  `preconditions.runsOn.ios.locale` か `seedPhotos` を挙げているので、新しいパスに書き換えます。
  `docs/run-loop.md`、`demos/showcase/SPEC.md`、`roadmaps/BE-0430-ios-cross-app-ui-control-feasibility/misc/ios-home-screen-widget-feasibility.md`
  も同様です。

### 原則との整合

run に LLM は入らず、照合の方法が変わる条件もありません。本項目はフィールドを新しいパスへ移し、
上書きを 1 つ取り除くだけです。差異はすべて config に、ターゲットごとに 1 か所にとどまります。

### 対象外

- ターゲットのデバイス状態（`locale`、`seedPhotos`、`emulate`）を `runsOn` から外すこと。置き場所は
  別の提案で決めます。
- モバイル Safari で動く web アプリのような、実行先を複数持つプラットフォーム。本項目はプラットフォームごとに
  実行先を 1 つに保ち、増やす余地を残します。
- デバイスファミリーや実行環境の種類の集合のような、新しい条件。対になる提案「runsOn で iOS の
  デバイスファミリーと、デバイスやブラウザの種類の集合を指定できるようにする」が、この形の上に
  加えます。

### 作業分解

1. **実行先のブロック。** 各プラットフォームの `runsOn` のモデルを `ios`、`android`、`browser` で包みます。
   `platform` がキーを許すかを確かめ、プラットフォームごとのチームのデフォルト値を受け取り、`emulate` を
   `browser` の下へ移します。旧キーごとに、新しいパスを示して失敗させます。
   `unpack_conditions`（`bajutsu/common/devices/runs.py`）が読み飛ばすデバイス状態と駆動方式の
   リストも、フィールドと一緒に 1 段下へ移します。呼び出し元である Device Farm の
   `_check_no_conditions`（`bajutsu/serve/batch_provider/device_farm_batch_provider.py`）は、生の
   `runsOn` のブロックを読むので、合わせて移します。`demos/` の config とテストのフィクスチャを
   書き換え、JSON Schema の出力も広げます。
2. **シナリオのブロック。** `preconditions.runsOn` を外し、`locale` と `seedPhotos` のために
   `preconditions.device.ios` を加えます。旧ブロックは、フィールドごとの置き換え先を示して失敗させます。
   `effective_conditions` からシナリオの畳み込みを、`_check_no_conditions` からシナリオの分岐を外します。
   デバイス状態を書いているデモのシナリオ 4 本も書き換えます。
3. **ドキュメント。** 上記の日英ドキュメントと地の文のページに、新しい形、移行の表、例を載せます。

各ユニットが自分のテストを持ちます。許される組の規則、移行メッセージのそれぞれ、デバイスのブロックの
置き換えの意味です。

## 検討した代替案

| 代替案 | 退けた理由 |
|---|---|
| `runsOn` を平らなままにする | `runsOn.browser` は実行先を名指しするのに、`runsOn.model` はプラットフォームを言わずにモバイルデバイスを暗に指します。フィールドが増えるたびに、形の一貫性が失われます。 |
| web のブロックのキーを `runsOn.web` にする | ページを動かすものではなく、プラットフォームを名指しすることになります。`runsOn.browser` はすでに実行先を名指ししており、iOS と Android のキーもそれに倣います。 |
| シナリオの `runsOn` を残し、層をまたぐ規則を足す | 実行できる場所はターゲットの性質です。上書きには排他なフィールドの組ごとに規則が要り、このリポジトリでのブロックの実際の用途はデバイス状態でした。 |
| `platform` を廃止し、`runsOn` のキーから推定する | `platform` はテストするアプリを、`runsOn` は実行先を表し、モバイル Safari の web アプリが示すとおり両者は異なりえます。推定にすると `runsOn` がキーちょうど 1 つの必須項目になり、「どの iOS デバイスでもよい」にも空のブロックが要り、fake プラットフォームにもキーが要ります。 |
| 旧書式を猶予期間だけ受け付ける | ローダー、JSON Schema、ドキュメントに 2 つの書き方が並びます。新しいキーを示して読み込みが失敗すれば、config は 1 回の編集で移れます。 |
| ターゲットのデバイス状態も同じ項目で `runsOn` から出す | デバイス状態の置き場所は別の判断であり、合わせるとこの破壊的変更が大きくなります。シナリオのデバイス状態をいま移すのは、シナリオのブロックを取り除くと置き場所がなくなるからです。 |

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] ユニット 1: 実行先のブロック
- [x] ユニット 2: シナリオのブロック
- [x] ユニット 3: ドキュメント

### ログ

- [#2235](https://github.com/bajutsu-e2e/bajutsu/pull/2235)（単位 1〜3）：項目全体を 1 つの変更で入れました。
  - 各プラットフォームの `runsOn` のモデルは、許す宛先ごとに 1 つのフィールドを持つグループになりました。共通の基底 `RunsOnGroup` の事前検証が、直下に書いたキーには移動先の宛先を示します。それ以外のキーには、プラットフォームが許す宛先を示します。そのため、組み合わせの規則のために別の対応表を持つ必要はありません。`defaults.platforms.<platform>.runsOn` にも、同じ検査をかけます。
  - 内部の条件のキー（`model`、`os`、`avd`、`apiLevel`、`browser.engine`、`browser.version`）は変えていません。そのため、run の座標、ラベル、flakiness のキーは変わりません。メッセージは、新しい補助関数 `condition_path` で `runsOn` のパスを表示します。
  - シナリオの `runsOn` は、`preconditions.device.ios` に置き換えました。`effective_conditions` はシナリオを重ねなくなり、`runs_on_problems`、`scenario_conditions`、`scenario_runs_on_schema` も削除しました。保存済みの run の `preconditions.runsOn` は、読み込み時に iOS のデバイス状態を `device.ios` に移し、条件を捨てます。
  - 仕様からのずれ：iOS のターゲットを動かさないシナリオの `device.ios` は、以前の動かさないプラットフォームの `runsOn` と同じく効果を持ちません。Device Farm の拒否メッセージは、ターゲットの条件を `runsOn.ios.model` のように `runsOn` の下のパスで示します。

## 参考

- [BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure-ja.md)：本項目が形を変える `runsOn` のグループと、シナリオの `runsOn`。
- [BE-0320](../BE-0320-ios-system-alert-locale-determinism/BE-0320-ios-system-alert-locale-determinism-ja.md)：意味ごと `preconditions.device.ios` に移るシナリオの locale。
- `bajutsu/common/config/schema/platform/` と `bajutsu/common/config/preconditions.py`：本項目が変えるスキーマと、シナリオの畳み込み。
