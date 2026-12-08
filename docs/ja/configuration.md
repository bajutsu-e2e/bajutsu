[English](../configuration.md) · **日本語**

# 設定、ターゲットのオンボーディング、doctor

ツール本体はアプリ非依存です。アプリ固有の差分はすべて config に置くので、同じバイナリと同じドライバで複数のターゲットを実行できます。ターゲットを追加するときは `targets.<name>` を 1 つ加えるだけです。

実装: `bajutsu/common/config/resolve.py`（解決） · `bajutsu/common/doctor.py`（規約充足度スコア）。config はリポジトリのルートには同梱されていません。`--config`（既定のファイル名は `bajutsu.config.yaml`）で渡します。デモにはすぐ動くものが同梱されています（例: [`demos/showcase/showcase.config.yaml`](../../demos/showcase/showcase.config.yaml)（iOS）、[`demos/web/demo.config.yaml`](../../demos/web/demo.config.yaml)（web））。

関連: [concepts のアプリ非依存](concepts.md#6-アプリ非依存差分は-config-に寄せる) · [drivers](drivers.md) · [scenarios](scenarios.md)

---

## 設定の階層（defaults × targets）

`bajutsu.config.yaml` は 3 層で構成されています。値の解決順は **既定 < テンプレート < ターゲット < シナリオ** で、テストに近い方が優先されます。テンプレートは省略でき、ターゲットが名前を挙げたときだけ間に入ります（[後述](#テンプレートtemplatesbe-0471)）。

ターゲットが受け付けるキーは 11 個です。各キーは 1 つの目的の設定をまとめます（[BE-0452](../../roadmaps/BE-0452-target-config-restructure/BE-0452-target-config-restructure-ja.md)）。`platform` はすべてのターゲットで必須です。ローダは 11 個以外のキーをエラーにし、ターゲットが受け付けるキーを列挙します。以前のリリースの平坦なキー（`bundleId` や `appPath` など）は読まずに拒否します。

`run` グループは [BE-0473](../../roadmaps/BE-0473-config-run-group-and-interrupts/BE-0473-config-run-group-and-interrupts-ja.md) で廃止されました。ターゲット、`defaults`、`defaults.platforms.<platform>` のいずれにも書けません。各フィールドは、同じ問いにすでに答えているグループへ移りました。まだ `run` と書いた config は読み込みに失敗し、エラーメッセージが含まれる各フィールドの移行先を示します。

| 旧キー | 移行先 |
|---|---|
| `run.erase: true` | `subject.reinstall: erase` |
| `run.network`、`run.visualCompare`、`run.secrets` | `evidence.collectNetwork`、`evidence.visualCompare`、`evidence.secrets` |
| `run.systemAlertHandling` | `hooks.interrupts` に、ルールごとに `choice` を付けた `- systemAlert: <prompt>` のエントリを 1 つずつ書きます（[後述](#システムアラートと-tipkithooksinterrupts)） |
| `run.tipKitHandling: true` | `hooks.interrupts` の `- tipKit: dismiss` |
| `run.ignoredSettings` | `runsOn.ignoredSettings`（[後述](#環境ごとの設定runsonignoredsettingsbe-0467)） |

[`subject`](glossary.md#subject) グループは、[BE-0470](../../roadmaps/BE-0470-subject-group-rename/BE-0470-subject-group-rename-ja.md) までは `app` という名前でした。ターゲット、テンプレート、`defaults.platforms.<platform>` のどこかにまだ `app` と書いた config は、読み込みに失敗し、エラーメッセージが移行先の `subject` を示します。グループの中のフィールド名は変わらないので、キーの名前を書き換えるだけで移行できます。

| キー | 目的 | 形が `platform` で変わるか |
|---|---|---|
| `platform` | ターゲットを駆動する backend。`ios`、`android`、`web`、`fake` のいずれかです | — |
| `subject` | テスト対象（アプリまたはサイト）。識別子、ビルドと起動の方法、準備完了の判定、id の規約を持ちます | 変わります |
| `runsOn` | ターゲットを動かす場所。宛先ごとのブロックに、デバイスの条件とデバイスの状態を持ちます | 変わります |
| `driver` | Bajutsu がターゲットを駆動する方法 | 変わります |
| `services` | run が依存するサービス。run が起動するものと、run が接続するものの両方を含みます | 変わりません |
| `hooks` | すべてのシナリオを包むステップと、途中で現れたときに run が自動で片付けるもの | 変わりません |
| `evidence` | run が残すもの、その比較方法、マスクするもの | 変わりません |
| `paths` | ファイルの置き場所 | 変わりません |
| `ai` | AI 経路を担うプロバイダ | 変わりません |
| `renderSettle` | 描画された画面の静止を判定する閾値（[下記](#render-settle)） | 変わりません |
| `cycleSettle` | 繰り返す画面を settled とみなす条件（[下記](#cycle-settle)） | 変わりません |

`bajutsu config schema` は、このファイルの JavaScript Object Notation（JSON）Schema を出力します（[cli](cli.md#config-schema)）。スキーマの各ターゲットは、`platform` をキーにした `oneOf` です。そのため、エディタはターゲットが指定したプラットフォームのキーを補完できます。

```yaml
defaults:                         # 全ターゲット共通の既定
  evidence:
    capture: [screenshot.after, elements, actionLog]
    redact:  { headers: [Authorization, Cookie], fields: [token, password] }
    secrets: [LOGIN_PASSWORD]     # ${secrets.X} に使える環境変数名（実値は証跡でマスク）
  ai:      { provider: api-key, keyEnv: ANTHROPIC_API_KEY }   # AI 経路のプロバイダ / モデル / エンドポイント / キー（下記）
  platforms:                      # プラットフォームで形の変わるグループを、プラットフォームごとに置く
    ios:
      runsOn: { ios: { locale: en_US } }
reservedNamespaces: [auth, nav]   # チーム共通: 共有フロー / コンポーネントの id 契約（情報用）

targets:
  showcase-swiftui:               # ← --target showcase-swiftui で選択
    platform: ios
    subject:
      id: com.bajutsu.showcase.ios.swiftui
      path: ios/swiftui/build/Showcase.app     # 存在すれば各シナリオの前にインストール
      build: make swiftui-build                # path を必要なときにビルドするコマンド
      launch: { env: { SHOWCASE_UITEST: "1" } }
      startWhen: { exists: { id: [stable.row.1, stable_row_1] } }
      idNamespaces: [stable, horse, search, log, notice, perm, sys, net]
    driver:
      runner: { testRunner: ../../BajutsuKit/Runner/build/dd/Build/Products/BajutsuRunner.xctestrun }
    hooks:
      interrupts:
        - systemAlert: notifications           # 通知のプロンプトに答える。--no-system-alert-handling でガードごとオフ
          choice: grant
        - tipKit: dismiss                      # iOS 専用: 操作をブロックする TipKit の tip を閉じる（ビルトイン既定はオフ）
    paths: { scenarios: scenarios }            # このターゲットのシナリオディレクトリ（run が読み、record が書く）

  web:                            # web ターゲット（Playwright backend）は URL で指定する
    platform: web
    subject: { url: "http://127.0.0.1:8787/index.html" }
    runsOn:
      browser:
        kind: chromium                         # chromium / chrome / edge / firefox / webkit。--browser が実行ごとに上書き
        emulate: iPhone 13                     # 省略するとデスクトップのコンテキスト。それ以外は Playwright のデバイスプリセット
        # viewport: { width: 768, height: 1024 }  # このサイズのデスクトップのコンテキスト。プリセットとは併用できない
        # deviceScaleFactor: 1                    # コンテキストのデバイススケール。プリセットとは併用できない
    driver:
      headless: true                           # false でブラウザを画面に表示。--headed が実行ごとに上書き
      # idAttributes: [data-testid, id]        # 要素の名前として読む HTML 属性。先に見つかったものを使う（BE-0543）
    hooks:
      beforeRun:
        - { name: server, cmd: "./scripts/serve-demo.sh", timeout: 30 }   # :8787 が応答したら終了する
      afterRun:
        - { cmd: "./scripts/stop-demo.sh" }
    paths: { scenarios: demos/web/scenarios }
```

4 つのグループは、形がプラットフォームで変わります。各プラットフォームがこれらのグループのモデルを登録するので、別のプラットフォームが受け付けるキーは未知のキーとしてエラーになり、エラーは受け付けるフィールドを列挙します。

| グループ | iOS | Android | Web |
|---|---|---|---|
| `subject` | `id`、`path`、`build`、`sourceRoot`、`reinstall`、`launch.env`、`launch.args`、`launch.deeplink`、`startWhen`、`idNamespaces` | `id`、`path`、`build`、`sourceRoot`、`reinstall`、`launch.env`、`launch.deeplink`、`grantPermissions`、`startWhen`、`idNamespaces` | `url`、`launch.env`、`startWhen`、`idNamespaces` |
| `runsOn` | `ios.model`、`ios.os`、`ios.kind`、`ios.family`、`ios.locale`、`ios.seedPhotos` | `android.avd`、`android.apiLevel`、`android.kind`、`android.locale`、`android.seedPhotos` | `browser.kind`、`browser.version`、`browser.emulate`、`browser.viewport`、`browser.deviceScaleFactor` |
| `driver` | `runner.testRunner`、`runner.build`、`runner.hostAddress` | `runner.apkDir`、`nativeZ`、`residentRecovery.readRetries`、`residentRecovery.restart` | `headless`、`idAttributes` |

`runsOn` は、どのプラットフォームでも `ignoredSettings` も受け付けます。このキーは宛先を表しません。ターゲットの環境が適用できない設定を列挙します（[後述](#環境ごとの設定runsonignoredsettingsbe-0467)）。

テスト専用の `fake` プラットフォームは、任意の `subject.id`、`subject.startWhen`、`subject.idNamespaces` だけを受け付け、`runsOn` と `driver` にはフィールドを持ちません。`fake` のターゲットは iOS の形の sub-config に解決します。

どのプラットフォームでも同じフィールドを持つグループは次のとおりです。

| グループ | フィールド |
|---|---|
| `services` | `mailbox`（run がポーリングするだけで起動はしない外部の受信箱です。[後述](#mailboxemail-ステップ)） |
| `hooks` | `setup`、`cleanup`、`interrupts`（画面、システムアラート、TipKit。[後述](#システムアラートと-tipkithooksinterrupts)）、および外部コマンドの 4 リスト `beforeRun` / `afterRun` / `beforeScenario` / `afterScenario` と `sandbox` ブロック（[後述](#run-とシナリオの前後で実行する外部コマンドhooksbe-0491)） |
| `evidence` | `capture`、`redact`、`collectNetwork`、`visualCompare`、`secrets` |
| `paths` | `scenarios`、`baselines`、`schemas`、`goldens` |

### web の id 属性を選ぶ（`driver.idAttributes`）

web ターゲットは、`data-testid` を要素の identifier として読みます。この属性がないページでは、フォーム欄、コンテナ、名前を持たないアイコンボタンに、安定した手がかりがありません。`idAttributes` キーに読む属性を優先順に並べます。要素の identifier は、その要素が持つ最初の属性の値になります。

```yaml
targets:
  web:
    platform: web
    subject: { url: "http://127.0.0.1:8787/ids.html" }
    driver:
      idAttributes: [data-testid, id]   # デフォルトは [data-testid]
```

このリストでは、セレクタ `id: foo` は、`data-testid` が `foo` の要素に一致します。`data-testid` を持たず `id` が `foo` の要素にも一致します。両方の属性を持つ要素は、`data-testid` の値にだけ一致します。一致する要素が 0 個、または 2 個以上のセレクタは、これまでどおりエラーでステップを止めます。デフォルトのリストなら、既存のシナリオは変わりません。

空のリストと、重複した名前は、設定の読み込み時に拒否します。大文字小文字だけが異なる名前も重複です。名前は `[A-Za-z_][A-Za-z0-9_-]*` に合う必要があります。ページ側のクエリが、各名前を CSS セレクタへ埋め込むためです。

リストの属性が理由でスナップショットに入る要素は、identifier を持ちます。ただし、すでにテキスト要素として報告される要素を除き、ラベルは持ちません。ボタンを囲む `<div id="save-row">` がラベルを繰り返すと、今は通る `label: Save` のセレクタが、リストを広げた時点で曖昧になるためです。

Playwright のコード生成は、デフォルトのリストでは `getByTestId` を出力します。それ以外のリストでは、リストのすべての属性を受け付ける CSS ロケータを出力します。生成テストが実行と食い違うのは、リストの 2 つの属性を異なる値で持つ要素だけです。ツールが生成した `id` は、安定しないことがあります。決定性の監査は、手で書いた `id` と生成された `id` を区別できません。そのため、すべての `id` セレクタを安定とみなします。

### web ターゲットのデプロイ済みバージョンを記録する（`subject.version`）

web の run はデプロイ済みのビルドをテストします。
どこから読むかをターゲットが示さない限り、`manifest.json` はそのビルドを名指しできません
（[BE-0532](../../roadmaps/BE-0532-web-app-version-provenance/BE-0532-web-app-version-provenance-ja.md)）。
任意の `subject.version` ブロックには、`from` で選ぶ 2 つの形があります。
1 つ目は、サイトが配信する JSON 文書を読みます。

```yaml
targets:
  web:
    platform: web
    subject:
      url: https://app.example.test/
      version:
        from: url
        url: https://app.example.test/version.json
        jsonPath: version        # JSON 本文へのドット区切りのパス
        commitPath: commit       # 任意
```

2 つ目は、同じターゲットの `beforeRun` エントリが `$BAJUTSU_OUTPUT` に書いた値を読みます。

```yaml
      version:
        from: hook
        hook: env                # このターゲットの hooks.beforeRun エントリの名前
        key: app_version
        commitKey: app_commit    # 任意
```

次の場合、設定の読み込みはエラーにします。

- `web` 以外のプラットフォームにブロックがある
- `from: hook` の `hook` が、そのターゲットの `beforeRun` エントリに存在しない
- `from: hook` の `hook` が、`mask: true` のエントリを指す
- `from: url` の `url` が、`subject.url` とプロトコル、サーバー名、ポートのどれかで異なる
- `from: url` の `url` が、クレデンシャルを含む

別の場所でバージョンを配信しているなら、`from: hook` を使ってください。

ランナーは値を run につき一度だけ、そのターゲットの `beforeRun` エントリの後に読みます。
`url` の形は、クレデンシャルなしで `GET` を 1 回だけ送ります。
リダイレクトを含む読み取り全体のタイムアウトは 10 秒です。
リダイレクトは最大 5 回までで、すべてオリジンの内側に限ります。
本文は 64 KiB までです。数値は書かれたとおりの桁で残るため、`1.10` は `1.10` のままです。
値はメタデータにとどまり、判定には入りません。
読み取りに失敗したときは、理由つきの空欄が残ります。
キーと理由コードは、[provenance スタンプ](reporting.md#web-ターゲットのデプロイ済みバージョン)にあります。

### デフォルト値（`defaults`）

`defaults` は、共通のグループを直下に持ちます。プラットフォームで形の変わるグループは `defaults.platforms.<platform>` の下に置き、そのプラットフォームのターゲットだけに効きます。そのため、1 つのファイルで複数のプラットフォームのデフォルト値を扱えます。ローダはターゲットを検証する前に `defaults` をマージします。`subject.id` のようにプラットフォームが必須とするフィールドも、デフォルト値から与えられます。マージは次の 5 つの規則に従います。

- 辞書はキーごとにマージし、ターゲットの値が勝ちます。
- ターゲットは `null` を書いて、継承した値を消せます。
- リストは継承した値を置き換えます。ただし `evidence.secrets` と `evidence.redact` の各リストは和集合を取ります（`redact.patterns` は[ルール名でマージします](#redact-のマージ)）。置き換えにすると、シークレットを 1 つ足したターゲットが、チーム共通のシークレットをすべてマスクしなくなるためです。`hooks.interrupts` は 1 つのリストに 3 つの形式が入るので、形式ごとにマージします。画面のエントリは、ターゲットが 1 つでも書けば継承したものを置き換えます。`systemAlert` のエントリは、同じプロンプトの継承したエントリを置き換えます。`tipKit` のエントリは、継承したものを置き換えます。そのため、画面のハンドラを 1 つ足したターゲットでも、`defaults` が答えるプロンプトはそのまま残ります。空の `hooks.interrupts: []` を書けば、継承したエントリをすべて消せます。`hooks.use` はコンポーネントごとに結合します（[後述](#再利用できる-hooks-コンポーネントhooksusebe-0512)）。
- ターゲットは、和集合を取るこれらのリストにも、`evidence` と `evidence.redact` にも `null` を書けません。読み込みはそのパスを示して失敗するので、ターゲットがチームのマスクを消すことはありません。
- `ai` は、[後述](#ai-プロバイダaibe-0047)のとおりフィールドごとにマージします。

`reservedNamespaces` と `doctor` はターゲットごとの設定ではなくチーム共通の設定なので、ファイルのトップレベルに置きます。`notify` もトップレベルに置きます。ターゲットは自分の `notify` を持たないので、結果の送り先はトップレベルのリストだけが決めます（[後述](#webhook-通知notifybe-0099)）。

### ターゲット間でブロックを共有する（`x-` キー）

`defaults` は、全ターゲット、または 1 つのプラットフォームの全ターゲットが共有する値を扱います。1 つのアプリの派生ターゲット同士は、`subject` ブロックの大半のように、それ以上を共有することがよくあります。この場合は YAML のアンカーを使います。ローダは名前が `x-` で始まるトップレベルのキーを無視するので、そのキーにアンカーを置けます。ターゲットは YAML の `<<` キーでアンカーをマージします。

```yaml
x-swiftui-app: &swiftui-app
  launch: { env: { SHOWCASE_UITEST: "1" } }
  idNamespaces: [stable, horse, search, log, notice, perm, sys, net]

targets:
  showcase-swiftui-noax:
    platform: ios
    subject:
      <<: *swiftui-app
      id: com.bajutsu.showcase.ios.swiftui.noax
      idNamespaces: []                  # ここに書いたキーがアンカーの値に勝つ
```

`<<` キーのマージは 1 階層だけです。ターゲットに `launch` のような入れ子のブロックを書くと、アンカーの `launch` ブロックにマージされず、丸ごと置き換わります。そのため、アンカーはターゲット全体ではなく、違いのあるブロック（この例では `subject`）の階層に置きます。`x-` という接頭辞は、Docker Compose ファイルの拡張フィールドの慣例にならったものです。それ以外の未知のトップレベルキーは、これまでどおり読み込みに失敗します。

### テンプレート（`templates:`、BE-0471）

**テンプレート**は、名前の付いた部分的なターゲットブロックです。ターゲットは `extends` でテンプレートを取り込み、複数のターゲットに共通する設定を 1 か所にまとめられます。`defaults` はすべてのターゲットに、`defaults.platforms.<platform>` はあるプラットフォームのすべてのターゲットに効きます。テンプレートは、この 2 つの層と個々のターゲットのあいだを埋めます。たとえば、1 つのアプリを別々の方法でビルドするターゲットに共通する設定です。

```yaml
templates:
  showcase-ios:                    # ターゲットのどのキーも書け、必須のキーはない
    platform: ios
    subject:
      launch: { env: { SHOWCASE_UITEST: "1" } }
  masked-password:
    evidence: { redact: { fields: [password] } }

targets:
  showcase-swiftui:
    extends: [showcase-ios, masked-password]     # 後ろの要素が前の要素に勝つ
    subject: { id: com.bajutsu.showcase.ios.swiftui }
  showcase-uikit:
    extends: ./templates/uikit.template.yaml     # 別ファイルに置いたテンプレート
    subject: { id: com.bajutsu.showcase.ios.uikit }
```

テンプレートはトップレベルの専用キー `templates:` の下に置き、`targets:` の下には置きません。そのため `--target` もサーバーのどのエンドポイントも、テンプレートの名前を受け付けません。`--target` と多くのエンドポイントは、その名前がテンプレートであることを示します。`run`、`run_set`、`record`、`triage` は、ターゲットのシナリオのディレクトリを調べる段階で先に断ります。この 4 つのエラーは `target '<name>' has no scenarios dir` です。CLI はターゲットの一覧も添えます。サーバーのエラーには一覧を載せません。1 つの config に複数の組織のターゲットが入りうるためです。`extends` はテンプレートだけを探すので、テンプレートとターゲットが同じ名前でも構いません。

層は、弱いものから強いものへ次の順に重なります。

1. `defaults`
2. `defaults.platforms.<platform>`
3. `extends` の各要素（書いた順）
4. ターゲット自身

テンプレートは、ほかのテンプレートを `extends` で取り込めます。取り込まれる側（基底）が先に重なるので、取り込む側のテンプレートが基底に勝ちます。共通の基底のように 2 つの要素から届くテンプレートは、深さ優先でたどって最初に現れた位置で 1 回だけ重なります。このため基底は、基底を取り込むどのテンプレートよりも常に弱くなります。

各層は、[デフォルト値](#デフォルト値defaults)の 5 つの規則に従ってマージします。各層の `hooks.use` のリストは、上の順に結合します。後の層のエントリは、コンポーネントと `as` がどちらも同じ前のエントリを置き換えます（[後述](#再利用できる-hooks-コンポーネントhooksusebe-0512)）。テンプレートは、`defaults` が与える値を `null` で消せます。`evidence.secrets` と `evidence.redact` の各リストは、すべての層をまたいで和集合を取ります。テンプレートの `ai` はまずターゲットの `ai` に重なり、その結果が `defaults.ai` とフィールドごとにマージされます。

`platform` はテンプレートから与えられるので、ターゲットはこのキーを省略できます。`platform` を書いた層は、ターゲット自身も含めてすべて一致している必要があります。ターゲットの `platform` で、テンプレートの `platform` は上書きできません。`platform` は `subject`、`runsOn`、`driver` の形を決めるため、上書きを許すと iOS 向けの形をしたテンプレートのブロックが Web のターゲットに渡ってしまいます。2 つの層の `platform` が食い違うと、読み込みは両方の層の名前を示して失敗します。

`extends` の要素は、`/` を含むか、`.yaml` か `.yml` で終わるならファイルを指します。それ以外の要素は `templates:` の下のテンプレート名です。名前とパスの見分け方は、コンポーネントを呼ぶ `use` ステップと同じです（[シナリオ](scenarios.md)）。テンプレートファイルには 1 つのテンプレートブロックを書き、その規則はコンポーネントファイルにならいます。

- パスは、その `extends` を書いたファイルのディレクトリを基準に解決します。
- ファイルはスイートのルートの内側になければなりません。ファイルの `hooks` が呼ぶコンポーネントは、[config ディレクトリ](scenarios.md#コンポーネントファイルを置ける場所)の内側に置きます。
- ファイル内の相対的な値は、そのファイル自身のディレクトリを基準に解決する。
  - 対象は、入れ子の `extends` の要素、パスのフィールド、`hooks` が `use` で呼ぶコンポーネント。
  - パスのフィールドは次のとおり。
    - `subject.path`、`subject.sourceRoot`
    - `runsOn.ios.seedPhotos`
    - `driver.runner.testRunner`、`driver.runner.apkDir`
    - `paths.*`
- ビルドのコマンド（`subject.build`、`driver.runner.build`）は書き換えません。ターゲット自身のコマンドと同じく、config ファイルのディレクトリで実行します。ビルドのコマンドと、それが作るパスは同じ場所に書いてください。分けると、ビルドの出力先とパスの指す先が食い違います。
- テンプレートファイルは自前の `templates:` を持たないので、ファイルの `extends` にはファイルだけを書けます。

ファイルを持たない文書から読み込んだ設定では、同じ設定の中に書いたテンプレートだけを名前で指せます。

読み込みは、未知のテンプレート名で失敗し、既知の名前を一覧で示します。循環でも失敗し、循環の経路（`a → b → a`）を表示します。ターゲットの 11 個のキーと `extends` 以外のキーも、どのターゲットも取り込まないテンプレートを含めて失敗します。ローダは、テンプレートの入れ子のフィールドを、そのテンプレートを取り込むターゲットを通じて検証します。どのターゲットも取り込まないテンプレートは、入れ子のフィールドが未検証のまま残ります。`bajutsu config schema` は、エディタ向けにこの隙間を狭めます。`platform` を書いたテンプレートは、そのプラットフォームの部分的なターゲットとして表されます。`platform` を省いたテンプレートには、どのプラットフォームの部分形も当てはまります。

### デバイスの条件（`runsOn`）

ターゲットの `runsOn` は、そのターゲットを動かす場所を表します。フィールドは、宛先の名前を付けた 1 つのブロックに置きます。宛先は `runsOn.ios`、`runsOn.android`、`runsOn.browser` のいずれかです（[BE-0469](../../roadmaps/BE-0469-runson-destination-blocks/BE-0469-runson-destination-blocks-ja.md)）。そのため、各フィールドが何を制限するのかがパスから読み取れます。たとえば `runsOn.ios.os` は iOS のバージョンを表します。

| プラットフォーム | 宛先のブロック | フィールド |
|---|---|---|
| iOS | `runsOn.ios` | `model`、`os`、`kind`、`family`、`locale`、`seedPhotos` |
| Android | `runsOn.android` | `kind`、`avd`、`apiLevel`、`locale`、`seedPhotos` |
| Web | `runsOn.browser` | `kind`、`version`、`emulate`、`viewport`、`deviceScaleFactor` |
| fake | なし | なし |

`platform` と `runsOn` は別のことを表します。`platform` はテスト対象のアプリの種類を表し、`subject` と `driver` の形を決めます。`runsOn` は、そのアプリを動かす場所を制限します。そこでローダは、2 つの名前が一致するかではなく、組み合わせが上の表で許されているかを検査します。たとえば `runsOn.browser` を書いた `platform: ios` のターゲットは失敗し、iOS が許す宛先を示します。`fake` のターゲットには宛先がないので、`runsOn` の下にキーを書くと失敗します。チームの既定値も、同じブロックを `defaults.platforms.<platform>.runsOn` の下に書きます。

```yaml
targets:
  app-sim:                     # Simulator
    platform: ios
    subject: { id: com.example.app }
    runsOn:
      ios: { model: "iPhone 16", os: "18" }

  app-device:                  # --udid で指定した実機
    platform: ios
    subject: { id: com.example.app }
    runsOn:
      ios: { kind: device }

  site:                        # ブラウザ
    platform: web
    subject: { url: https://example.com }
    runsOn:
      browser: { kind: firefox, emulate: "iPhone 15" }
```

以前のリリースでは、これらのフィールドを `runsOn` の直下に書いていました。ローダは直下の書き方を読みません。直下に書いたキーは読み込みに失敗し、移動先のパスを示します。

| 以前のキー | 新しいキー |
|---|---|
| `runsOn.model`、`os`、`kind`、`locale`、`seedPhotos` | `runsOn.ios.<同じフィールド>` |
| `runsOn.avd`、`apiLevel` | `runsOn.android.<同じフィールド>` |
| `runsOn.emulate` | `runsOn.browser.emulate` |

`runsOn.browser.engine` は `runsOn.browser.kind` に置き換わりました（[BE-0468](../../roadmaps/BE-0468-runson-family-and-any-of/BE-0468-runson-family-and-any-of-ja.md)）。`engine` を書くと読み込みが失敗し、メッセージが `kind` を示します。フィールド名を書き換えても run は減りません。`kind` のリストは、`engine` のリストと同じく、並べたブラウザごとに 1 回ずつ実行します。

`runsOn` のいくつかのフィールドは、デバイスの条件です。

| プラットフォーム | 条件 |
|---|---|
| iOS | `ios.model`、`ios.os`、`ios.family` と、`ios.kind` に書いたリストか `any` |
| Android | `android.avd`、`android.apiLevel` と、`android.kind` に書いたリストか `any` |
| Web | `browser.version` と、`browser.kind` に書いたリスト |

`model` と `avd` に書いたリストも条件になります。バージョンの範囲は npm の [node-semver の範囲の文法](https://github.com/npm/node-semver#ranges)で書きます（`">=17 <19"` など）。形が誤った範囲は、ローダが拒否します。YAML は `18.10` を `18.1` として読むので、小数のバージョンは引用符で囲みます。

Bajutsu は、run の前に利用できる各デバイスを読み、これらの条件と照合します（[BE-0452](../../roadmaps/BE-0452-target-config-restructure/BE-0452-target-config-restructure-ja.md)）。何を読むかはプラットフォームで決まります。

| 条件 | 読み取り元 | 比較 |
|---|---|---|
| iOS の `model` | udid の simctl のデバイスタイプ名 | 完全一致 |
| iOS の `os` | Simulator のランタイムのバージョン | バージョンの範囲 |
| iOS の `family` | Simulator ならデバイスタイプの `productFamily`、実機なら `devicectl` が返す `deviceType` | `iphone` か `ipad`。run のデバイスが持つ、並べた順で最初のファミリーを選びます |
| Android の `avd` | エミュレータの Android Virtual Device（AVD）名。`ro.boot.qemu.avd_name`、`ro.kernel.qemu.avd_name`、`adb emu avd name` の順に読みます | 完全一致。物理デバイスは一致しません |
| Android の `apiLevel` | `ro.build.version.sdk` | 整数に対するバージョンの範囲 |
| Web の `browser.version` | Playwright が起動するブラウザのバージョン | バージョンの範囲 |

プールは `--udid` に並べたすべての udid です。AVD 名を返さないエミュレータは run を失敗させます。そのため、`avd` の条件がメッセージなしにデバイスを取り逃すことはありません。

run は、1 つのシナリオを 1 組の座標で実行する単位です。run を増やす条件は 2 種類あります。

| フィールド | run の数 | 合うデバイスがないとき |
|---|---|---|
| `kind`、`model`、`avd`、`browser.kind` に書いたリスト | 値ごとに 1 つ | その run は値を示して失敗します |
| 両側が閉じた範囲（`">=17 <19"`、`"18"`、`"33 - 35"` など） | 範囲が含むメジャーバージョンごとに 1 つ | その run はメジャーバージョンを示して失敗します |
| 片側が開いた範囲（`">=18"` など） | 範囲内で利用できるデバイスが持つメジャーバージョンごとに 1 つ | **対象外**（not applicable）の記録を 1 件残します |
| 単一の `model` や `avd` | run は増えません | その run は失敗します |
| `family`（単一の値でもリストでも） | run は増えません | その run はファミリーを示して失敗します |

Android では API レベル 1 つを 1 つのメジャーバージョンと数えます。`browser.version` の範囲は run を増やさず、起動したブラウザを絞り込みます。対象外の記録は、それ自体では判定を持ちません。どの出力も、対象外の記録を成功や失敗とは別に並べます（[reporting](reporting.md)）。

- コンソールとマニフェスト
- HTML レポートの run のマトリックス
- JUnit と Common Test Report Format（CTRF）のスキップしたテスト
- Webhook のペイロード

すべての記録が対象外になった呼び出しは、終了コード 1 で終わり、`no run executed` を出します。複数のターゲットを持つシナリオは、各ターゲットの run のすべての組み合わせを実行します。

たとえば、次のターゲットは 2 つのモデルと両側が閉じた範囲を書いています。このターゲットの各シナリオは、4 つの run を作ります。各モデルについて、iOS 17 と iOS 18 で 1 つずつです。

```yaml
targets:
  app:
    platform: ios
    subject: { id: com.example.app }
    runsOn:
      ios:
        model: ["iPhone SE (3rd generation)", "iPad Pro 13-inch (M4)"]
        os: ">=17 <19"
```

シナリオは自分では条件を宣言しません。iPad を必要とするシナリオは、`targets: [app-ipad]` のように iPad で動くターゲットを指定します（[シナリオ](scenarios.md#preconditions環境準備)）。そのため、ターゲットに書いた範囲は、そのターゲットのすべてのシナリオの run を増やします。iOS 17 と iOS 18 を持つプールでは、`os: ">=17"` はすべてのシナリオを 2 回ずつ実行します。シナリオごとに run を 1 つにしたいターゲットは、`os: "18"` のようにメジャーバージョンを 1 つだけ指定するか、`os` を省きます。

各 run は、自分の適格な集合からデバイスを取ります。適格な集合には、run の条件を満たすデバイスが残ります。run がモデルを固定しないときは、1 つのリリースで必要な台数がそろう最初のモデルをプールの順に選びます。そのモデルの中では、台数がそろういちばん新しいリリースを選びます。集合のデバイスはどれも同じモデルとリリースを持つので、`--workers` は同一のデバイスに run を振り分けます。

ターゲットは、モデルの代わりにデバイスのファミリーを指定できます。Apple は Xcode のリリースごとにデバイスタイプの名前を変えます。そのため、`model` に書いた正確な名前は、そのデバイスタイプを持たない Xcode のホストで一致しなくなります。`family` には `iphone`、`ipad`、または両方を並べた優先順位のリストを書きます。リストを書いても run は増えません。各 run は、自分のデバイスが持つファミリーのうち、並べた順で最初のものを選びます。勝つファミリーを決めるのはリストの順序だけなので、同じプールはいつも同じ結果になります。適格な集合は、勝ったファミリーのデバイスに絞られます。勝ったファミリーの台数が run に足りないときは、次のファミリーに移らず、その run は失敗します。

2 つ以上のファミリーを並べると、勝ったファミリーが run の座標に加わります（`family=ipad`）。run のラベル、manifest、フレーキーさの履歴は、これによってファミリーごとの run を区別します。`family` と `model` はどちらも run が取るデバイスを指すので、両方を宣言すると読み込みが失敗します。

`kind` にリストを書くと、各シナリオを並べた種類ごとに 1 回ずつ実行します。`kind: [simulator, device]` は、Simulator と実機でそれぞれ 1 回実行します。各 run は自分の種類を座標に加え（`kind=device`）、その種類の XCUITest の接続先を使います。このとき、プールは両方の種類のデバイスを含む必要があります。Bajutsu は、`--udid` の各 udid を、その udid を表示する一覧から読みます。

- Simulator は `simctl` から読みます
- 実機は `devicectl` から読みます

どちらの一覧にも表示されない udid は、読み取りを失敗させます。並べた種類のデバイスがプールにないとき、その run は種類を示して失敗します。run が黙って飛ばされることはありません。

```yaml
targets:
  app:
    platform: ios
    subject: { id: com.example.app }
    runsOn:
      ios:
        kind: [simulator, device]   # それぞれで 1 回ずつ実行
        family: [ipad, iphone]      # 各 run は、プールに iPad があれば iPad を取る
```

`record`、`crawl`、`repl` は run を増やしません。最初に並べた値と、合うデバイスが持つ最初のファミリーを使います。メジャーバージョンは、範囲内でプールが持ついちばん新しいものを使います。合うデバイスがなければ終了コード 2 で終わります。`doctor` はターゲット自身の run を一覧にし、`--scenario` でファイルを指定したときは各シナリオの run を一覧にします。どちらも、それぞれに合うデバイスを添えます（[doctor の出力](#出力)）。画面のプローブは、最初の run のデバイスを採点します。`--backend fake` はどの条件も照合せず、そのことを 1 回だけ知らせます。`runsOn.ios.kind` に `device` を含むターゲットは、`model` と `os` を宣言できません。Bajutsu は実機のモデルとリリースを照合しないからです。実機もファミリーは返すので、`family` は宣言できます。`appium` のグリッドが受け持つターゲットや Device Farm のジョブには、読み取るプールがありません。そこに書いた条件は、デバイスを操作する前に失敗し、フィールドを示します。

Android のターゲットは、`runsOn.android.kind` でデバイスの種類を指定します（[BE-0518](../../roadmaps/BE-0518-android-routes-and-kind-any/BE-0518-android-routes-and-kind-any-ja.md)）。値は `emulator`、`device`、またはその両方のリストで、デフォルトは `emulator` です。実機の Android デバイスで動かすターゲットは `kind: device` を宣言する必要があります。run はデバイスを操作する前に、そのデバイスがエミュレーターかどうかを読み取ります。種類が違うデバイスなら run は止まり、メッセージで `runsOn.android.kind` のフィールドを示します。リストを書くと、iOS と同じく種類ごとに各シナリオを 1 回ずつ実行します。`kind` に `device` を含むターゲットは `avd` を宣言できません。実機には Android Virtual Device（AVD）がないからです。`apiLevel` は宣言できます。

`kind: any` を書くと、ターゲットはどちらの種類でも受け入れます。iOS と Android の両方で使えます。ただし、各 run は具体的な 1 つの種類で動きます。リストに `any` は入れられません。リストは種類ごとに 1 回ずつ実行するという意味だからです。`any` のターゲットは、`device` のターゲットが宣言できない条件を同じく宣言できません。iOS の `any` のターゲットは、`driver.runner.testRunner` で作成済みのランナーも指定できません。空いているデバイスが種類を決めるので、1 つの作成済みランナーが合うかどうかが偶然で決まってしまうからです。

run はデバイスを借りる前に、種類ごとのルートをシナリオに照らして判定します。種類のルートが次の 2 つを満たすとき、その種類が候補になります。1 つ目は、ターゲットのステップ（ライフサイクルのフックを含む）に必要な capability をすべて持つことです。2 つ目は、有効な setting のうち `runsOn.ignoredSettings` で外していないものをすべて適用できることです。たとえば `push` のようなデバイス操作のステップがあるシナリオでは、iOS のターゲットの候補は `simulator` だけです。候補の種類のデバイスが複数空いているプールでは、仮想デバイスを取ります。候補の種類が 1 つもない run と、候補の種類のデバイスがどれもないプールの run は、デバイスを操作する前に失敗し、各ルートに足りないものを示します。run が取った種類は座標に加わるので、仮想デバイスの run と実機の run は別々のフレーキネス履歴になります。`record`、`crawl`、`repl` にはシナリオがないので、ターゲットの setting だけで判定します。`--kind` を指定すると、実行する種類を 1 つ決められます。デバイスグループは 1 台のデバイスを共有するので、全メンバーが受け入れる種類だけが残ります。`appium` グリッドが担当するターゲットは、グリッドが 1 つの環境なので `kind` を無視します。

`runsOn.ios` の 3 つのフィールドは、条件ではなくデバイスの状態です。単一の `kind`（`simulator` か `device`）は XCUITest の接続先を選びます。`locale` は run が適用する言語を固定します。`locale` が未指定なら、iOS はビルトインの `en_US` を使います。`seedPhotos` は写真ライブラリに投入する画像を並べます。シナリオは `preconditions.device.ios` の下で `locale` と `seedPhotos` を置き換えられます。Android の `runsOn.android.locale` と `runsOn.android.seedPhotos` も、同じくデバイスの状態です。シナリオは `preconditions.device.android` の下でどちらも置き換えられます。web のブロックの `emulate` も、デバイスを照合するのではなく、デバイスモードを選びます。`viewport` と `deviceScaleFactor` は、ブラウザコンテキストを作るときのサイズを決めます。

#### Web のビューポートサイズ

`runsOn.browser.viewport` は、CSS ピクセル単位の正の整数 `width` と `height` を取ります。`runsOn.browser.deviceScaleFactor` は正の数を取ります。指定したターゲットのシナリオはどれも、デスクトップのユーザーエージェントとポインター入力のまま、このサイズで始まります（BE-0528）。デバイスプリセットのようにモバイルのユーザーエージェントへ切り替えずに、決めたブレークポイントでレイアウトを確かめられます。2 つのキーは片方だけでも指定できます。どちらも指定しないターゲットは、従来どおりブラウザのデフォルトのサイズで動きます。

```yaml
runsOn:
  browser:
    kind: [chromium, firefox, webkit]   # マトリクスのどのブラウザも同じサイズになる
    viewport: { width: 768, height: 1024 }
    deviceScaleFactor: 1
```

2 つのキーは、`emulate` に指定したデバイスプリセットとは併用できません。プリセットは自前のサイズとスケールを持つため、併用すると config の読み込みが両方のキー名を示すエラーで失敗します。デフォルトの `emulate: desktop` とは自由に併用できます。シナリオの途中では [`setViewport`](scenarios.md) ステップでページのサイズを変えられます。次のシナリオは、ふたたびターゲットのサイズから始まります。

ベースライン画像は 1 つのサイズを記録します。そのため、別のサイズで比べた `visual` アサーションはサイズの不一致を報告します。サイズを決めたターゲットがほかのターゲットと同じシナリオを実行するなら、専用の `paths.baselines` を設定します。ここでいうサイズを決めたターゲットとは、`viewport` か `emulate` のプリセットを指定したものです。


#### Web のサインイン状態

web ターゲットの `subject.context` ブロックを書くと、シナリオにログイン手順がなくても、ブラウザコンテキストがサインイン済みの状態で始まります（BE-0529）。ブロックには、Cookie と Playwright のストレージステートファイルのどちらか、または両方を書きます。

```yaml
subject:
  url: http://127.0.0.1:8787/
  context:
    storageState: auth/state.json        # スイート内の Playwright ストレージステートファイル
    cookies:
      - name: session
        value: "${secrets.session_token}"  # 認証情報は直書きせず、シークレットかフックの出力を使う
        httpOnly: true
        sameSite: Lax
```

Cookie には `name`、`value`、`domain`、`path`、`secure`、`httpOnly`、`sameSite`、`expires` を書けます。`domain` のデフォルトは `subject.url` のホスト、`path` のデフォルトは `/` です。列挙した Cookie は、ステートファイルの Cookie に重なります。

値には `${secrets.<name>}` や `${hooks.<name>.<key>}` を書けます。ランナーは、フックのコマンドが終わった後、ブラウザを起動する前に値を置き換えます。記録されるシナリオには、トークンがそのまま残ります。ランナーが値を用意していないトークンは、最初のステップの前にシナリオを失敗させます。

`storageState` に直接書いた相対パスは、設定ファイルのあるディレクトリを基準に解決します。解決したファイルは、そのディレクトリの内側になければなりません。コンテキストのリセットとブラウザの再起動でも、同じブロックを再び適用します。

ステートファイルは、コマンドに生成させることもできます。コマンドは、`BAJUTSU_SCRATCH_DIR` が指すディレクトリにファイルを書き、出力ファイルを通じてパスを返します。

```yaml
subject:
  url: http://127.0.0.1:8787/
  context:
    storageState: "${hooks.login.statePath}"
hooks:
  beforeRun:
    - name: login
      cmd: "./scripts/sign-in.sh"   # $BAJUTSU_SCRATCH_DIR/state.json と statePath=... を書く
```

`${hooks.*}` のトークンから組み立てたパスは、スクラッチディレクトリ（run のものか、シナリオのもの）の内側に解決されなければなりません。それ以外の結果になると、起動の前にシナリオが失敗します。パスには、ほかの種類のトークンを書けません。

読み込み時には、デバイスに触れる前の段階で、シナリオへ最終的に適用するブロックの `${hooks.*}` トークンをすべて検査します。トークンは、シナリオが読める `beforeRun` か `beforeScenario` のエントリを指す必要があります。シナリオが上書きしたターゲット側のトークンは、検査の対象外です。`record`、`crawl`、`repl` は `beforeScenario` のエントリを実行しません。これらのコマンドで使うターゲットは、`beforeRun` のエントリを読みます。

シナリオは `preconditions.subject.context` に同じブロックを書けます。Cookie は、ターゲットのものと `name`、`domain`、`path` で統合し、シナリオのエントリが優先されます。シナリオの `storageState` は、ターゲットのものを置き換えます。`context: null` と書くと、ターゲットのブロックを捨てます。web 以外のターゲットがブロックを宣言すると、読み込み時に失敗します。

レポートには、シナリオがどの状態で始まったかが残ります。記録するのは、web ターゲットごとの Cookie 名と、ストレージステートファイルを読み込んだかどうかです。値は記録しません（[レポート](reporting.md)）。

`context` の値が読むフックの出力は、`mask: true` を指定した場合と同じようにマスクします。一方、直書きした値はシナリオや設定の本文として run のエビデンスに写ります。認証情報は `${...}` のトークンで書いてください。

リクエストヘッダーは、次の専用グループに書きます。

#### Web のリクエストヘッダー

`subject.context` の `headers` グループは、選んだオリジンへのリクエストにヘッダーを足します（BE-0565）。フィーチャーフラグ、A/B のバケット、テナントのように、アプリがヘッダーで挙動を切り替えるときに使います。

```yaml
subject:
  url: http://127.0.0.1:8787/
  context:
    headers:
      values: { X-Feature-Variant: mobile }
      scope: sameOrigin        # sameOrigin（デフォルト）| all | ["https://api.example.test"]
```

| スコープ | ヘッダーが付くリクエスト |
|---|---|
| `sameOrigin` | `subject.url` のオリジンへのリクエスト |
| `all` | すべてのリクエスト |
| リスト | `sameOrigin` のリクエストと、挙げた各オリジンへのリクエスト |

- オリジンは、プロトコル、ホスト名、ポートの組である。リストの要素はオリジンの URL で、パスやクエリを付けると読み込み時に失敗する。
- スコープが見るのは、リクエスト先のアドレスである。リクエストを送ったページは見ない。アプリから別オリジンへのリダイレクトには、足したヘッダーが付かない。
- `Cookie` や `Host` のように、ブラウザがページに設定させない名前は、読み込み時に失敗する。Cookie は `cookies` に書く。
- 値には、Cookie の値と同じトークン（`${secrets.*}`、`${hooks.*}`、`${row.*}`）を書ける。
- 挙げたオリジンには、サーバーがそのヘッダー名を許可していなくても、ヘッダーが付く。守りはスコープだけである。

シナリオは `preconditions.subject.context` に同じグループを書けます。`values` は大文字小文字を区別せず、名前ごとに統合し、シナリオのエントリが優先されます。`scope` は、同じ階層で書いたヘッダーにだけ効きます。そのため、シナリオが継承したヘッダーの届く先を広げることはできません。`context: null` は、Cookie も含めてブロック全体を捨てます。

このグループは `chromium`、`chrome`、`edge`、`firefox` で動きます。Chromium 系のブラウザは Chrome DevTools Protocol を使います。Firefox は、ドライバがローカルのデバッグポートに開く WebDriver BiDi 接続を使います（BE-0568）。`webkit` の run は、ブラウザを起動する前に、フィールドとブラウザの名前を示して失敗します。WebKit には、スコープを守れるリクエスト介入の手段がありません。ローカルプロキシで代用するには、ブラウザに証明書エラーを無視させる必要があります。計測済みなのは、ヘッドレスとヘッド付きの Chromium、インストール済みの Chrome、ヘッドレスの Firefox です。Edge はまだ計測していません。

run は、足したヘッダーの名前とスコープを、値を除いて `manifest.json` の `requestHeaders` に記録します。`network.json` の各 exchange には、足した名前を `injectedHeaders` に並べ、値はマスクして載せます。名前は run のマスク対象ヘッダーにも加わります。`${hooks.*}` の出力を読む値は、コマンドエントリに `mask: true` を付けたときと同じようにマスクします。

制限が残ります。Service Worker やポップアップのリクエストにはヘッダーが付きますが、exchange にはなりません。`sleep` ステップとメール待ちの間も、ブラウザのイベントは流れ続けます。止まったリクエストが、待ち時間の終わりまで待たされることはありません。ただし、ブラウザに触れずにブロックする呼び出しは、返るまで該当リクエストを止めたままにします。時間のかかる `command` フックや、タイムアウトを待つ `http` ステップが該当します。

WebSocket のハンドシェイクには、足したヘッダーが付きません。ページが開くソケットも、Web Worker が開くソケットも同じです。
ハンドシェイクに届きうる Chromium の仕組みを計測しましたが、送り先の範囲内だけにヘッダーを足せるものはありませんでした（[BE-0569](../../roadmaps/BE-0569-web-headers-websocket-handshake/BE-0569-web-headers-websocket-handshake-ja.md)）。
コンテキスト全体へのヘッダー指定ならハンドシェイクに届きますが、ほかのすべてのオリジンにも届きます。
ヘッダー付きでサーバーの応答を確かめたいシナリオでは、[`websocket` ステップ](scenarios.md#websocketメッセージを送って応答を待つ)でランナーから別のソケットを開きます。このステップは、自前の `headers` を送ります。ページが開くソケットには、引き続きヘッダーが付きません。

#### Android アプリの言語

`runsOn.android.locale` は、テスト対象アプリの言語を設定します（BE-0478）。書き方は `runsOn.ios.locale` と同じで、`ja_JP` のように書きます。run はこの値を Best Current Practice 47（BCP 47）の言語タグ（`ja-JP`）に変換します。起動のたびに、run は `cmd locale set-app-locales` でタグを設定し、読み戻します。読み戻した値が違えば起動は失敗し、パッケージ名と言語を示します。

```yaml
targets:
  shop-android:
    platform: android
    subject: { id: com.example.shop }
    runsOn:
      android: { apiLevel: ">=33", locale: ja_JP }
```

アプリごとの言語設定は、iOS の locale と3つの点で違います。

- **未指定ならデバイスの言語のままです。** iOS はビルトインの `en_US` を使いますが、Android は何も設定しません。再利用するエミュレーターには、以前の run が残したアプリごとの言語設定が残っている場合があります。API レベル 33 以降では run がその設定を消すので、アプリはデバイス自身の言語に従います。
- **API レベル 33 が必要です。** `cmd locale` は API レベル 33 から使えます。次の2段階で確かめます。
  - `runsOn.android.apiLevel` が 33 より前のレベルを許すなら、デバイスを操作する前に run が失敗します。メッセージは `apiLevel` を狭めるよう促します。
  - `apiLevel` が未指定なら、run は起動時にデバイスのレベルを読み、そこで失敗します。

  言語を指定しない run は、レベルを読めなくても警告を記録するだけです。
- **システムダイアログはエミュレーターの言語です。** 言語設定が届くのはアプリだけです。実行時の権限ダイアログは、エミュレーターのイメージの言語で表示されます。iOS は Simulator のシステム言語も固定する点が異なります。システムダイアログのボタンは、文言がイメージに従うので `id` セレクタで指定します。

### 解決（`resolve` → `Effective`）

`resolve(config, target)` が 1 ターゲット分の有効値 `Effective`（frozen dataclass）を構築します。ターゲットが未定義の場合は `KeyError` となり、CLI は終了コード 2 で終了します。下記の一部のフィールド（各プラットフォーム自身の識別子、および web 限定の `headless` / `browser` / `device_mode`）は `Effective` の平坦なフィールドではありません。`Effective.platform_config` が、ターゲットの `platform` に応じて、互いに排他的なプラットフォームごとの 3 つの config（`IosConfig` / `WebConfig` / `AndroidConfig`）のいずれかに絞り込みます（[BE-0126](../../roadmaps/BE-0126-per-platform-effective-config/BE-0126-per-platform-effective-config-ja.md)）。読み取るときは `bajutsu/common/config/accessors.py` の絞り込み用ヘルパーを使います。1 つのプラットフォームに決まっているコードは `require_ios` / `require_web` / `require_android` を使い、プラットフォームをまたいで値を安全に読みたいコードは「soft」な `ios_bundle_id` / `web_base_url` / `web_engine` / `android_package` を使います。`Effective` に `bundle_id` のようなフィールドは存在しません。

| `Effective` フィールド | 由来 | 備考 |
|---|---|---|
| `platform` | `platform` | ターゲットのプラットフォーム（`ios`/`android`/`web`）です。`fake` のターゲットは iOS の形の sub-config に解決するので、`ios` として読めます |
| `backend` | `platform` | ターゲットのプラットフォームを 1 要素のリストにしたもので、actuator はここから選びます（[drivers](drivers.md#バックエンド選択と-actuator)）。`--backend` で置き換えられるのは、同じプラットフォーム、その actuator、`fake` のいずれかに限ります |
| `platform_config.bundle_id`（`IosConfig`） | `subject.id` | iOS のターゲット識別子です |
| `platform_config.base_url`（`WebConfig`） | `subject.url` | web のターゲット URL（Playwright backend）です |
| `platform_config.package`（`AndroidConfig`） | `subject.id` | Android のターゲット識別子です |
| `platform_config.app_path` / `.build`（`IosConfig`、`AndroidConfig`） | `subject.path` / `subject.build` | run が各シナリオの前に（未インストールなら）インストールするビルド済みアプリと、それを必要なときにビルドするシェルコマンドです |
| `platform_config.source_root`（`IosConfig`、`AndroidConfig`） | `subject.sourceRoot` | 任意です。アプリのソースリポジトリで、そのコミットを manifest に記録します（[reporting](reporting.md#ビルドとソースの識別情報)） |
| `platform_config.xcuitest`（`IosConfig`） | `driver.runner` と `runsOn.ios.kind` | XCUITest の runner です。`testRunner`（ビルド済みの `.xctestrun`）、`build`（それをビルドするコマンド）、`hostAddress`（[後述](#実機のホストアドレスdriverrunnerhostaddress)）、接続先の `kind` を持ちます |
| `platform_config.grant_permissions`（`AndroidConfig`） | `subject.grantPermissions` | Android のみ: 起動前に付与する実行時の権限です（`pm grant`）。権限のプロンプトがシナリオを止めないようにします |
| `platform_config.native_z`（`AndroidConfig`） | `driver.nativeZ` | Android のみ: `nativeZ: true` は、opt-in した各ビュー自身の `View.getZ()` を端末に要求します。`elements.json` は診断用フィールド `nativeZ` として報告します（[BE-0355](../../roadmaps/BE-0355-native-z-position/BE-0355-native-z-position-ja.md)）。指定しなければ off です。値を返すノード走査は画面の読み取りごとに走り、20 ミリ秒から 100 ミリ秒かかるうえ、テスト対象のアプリが `BajutsuAndroid` をリンクしてビューを opt-in していなければ何も報告しないためです。on にしたターゲットは、確認が取れたジェスチャの応答が省いてくれるはずだった往復も手放します。その応答は `nativeZ` の値を運べないため、位置がすべて未計測になるツリーを受け取る代わりに、そもそも作らないよう端末へ要求します（[BE-0407](../../roadmaps/BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md) の作業単位 18〜19）。iOS に対応するフラグはありません。レスポンダは BajutsuKit をリンクしたアプリにだけ応答するためです |
| `platform_config.resident_read_retries`、`platform_config.resident_restart`（`AndroidConfig`） | `driver.residentRecovery.readRetries`、`driver.residentRecovery.restart` | Android のみ: 常駐 UI Automator サーバーからの読み取りが時間切れになったとき、リースが `uiautomator dump` に切り替える前に試すことを決めます。`readRetries`（0 から 5、既定は 1）は、新しい接続で読み直す回数です。`restart`（既定は `true`）は、そのあとにサーバーを再起動するかどうかを決めます。チャネルを失ったあとの非 ASCII の `type` ステップがサーバーを立ち上げ直せるかどうかも、この設定で決まります。接続の拒否や切断ではどちらも行いません。サーバーが応答できないことを示しているためです |
| `platform_config.resident_apk_dir`（`AndroidConfig`） | `driver.runner.apkDir` | Android のみ。ビルド済みの常駐 UI Automator サーバーを置いたディレクトリ（[後述](#ビルド済みの-android-ランナー)） |
| `platform_config.headless`（`WebConfig`） | `driver.headless` | web のみ: `true`（既定）はヘッドレス、`false` はブラウザを画面に表示し低速再生します。`bajutsu run --headed / --no-headed` と Web UI の「show browser」トグルが実行ごとに上書きします |
| `platform_config.browser`（`WebConfig`） | `runsOn.browser.kind` | web のみ: 駆動するブラウザです。`chromium`（既定）、`chrome`、`edge`、`firefox`、`webkit` から選びます。`chrome` と `edge` は、ホストにインストールされた Google Chrome と Microsoft Edge を、Playwright の `chromium` エンジンのチャネルとして起動します。`webkit` は、Playwright が駆動できない Safari の代わりです。`bajutsu run/record --browser <kind>` が実行ごとに上書きし（フラグ > config > 既定）、`bajutsu run --browsers <list>` はクロスブラウザマトリクスを実行します（後述）。Playwright のエンジンが無ければ実行時に取得します。Chrome や Edge が無いときは、その run が失敗します。取得するとホスト自身のブラウザが変わってしまうからです。未知の値は config 読み込み時に拒否されます（[BE-0468](../../roadmaps/BE-0468-runson-family-and-any-of/BE-0468-runson-family-and-any-of-ja.md)） |
| `platform_config.device_mode`（`WebConfig`） | `runsOn.browser.emulate` | web のみ: ブラウザコンテキストを生成するときのデバイスモードです。省略するとデスクトップのコンテキストになり、Playwright のデバイスプリセット名（例 `iPhone 13`）を指定すると、viewport / `device_scale_factor` / `is_mobile` / `has_touch` / `user_agent` をエミュレートし、web ターゲットをそのモバイル端末として駆動します。これはデスクトップ級ブラウザでのエミュレーション（Chrome DevTools のデバイスツールバー）であり、実機ではありません（[drivers → Playwright](drivers.md#playwrightweb)）。ドライバーの中で `playwright.devices` に対して**遅延**して解決するため、config 読み込みが Playwright を import することはありません。不明なプリセットは config 読み込み時ではなくドライバー起動時に明示的なエラーで失敗します（[BE-0228](../../roadmaps/BE-0228-web-device-mode-emulation/BE-0228-web-device-mode-emulation-ja.md)） |
| `platform_config.viewport` / `.device_scale_factor`（`WebConfig`） | `runsOn.browser.viewport` / `runsOn.browser.deviceScaleFactor` | web のみ: すべてのブラウザコンテキストを作るときの `(width, height)` とスケールです。ユーザーエージェントとポインター入力はデスクトップのまま保ちます。`None` ならブラウザのデフォルト値を使います。デバイスプリセットとの併用は config 読み込み時に拒否します（[BE-0528](../../roadmaps/BE-0528-web-explicit-viewport/BE-0528-web-explicit-viewport-ja.md)） |
| `conditions` | `runsOn` | ターゲットが宣言するデバイスの条件です（[前述](#デバイスの条件runson)）。範囲は書いたままの文字列で持ちます。`run` はここから run を作り、`doctor` はその run を一覧にします |
| `device_provider` | `--worker-config` | このターゲットのデバイスの取得元です。config はこれを指定しなくなりました。コマンドが従う `worker.yaml` の `appium` environment が、グリッドのエンドポイントを、グリッドのプラットフォームのターゲットに渡します（[マシンが実行できるもの](#マシンが実行できるもの設定の外be-0450)）。`leased` environment は、`platforms` に含まれるターゲットに [lease broker](self-hosting.md#lease-broker-からのデバイスの借用be-0511) のデバイスを貸します。ほかのターゲットはビルトインの `local` provider（`--udid` の経路）を使います。このエンドポイントは live の W3C WebDriver トランスポートで端から端まで駆動します（[iOS デバイスクラウド](ios-device-cloud.md#ライブ--appium-エンドポイントのプロバイダー)、[BE-0236](../../roadmaps/BE-0236-device-cloud-provider-abstraction/BE-0236-device-cloud-provider-abstraction-ja.md)、[BE-0238](../../roadmaps/BE-0238-ios-device-cloud-execution/BE-0238-ios-device-cloud-execution-ja.md)） |
| `hooks.before_run` / `.after_run` / `.before_scenario` / `.after_scenario` / `.sandbox` | `hooks.beforeRun` / `.afterRun` / `.beforeScenario` / `.afterScenario` / `.sandbox` | run の前後と各シナリオの前後で実行する外部コマンドです。各エントリは `{cmd | use, name, cwd, env, timeout, on, mask}` の形を取ります（[後述](#run-とシナリオの前後で実行する外部コマンドhooksbe-0491)）。コマンドは `$BAJUTSU_OUTPUT` を通じて値を返し、シナリオは `${hooks.<name>.<key>}` として読みます。コマンドを実行するかどうか、どこで実行するかは、run を実行する worker が決めます。worker の `worker.yaml` の `commandExecution` ブロックが config の出所ごとにモードを定め、アップロードされたバンドルのコマンドは既定で run ごとに 1 つの Docker コンテナの中で実行します（[セルフホスティング](self-hosting.md#worker-が実行する-config-のコマンドbe-0492)、[BE-0492](../../roadmaps/BE-0492-worker-command-execution-policy/BE-0492-worker-command-execution-policy-ja.md)）。この 4 リストは `services.server` を置き換えました。準備完了の判定は、サーバを起動するスクリプトの側に移っています（[BE-0491](../../roadmaps/BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md)） |
| `run_defaults.system_alerts` / `.ios_tip_kit_handling` | `hooks.interrupts` の `systemAlert` と `tipKit` のエントリ | システムアラートガードと TipKit ガードに、アプリ単位の既定値を与えます。シナリオ自身の `interrupts` がこの上に重なります（[BE-0177](../../roadmaps/BE-0177-run-behavior-target-config/BE-0177-run-behavior-target-config-ja.md)、[BE-0473](../../roadmaps/BE-0473-config-run-group-and-interrupts/BE-0473-config-run-group-and-interrupts-ja.md)）。`systemAlert` のエントリは、別のプロンプトについてエントリを書いているシナリオの中でも、自分の名指すプロンプトには答えます。答えるときは run が通知を出し、シナリオ側は同じプロンプトのエントリを書けば上書きできます。重ね方の規則は[後述](#システムアラートと-tipkithooksinterrupts)のとおりで、[シナリオ](scenarios.md#層の重ね方1-つのキーは-3-か所から届く)でも説明しています。`tipKit: dismiss` は TipKit ガードの既定値になります（iOS 専用、ビルトイン既定は**オフ**）。`--ios-tipkit-handling`/`--no-ios-tipkit-handling` は、すべてのシナリオについてこの値を上書きします |
| `run_defaults.setup` / `.cleanup` / `.interrupts` | `hooks.setup` / `hooks.cleanup` / `hooks.interrupts` | ターゲットのすべてのシナリオを包むステップです。`setup` はシナリオ自身の `setup` より先に、`cleanup` はシナリオ自身の `cleanup` より後に動き（規則は、シナリオの `cleanup` の規則と同じ `on: always`、`success`、`failure` を取ります）、`interrupts` はシナリオのものより先に確認します。hook のステップは `use: { component: <file>, with: … }` でコンポーネントを呼べます。ローダは config を読み込むときに、config ファイルのディレクトリを基準にコンポーネントを解決し、そのディレクトリの外を指す参照を拒否します（[BE-0549](../../roadmaps/BE-0549-component-config-directory/BE-0549-component-config-directory-ja.md)）。`group:` と `setMocks` は引き続き hook では使えません。シナリオは `preconditions.inheritSetup: false` で、宣言したすべてのターゲットの `hooks.setup` を飛ばせます。cleanup はその場合も動きます。`hooks.setup` のエントリには `when` と `steps` からなる条件付きブロックを、`hooks.cleanup` のルールには `when` を書けます。どちらも、このターゲットを判定します（[scenarios](scenarios.md#条件付きの-setup-ブロックと-cleanup-ルール)）。`hooks.interrupts` の `systemAlert` と `tipKit` のエントリは前の行の 2 つのフィールドに解決するので、`.interrupts` は画面のエントリだけを持ちます |
| `locale` | `runsOn.ios.locale` | iOS: launch 時に適用されます（`simctl` の launch 引数）。ビルトイン既定は `en_US` です。XCUITest バックエンドでは、cold spawn のたびに **Simulator 自身のシステム言語**も固定します。デバイスのグローバル設定ドメインに書き込み、SpringBoard がその言語で描画するよう再起動します。そのため、プロセス外の権限プロンプトのボタンのテキストは、Simulator がたまたま持っていた言語ではなく、この `locale` が予測するものになります。`preconditions.device.ios.locale` が固定済みの値と異なるシナリオは、warm な runner を再利用せず cold respawn を強制します（[BE-0320](../../roadmaps/BE-0320-ios-system-alert-locale-determinism/BE-0320-ios-system-alert-locale-determinism-ja.md)）。label の対応表（英語と日本語）にない言語では、`handleSystemAlert` ステップはボタンの位置で答えます。同じ言語の `interrupts` にある `systemAlert` のエントリは、デバイスを操作する前にシナリオを失敗させます（[BE-0445](../../roadmaps/BE-0445-system-alert-locale-agnostic-answer/BE-0445-system-alert-locale-agnostic-answer-ja.md)） |
| `launch_env` / `launch_args` | `subject.launch.env` / `subject.launch.args` | シナリオの `preconditions.subject.launch.env` は環境変数にキーごとにマージし、`.args` は引数の後ろに追記します。`launch.args` は iOS 専用です |
| `reinstall` | `subject.reinstall` | iOS と Android: 各シナリオの前にどこまで状態を戻すかを、弱いものから順の 1 本の段階で決めます。`overwrite` はアプリの上に install してデータを残します。`clean` は uninstall してから install します。`erase` はデバイス全体を wipe してから install します（デバイス全体の wipe がない Android では `clean` と同じです）。install には `subject.path` が必要です。シナリオの `preconditions.subject.reinstall` が優先し、どちらも未設定なら組み込みの `clean` を使います（[BE-0452](../../roadmaps/BE-0452-target-config-restructure/BE-0452-target-config-restructure-ja.md)）。`bajutsu run --erase` はすべてのシナリオを `erase` に引き上げ、`--no-erase` は `erase` を `clean` に下げます。`erase` は廃止した `run.erase: true` の後継です。`run.erase` を書くと、このキーを示してロード時に失敗します。`subject` グループを持たない `defaults` では `defaults.platforms.<platform>.subject.reinstall: erase` と書きます（[BE-0473](../../roadmaps/BE-0473-config-run-group-and-interrupts/BE-0473-config-run-group-and-interrupts-ja.md)） |
| `deeplink` | `subject.launch.deeplink` | iOS と Android: 起動後にアプリが開く URL です。シナリオの `preconditions.subject.launch.deeplink` がこれを置き換えます |
| `seed_photos` | `runsOn.ios.seedPhotos` / `runsOn.android.seedPhotos` | 起動前に順に投入する画像です。これで写真ピッカーが既知の画像を表示します。パスは config ファイルを基準に解決します。シナリオの `preconditions.device.<platform>.seedPhotos` がリストを置き換えます。iOS は erase の経路で Simulator の写真ライブラリに投入し、`selectPhotos` が既知のライブラリを指せるようにします。重ね合わせたあとのリストが空でなければ、実効の `subject.reinstall: erase`（シナリオの値、なければターゲットの値に、`--erase` / `--no-erase` を反映したもの）が必要で、なければデバイスを操作する前に終了コード 2 で終わります。Android にはデバイス全体の wipe がないため、Bajutsu 専用のディレクトリ（`/storage/emulated/0/Pictures/Bajutsu`）に投入します。シナリオごとにこのディレクトリを空にし、2037-01-01 から始まる更新時刻を昇順に付けて（これで投入した画像がデバイス自身の画像より前に並びます）画像を送り、メディアスキャナに再スキャンを依頼します。そのため Android では `erase` が要らず、デバイス上のほかの画像にも触れません。リストが空でも、以前の投入が作ったディレクトリは空にします。メディアストアは更新時刻より EXIF の撮影日時を優先するので、この並び順が成り立つのは撮影日時を持たない画像です。スキャンは起動後に終わるので、シナリオは投入した画像が現れるのを待ってから選びます |
| `start_when` | `subject.startWhen` | 任意の `startWhen: { exists: { id: … } }` です。run を始める前に launch が出現を待つセレクタで、既定の「アプリが 2 要素以上を描画した」判定の代わりになります。`interrupts` のエントリが `condition` に使う形で書き、`negate` は付けません。最初の操作画面が常時表示のクロームの上に出るモーダルであるアプリ向けです（要素数の判定はモーダル提示前に返ってしまうことがあります）。`id` / `idMatches` はシナリオのセレクタと同様に OR 候補のリストを受け付けるので（`startWhen: { exists: { id: [stable.row.1, stable_row_1] } }`。BE-0221）、native な id 構文が異なる target も 1 つの `startWhen` で扱えます。固定 sleep ではなく条件待ちです。指定するのは、その target の**すべて**のシナリオが同じ画面から始まるときに限ります。シナリオごとに最初の画面が異なる場合は、各シナリオの先頭に `wait` ステップを置いてください。readiness の最も強いシグナルは引き続き `startWhen` です。iOS では、`BajutsuKit` の画面遷移 observer（BE-0310）を組み込んだ target が、namespace／要素数のヒューリスティックの上に、起動以降に報告された画面遷移という段を設定不要で得ます。ただし明示的な `startWhen` はそれより上位です。observer のシグナルが判定を担うのは、`startWhen` が設定されていないときだけです |
| `id_namespaces` | `subject.idNamespaces` | doctor が参照します |
| `reserved_namespaces` | トップレベルの `reservedNamespaces` | 情報用です（doctor は app の `idNamespaces` のみで採点します） |
| `evidence_dirs.scenarios` | `paths.scenarios` | このターゲットのシナリオディレクトリです。`run --target` は配下の `*.yaml` を全件読み、`record` は新規をここへ書きます。config ファイル自身のディレクトリ基準の相対パス（`subject.path` や兄弟の `paths.baselines` / `.schemas` / `.goldens` も同様）で、`bajutsu` をどこから実行しても config は同じ挙動になります（BE-0242）。`run --scenario` / `record --out` で上書きします |
| `capture` | `evidence.capture` | 既定証跡です（[evidence の注記](evidence.md#証跡の指示方法3-つ)） |
| `redact` | `evidence.redact`（defaults ∪ ターゲット） | マージします（下記） |
| `run_defaults.network` | `evidence.collectNetwork` | run が `request` アサーションのためにアプリの通信を収集するかどうかです。**`--network`/`--no-network` ＞ これ ＞ ビルトイン既定のオン**の順で解決します |
| `visual_compare` | `evidence.visualCompare` | `visual` アサーションが自分の `compare` を書かないときの比較方法です。`exact` か `pixelmatch` を取り、ビルトイン既定は `exact` です |
| `secrets` | `evidence.secrets`（defaults ∪ ターゲット） | `${secrets.X}` を宣言する環境変数名です。実値は証跡でマスクします（[evidence](evidence.md#マスキングredact)） |
| `ai` | `ai`（defaults < ターゲット、フィールドごと） | AI 経路のプロバイダ / モデル / エンドポイント / キー（[下記](#ai-プロバイダaibe-0047)）です。省略（`None`）なら環境だけで決まります |
| `doctor_thresholds` | トップレベルの `doctor.idCoverageOk` / `doctor.idCoverageFail` | doctor のグレード判定に使う id カバレッジのしきい値（[下記](#しきい値の設定doctorbe-0024)）です。既定は 0.9 / 0.7 です |

### redact のマージ

`defaults.evidence.redact` と `targets.<name>.evidence.redact` は、リストごとに **union** されます。`labels`、`headers`、`fields`、`unmaskHeaders` のそれぞれで和集合を取ります。さらにシナリオの `redact`（[evidence](evidence.md#マスキングredact)）が重なります。

`patterns`（[evidence](evidence.md#redactpatterns-による形のマスク)）は、ルールの `name` でマージします。

| ターゲット側の書き方 | 結果 |
|---|---|
| 新しい名前のルール | 継承したルールに追加 |
| 空のリスト | 継承したルールを維持 |
| 継承した名前を同じ `regex` と `replace` で定義 | 1件に統合 |
| 継承した名前を別の定義で指定 | ルール名を示して読み込みを中止 |
| `null` | 読み込みを中止 |

1回の実行で使う2つのターゲットは、同じ名前に別の定義を与えられません。そのような実行は、デバイスを
操作する前に両方のターゲット名を示して終了コード2で終了します。各ターゲットのリースの証跡には、その
ターゲット自身のルールを使います。実行全体の成果物には、すべてのルールを使います。シナリオの
`redact` には `patterns` を書けません。

### シークレット（`evidence.secrets`）

`evidence.secrets` は **環境変数名のリスト**で（`defaults.evidence` と `targets.<name>.evidence` の両方で宣言でき、ローダがマージするときに和集合にします）、シナリオが入力に使える `${secrets.X}` 変数の宣言元です。`bajutsu run` は実行時に、宣言された各名前を環境から解決し、その値を action に展開（`${secrets.X}`）したうえで、**証跡に現れる箇所すべてでその実値をマスク**します（[evidence](evidence.md#マスキングredact)）。シナリオ source には `${secrets.X}` トークンだけが残り、実値は残りません。

### システムアラートと TipKit（`hooks.interrupts`）

`hooks.interrupts` には、シナリオの途中で現れたときに run が自動で片付けるものを並べます。1 つのリストが 3 つの形のエントリを持ちます（[BE-0473](../../roadmaps/BE-0473-config-run-group-and-interrupts/BE-0473-config-run-group-and-interrupts-ja.md)）。エントリの形は、そのエントリが書くキーで決まります。そのため、読み手が値の型から形を推測する必要はありません。

| 形 | 必須のキー | 任意のキー | 片付ける対象 |
|---|---|---|---|
| 画面 | `condition` | `steps` | アプリ自身の要素ツリーに現れる差し込み画面（[シナリオ](scenarios.md#interrupts予測できない差し込み画面への対処)） |
| システムアラート | `systemAlert`、`choice` | `pollInterval`、`frozenScreenTimeout` | OS のプロンプト。システムアラートガードが答えます（[シナリオ](scenarios.md#systemalertシステムアラートガード)） |
| TipKit | `tipKit` | なし | Apple の TipKit のポップオーバー。iOS のターゲットだけが対象です（[シナリオ](scenarios.md#tipkit操作をブロックする-tipkit-の-tip)） |

```yaml
targets:
  showcase-swiftui:
    platform: ios
    subject: { id: com.bajutsu.showcase.ios.swiftui }
    hooks:
      interrupts:
        - condition: { exists: { id: [aerr_wait] } }   # アプリ内の画面
          steps:
            - tap: { id: [aerr_close] }
        - systemAlert: notifications                   # OS のプロンプト
          choice: grant
        - systemAlert: savePassword
          choice: deny
          frozenScreenTimeout: 20                      # このプロンプトだけに属する調整値
        - tipKit: dismiss                              # Apple の TipKit のポップオーバー
```

各キーが取る値は次のとおりです。

- `systemAlert` はプロンプトの名前です。`notifications`、`tracking`、`paste`、`savePassword`、`localNetwork` のいずれかを書きます。
- `choice` は `grant`、`deny`、`leave` のいずれかです。`leave` は、そのプロンプトに何も答えません。
- `pollInterval` は、待機中にガードが SpringBoard を確認する間隔（秒）です。ビルトイン既定は 1 秒です。
- `frozenScreenTimeout` は、ガード付きの待機が止まるまでに、固まった画面を許容する時間（秒）です。`0` はこの停止をオフにし、ビルトイン既定は 10 秒です。アプリ自身の要素ツリーに出るプロンプト（現在は `savePassword`）にだけ書けます。それ以外のプロンプトに書くと、値を読むものがないので読み込みに失敗します。
- `tipKit` は `dismiss` か `leave` です。プラットフォームが iOS でないターゲットに `tipKit` のエントリを書くと、読み込みに失敗します。

ローダは次の 3 つの誤りを拒否し、それぞれエラーメッセージで誤りを示します。2 つの形のキーを混ぜたエントリは失敗し、エラーは両方の形を示します。1 つのリストに同じプロンプトのエントリが 2 つある場合と、`tipKit` のエントリが 2 つある場合も失敗します。ターゲットに書くエントリは `target` を指定できず、その `steps` では `group` と `setMocks` を使えません。

config には、ガード全体をオンやオフにするキーがありません。`bajutsu run` に `--no-system-alert-handling` を渡さない限り、ガードは動きます。以前 `systemAlertHandling: false` と書いていたターゲットは、代わりに、答えないプロンプトごとに `choice: leave` を書きます。`visionInstruction` もなくなりました。`run` はモデルを一切読まず、`record` と `crawl` はコマンドラインの `--alert-vision-instruction` で指示を受け取ります。

シナリオ自身の `interrupts` も同じ 3 つの形を受け付け、ターゲットのエントリの上に重なります。

| 形 | ターゲットとシナリオのエントリの合わさり方 |
|---|---|
| 画面 | 連結します。ターゲットのエントリが先です |
| システムアラート | プロンプトごとに決まります。シナリオのエントリはターゲットの `choice` を置き換え、`frozenScreenTimeout` を省略した場合は、同じプロンプトのターゲットのエントリから引き継ぎます。それ以外のプロンプトは両方のものが有効です |
| TipKit | シナリオのエントリを使い、なければターゲットのエントリを使います。どちらにもなければオフです |

`pollInterval` は層ごとに決まります。シナリオ、`--alert-poll-interval`、ターゲットの順に見て、最初に値を持つ層が勝ちます。1 つの層の中では最小の値が勝ちます。短い間隔は、より長い間隔を求めたエントリの要求も満たすからです。固まった画面の上限はガード全体で 1 つです。その値は、プロンプトに答えるエントリのうちもっとも寛容なもの、つまり最大の値で、`0`（停止オフ）はどの値よりも優先します。各規則の詳しい説明は[シナリオ](scenarios.md#層の重ね方1-つのキーは-3-か所から届く)にあります。

### run とシナリオの前後で実行する外部コマンド（`hooks`、BE-0491）

シナリオが依存するテストデータは、どこかで用意しなければなりません。`targets.<name>.hooks` の下の
4 つのリストが、その用意と後片付けを外部コマンドで行います。コマンドは Web API 経由でデータを投入できます。
ファイルを置いたり、アプリ自身のサーバを起動したりもできます。さらに、出力ファイルを通じて値をシナリオへ
返せます。

これによってシナリオの DSL に `shell` ステップが入るわけではありません。
[BE-0036](../../roadmaps/BE-0036-utility-steps/BE-0036-utility-steps-ja.md) はそれを却下しました。
任意のコマンドを実行できるシナリオは可搬性を失い、レビュアーは何をしているか読み取れなくなります。
コマンドはターゲットの config に置き、運用者が責任を持ちます。シナリオ自身の `hooks` ブロックも、
ステップの列には入りません。

| リスト | 実行される時点 | 出力の有効範囲 |
|---|---|---|
| `beforeRun` | 最初のシナリオの前に 1 回 | run 全体 |
| `afterRun` | 最後のシナリオの後に 1 回。run から抜けるどの経路でも実行されます | — |
| `beforeScenario` | 各シナリオの前、アプリ起動より先 | そのシナリオ |
| `afterScenario` | 各シナリオの後、判定が確定してから | — |

```yaml
targets:
  web:
    platform: web
    subject: { url: "http://127.0.0.1:8787/index.html" }
    hooks:
      beforeRun:
        - name: server
          cmd: "./scripts/start-server.sh"    # サーバを起動し、応答するまで待って終了する
          timeout: 60
      beforeScenario:
        - name: user
          cmd: "./scripts/create-user.sh"     # userId=... を $BAJUTSU_OUTPUT へ書く
      afterScenario:
        - cmd: "./scripts/delete-user.sh"     # $BAJUTSU_HOOK__user__userId を読む
      afterRun:
        - cmd: "./scripts/stop-server.sh"
```

シナリオ側は、準備のためのステップを持たずに投入済みの値を読めます。

```yaml
- name: sign in as a seeded user
  steps:
    - type: { text: "${hooks.user.userId}", into: { id: login.username } }
```

#### 1 エントリのフィールド

| フィールド | 対象リスト | 意味 |
|---|---|---|
| `cmd` | すべて | コマンドです。シェルと同じ規則で分割し、シェルを介さずに実行します。パイプやリダイレクトには `sh -c` かスクリプトが必要です |
| `use` | すべて | `cmd` の代わりに、worker が `namedCommands` に挙げたコマンドの名前を指定します。エントリは `cmd` と `use` のどちらか一方だけを持ちます。`use` のとき `env` に書けるのは、そのコマンドについて worker が挙げた変数だけで、`cwd` は無視されます（[セルフホスティング](self-hosting.md#worker-が実行する-config-のコマンドbe-0492)） |
| `name` | すべて | 識別子です。`[A-Za-z][A-Za-z0-9_]*` の形で `__` を含まず、run が駆動するすべてのターゲットの 4 リストを通じて一意です。出力を読まれるエントリには必須です |
| `cwd`、`env` | すべて | 作業ディレクトリと追加の環境変数です。相対パスの `cwd` は config ファイル自身のディレクトリから解決します |
| `timeout` | すべて | コマンドに許す秒数です。既定は 300 です |
| `on` | `afterRun`、`afterScenario` | `always`、`success`、`failure` のいずれかです。既定は `always` です。シナリオの `cleanup` ルールと同じ語を使います |
| `mask` | すべて | true にすると、このエントリの出力値を `${secrets.*}` の値と同じようにエビデンスでマスクします。既定は false です |
| `when` | すべて | このエントリを実行する条件です。シナリオのタグ、ターゲット、プラットフォーム、route、環境変数で絞り込めます（[下記](#一部のシナリオでだけエントリを実行するwhenbe-0497)）。省略すると、常に実行します |
| `annotate` | `afterRun`、`afterScenario` | レポートの注釈パネルに出す名前です。指定したエントリでは、終了コードとタイムアウトが判定に影響しません（[下記](#判定に影響しない注釈annotatebe-0546)） |
| `files` | `annotate` を持つエントリ | run ディレクトリへコピーして、注釈からリンクするファイルのパスです。省略すると空です |

#### 実行の順序とライフサイクル

各エントリは、次のエントリが始まる前に完了まで実行されます。終了コードが 0 でない場合、または `timeout`
を超えた場合、そのエントリは失敗します。`timeout` 超過のときは、コマンドのプロセスグループ全体を停止します。

スクリプトが終了した後もプロセスが残ることがあります。たとえば、バックグラウンドで起動したサーバです。
Bajutsu はそのプロセスを追跡しません。停止もしません。そのため、サーバを起動するスクリプトは 2 つの責任を
負います。

- **準備完了の判定**：スクリプトは、サーバがリクエストを受け付けられるようになってから終了します。どの
  チェックを使うかは、そのサーバに合わせてスクリプトが選びます。HTTP でのプローブ、ポートの確認、ログの
  特定行のいずれでもかまいません。待ち時間はエントリの `timeout` が上限を与えます。固定 sleep ではなく
  条件待ちになります。
- **停止**：`afterRun` か `afterScenario` のエントリがサーバを停止します。

1 つのシナリオは次の順序で進みます。

1. `beforeScenario` のエントリを宣言順に実行します。
2. デバイスをリースし、アプリを起動します。
3. `setup` のステップ、`steps` と `expect`、`cleanup` のルールを実行します。
4. `on` が判定に一致する `afterScenario` のエントリを宣言順に実行します。

`beforeScenario` のエントリはアプリ起動より先に走るので、アプリは起動時に投入済みのデータを読めます。
`preconditions.inheritSetup: false` を設定したシナリオは、ターゲットの `setup` と 2 つのシナリオ用
リストをまとめてスキップします。2 つのリストは対になっています。`afterScenario` のスクリプトは、
`beforeScenario` のスクリプトが作ったものを片付けるのが普通です。ターゲットの `cleanup` はそのまま実行
されます。

1 つのシナリオが複数のターゲットを駆動することもあります。その場合、run は駆動するすべてのターゲットの
hooks を実行します。各リストの中では、シナリオが宣言した順にターゲットを処理します。`after` のリストは
逆順に処理するので、最後に準備したターゲットが最初に片付けられます。

シナリオも自身のコマンドを宣言でき、ターゲットのコマンドの内側で実行されます
（[scenarios](scenarios.md#hooks1-本のシナリオの前後で実行する外部コマンド)、
[BE-0501](../../roadmaps/BE-0501-scenario-command-hooks/BE-0501-scenario-command-hooks-ja.md)）。ターゲットの
すべてのシナリオが必要とするコマンドを、ここに書きます。

#### 一部のシナリオでだけエントリを実行する（`when`、BE-0497）

準備が必要なのは、スイートの一部のシナリオだけ、あるいはシナリオを実行する一部の場所だけということが
よくあります。エントリの `when` ブロックには、その両方を書けます。条件が成り立たなければ、Bajutsu は
エントリをスキップします。

```yaml
defaults:
  hooks:
    beforeRun:
      - name: mock
        cmd: "./scripts/start-mock.sh"
        when: { tags: [offline], env: { CI: null } }   # offline のシナリオで、CI の外のとき
    beforeScenario:
      - cmd: "./scripts/trust-certificate.sh"
        when: { platforms: [ios], routes: [ios-device] }
      - name: account
        cmd: "./scripts/create-payment-account.sh"
        when: { tags: [payments], exclude: [readonly] }
```

| フィールド | 条件が成り立つとき |
|---|---|
| `when.tags` | シナリオが、このタグのどれか 1 つ以上を持つとき |
| `when.exclude` | シナリオが、このタグを 1 つも持たないとき。`exclude` は `tags` より優先します |
| `when.targets` | 判定対象のターゲットが、このリストにあるとき。config が宣言していない名前は読み込みに失敗します |
| `when.platforms` | 判定対象のターゲットのプラットフォームが、このリストにあるとき。値は `ios`、`android`、`web`、`fake` です |
| `when.routes` | 判定対象のターゲットの route が、このリストにあるとき。値は `ios-simulator`、`ios-managed-simulator`、`ios-device`、`ios-live`、`android-emulator`、`android-device`、`web` です |
| `when.env` | `bajutsu run` のプロセスで、書いた変数がすべて一致するとき |

1 つのリストの中の値は「または」で、異なるフィールドどうしは「かつ」で組み合わせます。すべての
フィールドが空の `when` は、読み込みに失敗します。

`tags` と `exclude` の規則は、`bajutsu run` の `--tag` と `--exclude` がシナリオを選ぶ規則と同じです。
タグは文字列全体で比較し、大文字と小文字を区別します。条件は、コンポーネントとデータを展開した後のタグを
読みます。そのため、`tags` に `${row.*}` を書けば、データの行ごとに異なるタグを持てます。

**route** は、ターゲットが動く宛先の種類です。設定の対応表と同じ名前を使います
（[BE-0467](../../roadmaps/BE-0467-environment-specific-settings/BE-0467-environment-specific-settings-ja.md)）。
route は `--backend`、`--udid`、コマンドが従う `worker.yaml` の `environment`（[マシンが実行できるもの](#マシンが実行できるもの設定の外be-0450)）で決まります。iOS のターゲットは、Simulator なら `ios-simulator`、
AWS Device Farm のホストがアプリを入れて起動済みにした Simulator なら `ios-managed-simulator`
（[BE-0557](../../roadmaps/BE-0557-devicefarm-ios-simulator/BE-0557-devicefarm-ios-simulator-ja.md)）、実機なら `ios-device`、WebDriver のエンドポイントなら `ios-live` で動きます。Android のターゲットは、
`runsOn.android.kind` に応じて `android-emulator` か `android-device` で動きます。`routes: [android]` も
引き続き読み込め、Android の 2 つの route の両方を指します。Android の route は、BE-0518 で分けるまで
`android` の 1 つでした。`fake` のバックエンドには route がないので、`routes` の条件は成り立ちません。

##### 条件が判定するターゲット

`targets`、`platforms`、`routes` の 3 つは、同じ 1 つのターゲットについての条件です。そのターゲットは、
条件を書いた場所で決まります。

| 条件を書いた場所 | 判定対象のターゲット |
|---|---|
| `targets.<name>.hooks` のエントリ、setup ブロック、cleanup ルール | 持ち主の `<name>` |
| `target` を書いた setup ブロック | そのターゲット |
| シナリオのエントリ、setup ブロック、cleanup ルール | シナリオが駆動するいずれかのターゲット |

`defaults` やテンプレートからマージしたエントリは、受け取ったターゲットのものになります。たとえば
`defaults.hooks` に `when: { targets: [ios] }` のエントリがあるとします。`android` のターゲットが
受け取った写しは、両方のターゲットを駆動するシナリオでも実行されません。

`targets.<name>.hooks` に直接書いた条件が決して成り立たないときは、読み込みに失敗します。`targets` や
`platforms` が持ち主を含まない場合と、`routes` が持ち主のプラットフォームの route を 1 つも含まない
場合です。この検査は、`defaults` やテンプレートをマージする前の、ターゲット自身の記述を読みます。
そのため、マージで受け取った写しは、実行されなくても読み込みに成功します。

##### 環境変数

`env` は、変数名から文字列または null への対応です。文字列は、大文字と小文字を区別した完全一致を
求めます。null は、変数が未設定であることを求めます。空文字列を設定した変数は、設定済みとして扱います。
値は必ず引用符で囲みます。引用符のない `true` や `1` は、YAML のパーサが真偽値や数値として読むので、
読み込みに失敗します。

`env` は `bajutsu run` のプロセスの環境を読みます。`serve` の下では、そのプロセスは worker で動くので、
worker の環境で決まります。エントリ自身の `env` フィールドは関係しません。レポートは条件を書いたとおりに
表示し、変数の実際の値は表示しません。

##### エントリが読むシナリオ

| リスト | 読むシナリオ |
|---|---|
| `beforeScenario`、`afterScenario` | 前後に実行する対象のシナリオ。`afterScenario` のエントリは、`when` と `on` の両方を満たしたときに実行します |
| `beforeRun`、`afterRun` | run のシナリオ集合。`tags` は、どれか 1 つのシナリオが一致すれば成り立ちます |

`beforeRun` と `afterRun` では、`tags` のない `exclude` は読み込みに失敗します。そのような条件は、すべての
シナリオが除外タグを持つときしかエントリをスキップしないからです。

シナリオ集合には、エントリのターゲットを駆動するシナリオが入ります。

| コマンド | シナリオ集合 |
|---|---|
| `run` | `--tag` と `--exclude` を適用して残ったシナリオ。その run のすべての worker レーンにまたがります |
| `serve` が worker に渡すジョブ | そのジョブ自身のシナリオ。複数のファイルをまとめて実行すると、シナリオファイルごとに 1 つのジョブになり、各ジョブが 1 回の run になります |
| `audit` | `audit` が再生するシナリオ |
| `record`、`crawl`、`repl` | 空。これらのコマンドはシナリオファイルを実行しません |

`tags` か `exclude` を含む条件は、空の集合では成り立ちません。ほかのフィールドはシナリオを読まないので、
それらだけの条件は `record`、`crawl`、`repl` でも成り立ちます。各コマンドは、最初の hook の前に持ち主の
route を求めます。Bajutsu は、最初の `beforeRun` エントリの前に、集合と route と環境のスナップショットを
確定します。`afterRun` のエントリは、キャンセル後も同じ事実で判断します。

Bajutsu は、`beforeScenario` のエントリと、それを片付ける `afterScenario` のエントリを結び付けません。
両方に同じ `when` を書きます。条件の広い片付けのエントリは、そのまま実行されます。片付けの
エントリからは、スキップしたエントリの `BAJUTSU_HOOK__<name>__<key>` 変数は未設定に見えます。

##### 条件付きエントリの出力を読む

`${hooks.<name>.<key>}` を読むシナリオは、読む先のエントリの `when` を満たさなければなりません。満たさない
シナリオがあれば、終了コード 2 になります。エラーは、エントリ、条件、シナリオのタグ、駆動するターゲットを
示します。検査は 2 段階で行います。

| 条件のフィールド | 検査するシナリオ | 時点 |
|---|---|---|
| `tags`、`exclude`、`targets`、`platforms` | `--tag` と `--exclude` の選択に関係なく、展開後のすべてのシナリオ | 読み込むとき |
| `env`、`routes` | 選択されたシナリオ | 各 route が決まった後、最初の hook の前 |

`env` か `routes` を含む条件は、まとめて 2 段階目で検査します。ファイルだけでは決まらないからです。
`env` はマシンに、route は `--backend` や `--udid` のようなフラグに依存します。選択されず、`targets` も
書いていないシナリオは、実行できるターゲットが config に 1 つもないときだけ 1 段階目で失敗します。検査は、
ターゲットの `setup` と `cleanup` のステップにあるトークンにも及びます。ただし、実行しない setup ブロックと
cleanup ルールの中のトークンは検査しません。

スキップしたエントリは、ログファイルも出力ファイルも書きません。レポートは、エントリを `skipped (when)` と
条件で表示します。[`commandExecutions`](self-hosting.md#コマンドの記録) には `skipped` の判断が残ります。
worker のコマンドポリシーは、条件に一致しないエントリも検査します。

#### 失敗と判定

hook がアプリを判定することはありません。hook の失敗が run やシナリオを失敗させるのは、前提条件か後片付けが
成り立たなかったからです。何が成功かをコマンドが決めるわけではありません。

| 失敗した場所 | 影響 |
|---|---|
| `beforeRun` | シナリオは 1 つも実行されません。`always` と `failure` の `afterRun` エントリは実行されます。run は終了コード 2 になります |
| `beforeScenario` | そのシナリオは `beforeScenario: <name>: …` で失敗し、起動とステップをスキップします。そのシナリオの `afterScenario` エントリは実行されます |
| `afterScenario` | シナリオの `cleanup` と同じ規則です。成功していたシナリオではその失敗が判定になり、すでに失敗していた場合は既存の失敗の後ろに追記されます |
| `afterRun` | 各シナリオの判定はそのまま残ります。レポートに失敗が記録され、run は終了コード 2 になります |

先のエントリが失敗しても、後続の `afterScenario` と `afterRun` のエントリは実行されます。後片付けの残りを
やめることは、後片付けがまさに避けようとしている結果です。キャンセルされた run でも `after` の 2 つの
リストは実行されます（`SIGTERM`、または Web UI の Cancel ボタン）。その実行時間は、シナリオの `cleanup` が
使うキャンセル猶予時間の一部で上限が決まります。

表には例外が 1 つあります。[`annotate`](#判定に影響しない注釈annotatebe-0546) を持つエントリは、
非ゼロで終了しても、タイムアウトしても、判定を変えません。

#### 値の受け渡し：出力ファイルと環境変数

各エントリは、環境変数 `BAJUTSU_OUTPUT` が指す空のファイルを与えられて実行されます。コマンドは 1 つの値を
`key=value` の 1 行として書きます。キーの形は `name` と同じ規則に従います。不正な行はそのエントリを失敗
させます。打ち間違いが、黙って欠けた値に変わることはありません。

シナリオは `${hooks.<name>.<key>}` として値を読みます。run ループは `${secrets.*}` と同じく、アクション
実行の時点でトークンを置換します。シナリオが読めるのは、`beforeRun` の出力と、そのシナリオ自身の
`beforeScenario` の出力です。解決できないトークンは、デバイスに触れる前に run が拒否します。解決できない
形は 2 つあります。1 つは、`beforeRun` と `beforeScenario` のどちらにも存在しない名前を指すトークンです。
もう 1 つは、`inheritSetup: false` でスキップされる `beforeScenario` のエントリを指すトークンです。
コマンドが書かなかったキーはシナリオを失敗させます。そのメッセージは hook 名とキー名の両方を示します。

有効範囲にある後続のコマンドは、先のコマンドの出力を環境変数として読めます。変数名は
`BAJUTSU_HOOK__<name>__<key>` です。二重アンダースコアは対応を一意に保ちます。`name` とキーが `__` を
禁じているのはそのためです。各コマンドは、文脈を表す変数も受け取ります。

| 変数 | 設定される対象 |
|---|---|
| `BAJUTSU_RUN_ID`、`BAJUTSU_RUN_DIR`、`BAJUTSU_TARGET` | どのコマンドでも、すべてのエントリ（`sandbox` では run ディレクトリをマウントしないので `BAJUTSU_RUN_DIR` は未設定です） |
| `BAJUTSU_SCENARIO`、`BAJUTSU_SCENARIO_FILE`、`BAJUTSU_WORKER` | `beforeScenario` と `afterScenario` |
| `BAJUTSU_SCRATCH_DIR` | すべてのエントリ（`beforeRun` と `afterRun` には run のスクラッチディレクトリ、`beforeScenario` と `afterScenario` にはシナリオのもの） |
| `BAJUTSU_VERDICT`（`success` か `failure`） | `afterRun` と `afterScenario` |

スクラッチディレクトリは、生成した認証情報を置く場所です。システムの一時ディレクトリの下にあり、スイートと run ディレクトリのどちらにも含まれません。シナリオのディレクトリは 1 つのシナリオの間だけ存在します。run のディレクトリは、`beforeRun` の前から `afterRun` の後まで存在します。Bajutsu はどちらも削除します。強制終了した run が残したディレクトリは、後の run が削除します。

`BAJUTSU_WORKER` は `run --workers` でのワーカー番号です。シナリオの hooks は、そのシナリオを実行する
ワーカーの中で動きます。並列に走るシナリオは hooks も並列に実行します。共有状態に触れるスクリプトは、
この番号でデータやポートを選べます。シナリオごとにサーバを起動するスクリプトも同じようにできます。

#### コマンドが実行される場所と、実行の可否

コマンドは、シナリオを実行するマシンの上で動きます。

| run の起動方法 | hooks が実行される場所 |
|---|---|
| ターミナルや CI からの `bajutsu run` | そのマシン |
| `serve` の Web UI | ジョブをリースした `bajutsu worker` |
| デバイスクラウドのバッチ | バッチが `bajutsu run` を実行するデバイスクラウドのホスト |

hook が呼ぶ投入用の API や、hook が置くファイルは、そのマシンから到達できなければなりません。

あるマシンがある config のコマンドをそもそも実行するかどうかは、別の判断です。その判断はマシン側が持ちます。
worker の `worker.yaml` の `commandExecution` ブロックが、config の出所ごとにモードを定めます
（[セルフホスティング](self-hosting.md#worker-が実行する-config-のコマンドbe-0492)）。`use` のエントリは
worker が導入済みのスクリプトを指します。信頼できない config のコマンド行をすべて拒否する `named` モードの
worker でも、このエントリは実行できます。

Bajutsu の各コマンドは、自分に合うリストを実行します。

| コマンド | `beforeRun` / `afterRun` | `beforeScenario` / `afterScenario` |
|---|---|---|
| `run`（および `serve` が worker に渡すジョブ） | 実行します | 実行します |
| `audit` | 実行します | 実行します。run ループを通してシナリオを再生するためです |
| `record`、`crawl`、`repl` | 実行します | 実行しません。これらはシナリオファイルを実行しないためです |

#### sandbox のコンテナ（`hooks.sandbox`）

worker の `sandbox` モードでは、1 つのターゲットの hook エントリは 1 つのコンテナの中で実行されます。
そのコンテナは run の間ずっと生きています。`beforeRun` のスクリプトが起動したサーバは、`afterRun` まで
応答し続けます。コンテナの作り方は、ターゲットの `hooks.sandbox` ブロックで宣言します。

```yaml
hooks:
  sandbox:
    dockerImage: "node:20-slim"   # または dockerfile: config のディレクトリ内のパス
    ports: [8787]                 # worker のループバックインタフェースへ publish する
```

- **run ごとに 1 つのコンテナ**：Bajutsu は `beforeRun` の前にコンテナを起動します。そのとき、イメージの
  既定コマンドの代わりに待機用のコマンドを使います。各エントリは `docker exec` でその中で実行します。
  `afterRun` が終わると、Bajutsu はコンテナを削除します。
- **ポート**：`ports` の各ポートを、worker のループバックインタフェースの同じポートへ publish します。
  worker 上のブラウザやアプリは `127.0.0.1:<port>` でサーバに到達します。
- **ファイル**：worker が用意した config のディレクトリを読み取り専用でマウントします。出力ファイルを
  置くディレクトリは書き込み可能でマウントし、`BAJUTSU_OUTPUT` をコンテナ内のパスへ書き換えます。
  スクラッチディレクトリも書き込み可能でマウントし、`BAJUTSU_SCRATCH_DIR` はコンテナ内のパスを指します。
  そのパス配下の `storageState` は、コンテナの外のファイルへ読み替えます。
  run ディレクトリはマウントしないので、`BAJUTSU_RUN_DIR` はそこでは未設定のままです。

hooks が `sandbox` モードに当たるターゲットは、このブロックを必要とします。ブロックがなければ、デバイスを
扱う前に run が失敗します。そのメッセージはブロック名を示します。

#### エビデンス

コマンドの標準出力と標準エラー出力は run ディレクトリに記録されます。run 単位のリストは
`hooks/<list>/<target>/<name-or-index>.log` に書きます。シナリオ単位のリストは
`hooks/<list>/<target>/<scenario-index>/<name-or-index>.log` に書きます。レポートは各 hook フェーズを、
シナリオの番号付きステップとは別のブロックとして表示します。`setup` と `cleanup` もすでに同じ扱いです。

ログにもマスクが効きます。各コマンドは run ディレクトリの外にある生ファイルへ書きます。Bajutsu はその
ファイルを run ディレクトリへコピーするときに、`${secrets.*}` の値と `mask: true` のエントリの出力値を
置き換えます。生ファイルの置き場は所有者だけが読める権限を持ち、run の終わりに削除されます。コピーは
シンボリックリンクと通常ファイル以外を拒否します。この制限によって、sandbox のコマンドがマシン上の内容を
run のエビデンスへ持ち込むことはできません。

#### 判定に影響しない注釈（`annotate`、BE-0546）

チームは、アサーションが扱わない観点でも run を確認します。アクセシビリティの検査ツールや、
スクリーンショットの知覚的な比較がその例です。`annotate` を持つ `afterScenario` か `afterRun` の
エントリは、そうしたツールを実行して、残した結果をレポートに載せます。ツール側の変更は要りません。

```yaml
targets:
  web:
    hooks:
      afterScenario:
        - cmd: "sh -c 'a11y-check --out /tmp/a11y-$BAJUTSU_WORKER.html'"
          annotate: Accessibility
          files: ["/tmp/a11y-$BAJUTSU_WORKER.html"]
```

`report.html` は、このエントリを「Annotations (not part of the verdict)」という見出しのパネルに表示します。
`afterScenario` のエントリはそのシナリオの欄に、`afterRun` のエントリは run 全体の欄に現れます。1 行には、
名前、エントリのラベル、コマンドの終わり方、ログとファイルへのリンクが並びます。Bajutsu はログやファイルの中身を
解釈しません。JUnit と Common Test Report Format（CTRF）の出力に注釈は含まれません。`on` や `when` で
スキップしたエントリと、後片付けの時間切れで実行しなかったエントリは、行になりません。

| 起きたこと | 判定への影響 |
|---|---|
| 終了コード 0、非ゼロの終了コード、`timeout` の超過 | ありません |
| worker のポリシーがコマンドを拒否する、`use` の指すコマンドがない | エントリは失敗します |
| 実行ファイルがないなどの理由で、コマンドを起動できない | エントリは失敗します |
| `$BAJUTSU_OUTPUT` のファイルが不正、または読めない | エントリは失敗します |

したがって、確認ツールが壊れていても run は成功します。読み手は終了コードとログで気付きます。ツールの実行を
必須にするチームは、`annotate` を持たない別のエントリで実行を確かめます。

`files` に書けるのはファイルのパスだけで、次の規則に従います。

| 観点 | 規則 |
|---|---|
| パス | 場所を問わないファイルです。相対パスはエントリの `cwd` が起点です。`cwd` がない場合と `use` のエントリでは、宣言したファイルのディレクトリが起点です |
| 変数 | Bajutsu がエントリに設定する `BAJUTSU_*` 変数を展開します。並列の worker は 1 つのパスを共有せずに済みます。それ以外の `BAJUTSU_*` を含むパスは何も収集せず、行に変数名を表示します。`BAJUTSU_OUTPUT` や worker 自身の環境の変数がその例です |
| 種類 | 通常ファイルだけです。シンボリックリンク、ディレクトリ、glob は扱いません |
| サイズ | 1 ファイルあたり 32 MiB までです。超えるファイルはコピーせず、行に理由を表示します |
| ファイルがない | 行に理由を表示します。判定は変わりません |
| 古いファイル | Bajutsu はパスにあるものをコピーします。以前の出力はコマンド側で削除します |
| マスク | UTF-8 のテキストは秘密の値をマスクします。それ以外はそのまま保存し、行に「not masked」と表示します |

コピー先は run ディレクトリの `annotations/` です。コピーするのは worker です。そのため、worker のポリシーが
エントリの出所のコマンド行をホストで実行できる場合に限り、ファイルを収集します
（[セルフホスティング](self-hosting.md#worker-が実行する-config-のコマンドbe-0492)）。`sandbox` や、
コマンド行を拒否するモードでは、`use` のエントリでも何もコピーせず、行に理由を表示します。

添付ファイルには任意の HTML を置けます。`serve` は添付ファイルに `Content-Security-Policy: sandbox`
ヘッダーを付けて送るので、中のスクリプトが `serve` の権限で動くことはありません。オブジェクトストレージは
このヘッダーを付けられないため、そこから配信するファイルは、開かずにダウンロードされます。

#### 再利用できる hooks コンポーネント（`hooks.use`、BE-0512）

**hooks コンポーネント**は、1 つの準備とその後片付けを 1 つのファイルにまとめたものです。データを作るコマンド、
そのデータを使うステップ、データを消すコマンドが入ります。ターゲットやシナリオが `hooks.use` でファイルを適用すると、
一式がそのまま付いてきます。6 つのリストを config ごとに並べて書き写す必要はなくなります。

コンポーネントファイルは 1 つのマッピングです。どのフィールドも省略できますが、6 つのリストのどれかには
エントリが 1 つ以上必要です。

| フィールド | 内容 |
|---|---|
| `params` | 呼び出し側が渡す名前です。ファイルの中では `${params.<name>}` で読みます |
| `beforeRun`、`afterRun` | コマンドのエントリです。[1 エントリのフィールド](#1-エントリのフィールド)と同じフィールドを持ちます |
| `beforeScenario`、`afterScenario` | 同じフィールドを持つコマンドのエントリです |
| `setup` | シナリオの `setup` と同じステップです |
| `cleanup` | シナリオの `cleanup` と同じ後片付けのルールです |

```yaml
# hooks/seeded-user.hook.yaml
params: [plan]
beforeScenario:
  - name: user
    cmd: "./create-user.sh ${params.plan}"   # userId=... を $BAJUTSU_OUTPUT に書く
setup:
  - type: { text: "${hooks.user.userId}", into: { id: login.username } }
  - tap: { id: login.submit }
cleanup:
  - on: always
    steps:
      - tap: { id: session.logout }
afterScenario:
  - cmd: "./delete-user.sh"                  # $BAJUTSU_HOOK__user__userId を読む
```

ファイルの中のステップは、ステップのコンポーネントを `use` で呼べます。ほかの `hooks` コンポーネントは
適用できず、`interrupts` と `sandbox` も持てません。ターゲットの `setup` と同じく、`group` と `setMocks` は
使えません。Bajutsu は config を読み込むときに、`cmd`、`env` の値、ステップの `${params.*}` を置き換えます。
`cmd` は先に引数へ分割するので、空白や引用符を含む値も 1 つの引数に収まります。足りないパラメータや
未知のパラメータがあると、読み込みは止まります。相対パスの `cwd` と、`cwd` を省いたエントリは、
コンポーネントファイルのあるディレクトリを基準にします。コンポーネントとスクリプトを一緒に移せます。
ファイルは config ディレクトリの内側に置きます。シナリオのディレクトリ直下には置けません。そこにある
トップレベルの `.yaml` は、すべてシナリオとして読み込まれるからです。

ターゲットやシナリオは、`hooks` の下の `use` リストでファイルを適用します。

```yaml
targets:
  web:
    hooks:
      use:
        - hook: ./hooks/seeded-user.hook.yaml
          with: { plan: free }
```

```yaml
- name: upgrade offer
  hooks:
    use:
      - hook: ../hooks/seeded-user.hook.yaml
        with: { plan: premium }
        as: premium
        when: { tags: [payments] }
```

| フィールド | 意味 |
|---|---|
| `hook` | コンポーネントファイルです。エントリを書いたファイルを基準に解決します |
| `with` | パラメータの値です |
| `as` | 2 つの適用を区別する別名です |
| `when` | 適用全体にかけるタグの条件です。`tags` と `exclude` を取ります |

シナリオは run ではありません。そのため、`beforeRun` か `afterRun` を持つコンポーネントを、シナリオは
適用できません。読み込みが止まり、該当のフィールドを示します。どちらかのリストを持つコンポーネントの `when` には、
run レベルのエントリと同じく、空でない `tags` が要ります。コンポーネントの中のエントリが自分の `when` を持つ
場合は、両方の条件を満たす必要があります。コンポーネントの出力を読むシナリオは、その適用の `when` も満たします。

コンポーネントは、すぐ横に直接書いたエントリを包みます。

| リスト | 順序 |
|---|---|
| `beforeRun`、`beforeScenario`、`setup` | `use` の順にコンポーネント、そのあとに直接のエントリ |
| `cleanup`、`afterScenario`、`afterRun` | 直接のエントリ、そのあとに `use` の逆順でコンポーネント |

そのため、後片付けは準備と逆の順序で動きます。上の seeded-user コンポーネントを例にします。1 つのシナリオは
まず `create-user.sh` を実行し、アプリを起動してサインインします。続いて自分のステップを実行し、
サインアウトします。最後に `delete-user.sh` を実行します。ターゲットのエントリとコンポーネントは、
シナリオ自身のものの外側にとどまります（[実行の順序とライフサイクル](#実行の順序とライフサイクル)）。

`preconditions.inheritSetup: false` のシナリオは、ターゲットのコンポーネントが足す `setup`、
`beforeScenario`、`afterScenario` を飛ばします。直接書いたものも飛ばします。
そのコンポーネントの `cleanup` は動きます。例外は、同じコンポーネントが `setup` か `beforeScenario` も足している場合です。
その後片付けは、準備されていないデータを読んでしまうので、飛ばします。

コンポーネントが宣言する名前は、ターゲットごとに 1 つの名前空間を持ちます。そのため、2 つのターゲットが
テンプレート経由で同じコンポーネントを共有でき、`${hooks.user.userId}` は、そのステップやアサーションが属する
ターゲットの値を読みます。直接書いたエントリの名前は、run 全体で一意という規則のままです。2 つのエントリが
同じ名前に答えてしまう場合は `as` を書きます。たとえば 1 つのシナリオが同じコンポーネントを 2 回適用する場合です。

`as: premium` なら、コンポーネントの外のステップは `${hooks.premium.user.userId}` を読みます。
コマンドが読むのは `BAJUTSU_HOOK__premium__user__userId` です。コンポーネントの中の名前は `user` のままです。
名前が衝突すると読み込みが止まり、2 つのエントリを示します。Bajutsu が 2 つの値の一方を選ぶことはありません。

`defaults`、テンプレート、ターゲットは、それぞれ `hooks.use` を持てます。リストは置き換えではなく、層の順に
結合します。置き換えにすると、共有のコンポーネントが気付かないうちに消えるからです。後の層のエントリは、
解決後の `hook` のパスと `as` がどちらも同じ前のエントリを置き換えます。両方を残すには、後の層に `as` を書きます。
`null` を書くとリスト全体を消せます。テンプレートファイルの中のパスは、そのファイルを基準に解決します。

レポートは、コンポーネントが足したコマンドとステップごとに、コンポーネントファイルの名前を示します。
Bajutsu は、足されたコマンドをデバイスを扱う前に、直接書いたエントリと同じように確認します
（[セルフホスティング](self-hosting.md#worker-が実行する-config-のコマンドbe-0492)）。設計は
[BE-0512](../../roadmaps/BE-0512-reusable-hook-components/BE-0512-reusable-hook-components-ja.md) にあります。

### 環境ごとの設定（`runsOn.ignoredSettings`、BE-0467）

最初のステップより前にデバイスへ届く設定には、環境によって適用できないものもあります。iOS Simulator は `simctl erase` でデバイスを消去しますが、実機の iPhone や WebDriver のエンドポイントではこのコマンドを実行できません。ブラウザにはアプリの起動がないので、`subject.launch.env` を渡す先もありません。各設定の扱いは、環境のルートごとに 1 つある表で決まります。iOS のルートは、Simulator、Device Farm の managed Simulator、実機、ライブ WebDriver です。ほかに Android エミュレーター、Android 実機、Web のルートがあります。2 つの Android の表は、現状では同じ値を持ちます。

| サポート | 意味 | 実行時の動作 |
|---|---|---|
| `supported` | ルートがその設定を適用する | 適用します |
| `satisfied` | 設定が求める状態を、ルートがすでに保証している（Web の実行は毎回新しいブラウザコンテキストで始まるので、消去済みである） | 何もしません |
| `unsupported` | ルートがその設定を適用できない | ターゲットが無視を宣言していない限り、デバイスに触る前に失敗します |

対象の設定と、それぞれの元になるフィールドは次のとおりです。

- `erase`：`subject.reinstall: erase`
- `install`：`subject.path` のインストール（`subject.reinstall` はその方式）
- `permissions.<service>`：シナリオの `permissions` の各サービス
- `seedPhotos`：`runsOn.ios.seedPhotos` または `runsOn.android.seedPhotos`
- `locale`：`runsOn.ios.locale` または `runsOn.android.locale`
- `launchEnv`、`launchArgs`、`deeplink`：`subject.launch.env`、`subject.launch.args`、`subject.launch.deeplink`

ルートが適用できない設定は、run の preflight でシナリオを失敗させます。失敗のメッセージは、その設定、ターゲット、無視するための宣言を示します。各環境は起動時にも、適用できない設定をもう一度拒否します。そのため、`record` や `crawl` のように直接リースする場合も、適用できない設定は通りません。

唯一の逃げ道は、ターゲットの `runsOn.ignoredSettings` です。設定のキーに、その設定なしで実行する理由を書きます。このマップは同じ環境を表すので、`runsOn` の中で宛先のブロックと並べて置きます。[BE-0473](../../roadmaps/BE-0473-config-run-group-and-interrupts/BE-0473-config-run-group-and-interrupts-ja.md) が `run` グループを廃止するまでは、`run.ignoredSettings` という名前でした。

```yaml
targets:
  iphone-device:
    platform: ios
    subject: { id: com.example.app }
    runsOn:
      ios: { kind: device }
      ignoredSettings:
        erase: "A real device keeps app data; this lane accepts state from earlier runs"
```

無視を宣言した設定は適用されません。run のレポートには、その設定がターゲット名と理由とともに載ります。`manifest.json` では各シナリオの `ignored_settings` に、HTML レポートでは Environment パネルの「ignored settings」表に載ります。JUnit では testcase の `bajutsu.ignoredSettings` プロパティに、CTRF ではテストの `extra` の `ignoredSettings` に入ります（[レポート](reporting.md)）。どれも判定の横に添える情報で、判定には影響しません。起動時にも、その設定を示す警告がログに出ます。`record` や `crawl` のようにレポートを書かない lease では、この警告で無視された設定を確認できます。この宣言は config の読み込み時に検証され、未知のキーや空の理由はエラーになります。無視する設定は 1 つの環境に属するものなので、`defaults.platforms.<platform>.runsOn` には書けません。古くなった宣言は、run の preflight で失敗します。ルートがその設定へ対応したとき、古い宣言が退行を隠すのを防ぐためです。宣言が古いと判定するのは、ターゲットの kind の集合に含まれるすべての kind が、その設定をサポートまたは保証している場合です。たとえば `kind: [simulator, device]` で `erase` を無視するターゲットは、実機側で消去できないので、Simulator の run でもこの検査を通ります。kind を持たないルート（`web`、`ios-live`、managed Simulator）は、そのルート自身の表で判定します。シナリオ側では設定の無視を宣言できません。シナリオは、どの環境でも同じテストの定義であり続けます。

同じ表は、デバイスを使う前のさらに 2 か所でも判定に使います。`--config` と `--target` を付けた
`bajutsu lint` は、ステップのチェックと並べて設定のチェックを行い、デバイスを必要としません（[cli](cli.md#lint)）。
serve は、ジョブが有効にする設定をもとにジョブを振り分けます。そのため、ジョブはその設定を適用できる
ルートのワーカーにしか渡りません（[self-hosting](self-hosting.md#能力に基づくキューの振り分けbe-0166)）。

### 実機用 runner の署名（設定の外、BE-0456）

iOS の実機では、ユーザー自身の Apple Developer チームで署名した XCUITest runner が必要です。ターゲットの設定には、この署名に関する値を意図して入れていません。設定はリポジトリとともに共有されるので、そこに書いた Team ID がほかのすべてのユーザーに届いてしまうためです。代わりに、リポジトリの外に置くユーザーごとの署名ファイルが、bundle identifier、チーム、署名方式を持ちます。

`bajutsu runner build --device` がこのファイルを読みます。以後、`runsOn.ios.kind: device` を指定して `driver.runner.testRunner` を指定しないターゲットは、そのビルドに解決します。ファイルの形式と探索順は [iOS の実機](ios-device-cloud.md#署名ファイル)で説明しています。

### マシンが実行できるもの（設定の外、BE-0450）

設定ファイルはターゲットを記述し、アプリケーションのチームが書きます。1 台のマシンで何を実行できるかは別の事実で、それを知っているのはマシンの運用者です。そこで、別のファイル `worker.yaml` がこの事実を記述します。内容は、ワーカーの environment、ワーカーが提供するドライバ、1 つのシナリオが持てるターゲットの数です。設定ファイルはこれらのキーを持ちません。サーバのワーカーは、ジョブをリースしてから設定ファイルを読みます。それでは、どのジョブのために何を広告するかを決めるのに間に合いません。ファイルは `bajutsu run --worker-config <path>` と `bajutsu worker --worker-config <path>` で指定します。指定しなければ、同梱の既定のファイルを使います。ファイルの形式と検査は、[このマシンで何を実行できるか](drivers.md#worker-の能力検査be-0450)で説明しています。

run をどこで実行するかも同じ種類の事実なので、ターゲットの外へ移りました（[BE-0452](../../roadmaps/BE-0452-target-config-restructure/BE-0452-target-config-restructure-ja.md)）。1 つのプラットフォームのデバイスを提供する Appium のグリッドは、`worker.yaml` の `appium` environment として書きます。

```yaml
version: 1
environment: appium
appium:
  endpoint: https://grid.example.com/wd/hub   # グリッドの Appium / WebDriver のアドレス
  platform: ios                               # 現時点で取れる値はこれだけ
drivers: [xcuitest, adb, playwright, fake]
```

デバイスを駆動するコマンドは、いずれも `--worker-config` でこのファイルを受け付けます。`run`、`record`、`crawl`、`repl`、`audit`、`doctor`、`bajutsu mcp` です。グリッドのプラットフォームのターゲットは、エンドポイントをデバイスとして使います。同じシナリオのほかのターゲットは、このマシンに残ります。エンドポイントは 1 台のデバイスとして数えるので、グリッドのターゲットを 2 つ持つシナリオを run は拒否します。`--udid` は URL を受け付けなくなりました。Device Farm のファンアウトは、バッチの provider を指定しません。ターゲットの旧 `cloudBatch` もありません。サーバは、ファンアウトの各ジョブをターゲットのプラットフォームで振り分けます（[Device Farm](devicefarm.md)）。

### ビルド済みの Android ランナー

adb バックエンドは、常駐 UI Automator サーバーを通すと画面を速く読めます。サーバーの実体は、2 つの APK（Android Package Kit、Android のアプリ形式）ファイルです（[drivers](drivers.md#adbandroid)）。
`driver.runner.apkDir` には、ビルド済みの `server-debug.apk` と `server-debug-androidTest.apk` を置いたディレクトリを指定します。相対パスは config ファイルを基準に解決します。

```yaml
targets:
  showcase-android:
    platform: android
    subject: { id: com.example.app }
    driver:
      runner: { apkDir: runners/bajutsu-runner-android }
```

| 設定 | 挙動 |
|---|---|
| `apkDir` が未設定 | checkout のビルド出力があれば使う |
| `apkDir` を設定し、2 ファイルが揃っている | その 2 ファイルをインストールする |
| `apkDir` を設定し、ファイルが欠けている | 欠けたファイル名を示すエラーで run を停止する |
| `BAJUTSU_ADB_RESIDENT=0` | `apkDir` の指定にかかわらず常駐サーバーを使わない |

サーバーのプロトコル番号は、Bajutsu の番号と一致する必要があります（[drivers](drivers.md#ランナーのプロトコル番号)）。

### 実機のホストアドレス（`driver.runner.hostAddress`）

実機の iOS デバイスは、ホストとループバックを共有しません。そのため実機上のアプリは、ホストのアドレスを使ってネットワークの collector に接続します。デフォルトでは、実行のたびに、ホストの有効なインタフェースが持つ経路のあるアドレスをすべてアプリに渡します。アプリは、最初に応答したアドレスを使います。ホストのインタフェースには、実機から届かないものも含まれる場合があります。`driver.runner.hostAddress` は、渡すアドレスを指定したもの（カンマ区切り）に絞ります。

```yaml
targets:
  my-app:
    platform: ios
    subject: { id: com.example.app }
    runsOn: { ios: { kind: device } }
    driver:
      runner: { hostAddress: 192.168.1.20 }
```

環境変数 `BAJUTSU_HOST_ADDRESS` は、この設定より優先します。ジョブごとにアドレスが変わるホストでは、設定を書き換えず、実行ごとに環境変数で指定できます。シミュレータでは、この設定は何もしません。取り決めの仕組みは [iOS を実機とデバイスクラウドで動かす](ios-device-cloud.md) で説明しています。

### AI プロバイダ（`ai:`、BE-0047）

AI 経路、すなわち `record`、`crawl`、`triage --ai` は、任意の `ai` ブロックで設定した一つのプロバイダを通じてモデルへ到達します。このブロックは `defaults` と `targets.<name>` の両方で宣言でき、**フィールドごと**にマージされます（同じフィールドはターゲット側の値が勝ちます）。解決結果は `Effective.ai` に入るので、CLI と `serve` が一つの真実を共有します。これが「あなたの AI、あなたのキー、あなたのデータ」を支える仕組みです。どの AI 経路も、あなたが設定したキーとエンドポイントの下で動き、決定的な `run` ゲートはモデルをまったく呼びません（[BE-0047](../../roadmaps/BE-0047-ai-data-sovereignty/BE-0047-ai-data-sovereignty-ja.md)）。

```yaml
defaults:
  ai:
    provider: api-key                        # 登録済みのプロバイダ名。現状は api-key（既定）/ bedrock / ant / claude-code / none（AI 経路をすべて無効化）
    model:    claude-opus-4-8                 # 任意: その経路の既定モデルを上書き（環境変数 BAJUTSU_AI_MODEL でも可）
    effort:   high                            # 任意: 推論エフォート low/medium/high/xhigh/max（BAJUTSU_AI_EFFORT でも可）。claude-code
    language: auto                            # 任意: AI が生成する文章の出力言語 ja/en/auto（BAJUTSU_AI_LANGUAGE でも可）
    baseUrl:  https://ai-gateway.internal/v1  # 任意: 自己ホストのゲートウェイ / 社内プロキシ（api-key プロバイダ）
    keyEnv:   ANTHROPIC_API_KEY               # キーを保持する環境変数の「名前」。キーの値そのものは置かない
```

- **プロバイダは単一のインターフェースの背後に置かれたバックエンドです**（[BE-0104](../../roadmaps/BE-0104-vendor-neutral-ai-backend/BE-0104-vendor-neutral-ai-backend-ja.md)）。AI 経路は、プラットフォームが `Driver` インターフェースの背後のバックエンドであるのと同じように、ベンダー中立なシーム（`bajutsu/ai`）を通じてのみモデルへ到達します。そのため `provider` は固定された集合ではなく、**レジストリで検証される開放型**の値です。現在は `api-key`、`bedrock`、`ant`、`claude-code` のアダプタが同梱されています。前の三つは Anthropic アダプタを共有し、名前は認証手段を表します（直接の API キー、Bedrock の AWS 資格情報、`ant` CLI の OAuth トークンです。BE-0163。旧称 `anthropic` は今も `api-key` として解決されます）。`claude-code`（[BE-0176](../../roadmaps/BE-0176-claude-code-ai-backend/BE-0176-claude-code-ai-backend-ja.md)）はローカルの `claude` CLI をサブプロセス起動する別個のアダプタです。未知の名前は AI 経路が最初にプロバイダを解決する時点で明確なエラーとともに fail closed になります。この検証は config の読み込み時ではなく AI 層で行います。決定的なコアは AI プロバイダのスタックを import してはならないため（[BE-0112](../../roadmaps/BE-0112-layer-boundary-enforcement/BE-0112-layer-boundary-enforcement-ja.md)）、config は名前をそのまま受け取り、正当な名前を保持するレジストリが未登録の名前を拒否します。モデルファミリ（たとえば OpenAI 互換エンドポイント）の追加はアダプタの登録にあたり、下記の秘匿化とフェイルクローズの保証を構造上そのまま受け継ぎます。もう1つ `none` という名前も登録されています。これはベンダーではなくスイッチで、続く2つの項目で説明します。
- **`none` は「このリポジトリでは AI 経路を一切走らせない」という表明です**（[BE-0394](../../roadmaps/BE-0394-ai-provider-none-kill-switch/BE-0394-ai-provider-none-kill-switch-ja.md)）。`none` プロバイダのアダプタは何もしません。`provider: none` と書くだけで、あらゆる AI 経路が同時に無効になります。`record`、`crawl`、`triage --ai` は設定名を告げて終了コード 2 で終わります。プロバイダのファクトリはバックエンドを返さずに例外を送出するため、どのコード経路も AI バックエンドを構築できません。`run` はどちらの向きにも無関係です。[BE-0402](../../roadmaps/BE-0402-run-alert-guard-drop-vision-fallback/BE-0402-run-alert-guard-drop-vision-fallback-ja.md) 以降、無効にすべき AI 経路をそもそも持ちません。

  プロバイダのキーを環境に置かないだけでも、ほぼ同じ挙動は得られます。この設定が足すのは、レビュアーが読める形の方針です。キーの不在はリポジトリのどこにも意図を残しません。`record` でシナリオを書くために export したキーは、以後のどのシェルでもオーサリング経路をモデルに接続したままにします。設定は環境変数より優先されます。コミットした `provider: none` は、環境を誰も管理していない継続的インテグレーション（CI）のランナーでも `BAJUTSU_AI_PROVIDER` に覆されません。プロバイダを何も指定していないマシンで 1 度だけ実行したい場合は、`BAJUTSU_AI_PROVIDER=none` を従来どおり使えます。

  `defaults` と `targets.<name>` のマージ規則は変わりません。`defaults` で AI を無効にしたうえで、特定のターゲットだけ有効に戻すこともできます。有効に戻す行は、誰の目にも触れない環境変数ではなく、同じファイルのなかでレビュアーが読む一行になります。
- **`serve` の Settings のドロップダウンは `none` を提示しません。** プロバイダは登録されていますが**選択可能ではない**ため、`/api/provider` は HTTP 400 で拒否します。組織の Settings での選択は `BAJUTSU_AI_PROVIDER` としてのみ起動するジョブへ渡り、プロジェクト自身の `ai.provider` がそれより優先されるからです。config でプロバイダを指定しているリポジトリでドロップダウンの `none` を選んでも効果はまったくなく、オフと書かれたスイッチの裏でジョブはモデルを呼び続けることになります。ここから1つの制限が生じますが、この項目は制限を解消せずに受け入れています。設定エンドポイントは Claude への到達可能性を、ターゲットの `ai` ブロックではなく組織が保存した選択から解決します。そのため `provider: none` を設定したリポジトリでも `claudeAvailable: true` を報告し、Web UI は record と crawl のタブを有効なままにします。スイッチ自体は効いています。これらのタブから始まるジョブはコマンドラインの起動です。リポジトリの config を自身で解決したうえ、モデルへ届く前に終了コード 2 で終わります。欠けているのは、タブを先にグレーアウトさせる事前の合図だけです。
- **キーは設定ファイルに置きません。** `keyEnv` は環境変数の名前を指すだけで、値は呼び出し時に環境から読みます。これにより秘密がリポジトリやアップロードされたバンドルに入りません。`baseUrl` は Anthropic SDK を自己ホストのゲートウェイやプロキシへ向けます（`Anthropic(base_url=…, api_key=os.environ[keyEnv])`）。スクリーンショットや要素ツリーは、ベンダーの既定先ではなく、設定したエンドポイントにだけ届きます。Bedrock は標準の AWS 資格情報チェーン（`AWS_REGION` と、環境変数 / 共有プロファイル / インスタンスまたはタスクロール）のままで、プロバイダ接頭辞付きの `model` を必要とします。
- **`ant` は API キー無しでサブスクリプション（SSO）のシートに課金します（BE-0163）。** `ant` プロバイダは公式の [Anthropic CLI](https://github.com/anthropics/anthropic-cli) 経由でモデルへ到達します。CLI を導入し、`ant auth login`（Claude Console に対するブラウザ経由の OAuth（SSO）サインイン）を実行してください。Bajutsu は呼び出し時に CLI からベアラートークンを読み、API キーではなく `auth_token` として SDK に渡すため、Claude の Pro / Max / Console のシートに課金されます。`ANTHROPIC_PROFILE` で名前付きの CLI プロファイルを選べます。API キーは不要で、すべての AI 経路（オーサリング、アラートガード、`triage --ai`）で画像もそのまま使えます。`ant` はユーザー自身が導入する外部バイナリで、Bajutsu が同梱・インストールすることはありません。
- **`claude-code` はローカル CLI 経由で Claude Code のサブスクリプションに課金します（BE-0176）。** `claude-code` プロバイダは Anthropic SDK ではなく [`claude` CLI](https://github.com/anthropics/claude-code)（`claude -p`、print モード）をサブプロセス起動するため、オーサリングや調査は、すでにサインイン済みの Claude Code の Pro / Max / Console のシート（`claude setup-token`、または対話ログイン）を使います。すべての AI 経路で画像もそのまま使えます。各スクリーンショットは呼び出しごとのスクラッチファイルに書き出し、そのパスをプロンプトで示したうえで、CLI にはそのディレクトリに限定した `Read` だけを許可して読ませます。画面上のテキストは信頼できない入力なので（[BE-0125](../../roadmaps/BE-0125-authoring-agent-tool-restriction/BE-0125-authoring-agent-tool-restriction-ja.md)）、それ以外のツールはすべて拒否し、権限の確認は fail closed にします。`ANTHROPIC_API_KEY` があっても CLI の呼び出しからは取り除き、API ではなくサブスクリプションに課金されるようにします。`claude` はユーザー自身が導入する外部バイナリで、Bajutsu が同梱・インストールすることはありません。CI ランナーやコンテナ、リモートの `serve` のように、`claude setup-token` の対話的なブラウザ認証を実行できない**ヘッドレスなホスト**では、それが可能な別のマシンで長寿命トークンを一度発行し、`CLAUDE_CODE_OAUTH_TOKEN` に設定します（シェル、`.env`、または `serve` の Settings パネルのいずれかで指定できます。パネルは API キーと並べてこのトークンを write-once で保持します。[BE-0215](../../roadmaps/BE-0215-claude-code-oauth-token-credential/BE-0215-claude-code-oauth-token-credential-ja.md)）。`claude` CLI はこのトークンを環境変数から読むので、ヘッドレスなホストでも対話ログインは要りません。
- **設定が先、環境変数はフォールバック。** 省略したフィールドは現状の環境変数（`BAJUTSU_AI_PROVIDER`、`ANTHROPIC_API_KEY`、`BAJUTSU_BEDROCK_MODEL`。`ant` プロバイダは `ANTHROPIC_PROFILE` を尊重しつつ CLI から資格情報を読みます）へフォールバックするので、`ai` ブロックの無い config はこれまでどおり動きます。
- **モデルとエフォートも設定が先で、環境変数がフォールバックです。** `model`（または `BAJUTSU_AI_MODEL`）はどのプロバイダでも既定モデルを上書きします。`effort`（または `BAJUTSU_AI_EFFORT`）は推論エフォートを `low`／`medium`／`high`／`xhigh`／`max` から指定します。`claude-code` プロバイダがこれを CLI の `--effort` として反映します。config や環境変数から解決した未知の値はモデルの既定へフォールバックします。`serve` の **Settings** パネルは入力を検証し、未知の値はフォールバックせず拒否します（HTTP 400）。パネルは両方を変更できます。

  **ローカル**の `serve` では、保存したプロバイダ、モデル、エフォートが serve 所有のファイルに永続化され、次回の起動時に復元されます（[BE-0184](../../roadmaps/BE-0184-persist-serve-ai-provider-settings/BE-0184-persist-serve-ai-provider-settings-ja.md)）。再起動しても起動時の環境変数へ戻ることはなくなりました。config の `ai:` ブロックは復元された値よりも優先されます。

  **ホスト型のマルチテナント**の `serve` では、この選択が**組織ごと**に解決・永続化されます（[BE-0229](../../roadmaps/BE-0229-per-org-provider-settings-resolution/BE-0229-per-org-provider-settings-resolution-ja.md)）。そのため、各組織の `record`／triage／ドラフトの各経路は、その組織自身が保存した選択を使います。選択は共有のプロセス環境ではなく、ジョブごとの環境オーバーレイとしてジョブへ渡るので、ある組織の保存が別の組織の AI 実行を変えることはありません。

  `record` は解決結果を冒頭に表示します（`🤖 AI: <プロバイダ> · model <モデル> · effort <エフォート>`）。
- **出力言語も設定が先の、もう一つの設定項目です**（[BE-0188](../../roadmaps/BE-0188-configurable-ai-output-language/BE-0188-configurable-ai-output-language-ja.md)）。`language`（または `BAJUTSU_AI_LANGUAGE`）は、AI が自分で生成する文章（散文）、すなわち `record` の `from:` 由来と `crawl` の流れる推論を、どの言語で書くかを固定します。値は `ja` / `en` / `auto` のいずれかで、`auto`（既定）は現状の挙動を保ちます。`record` はゴールの言語に追従し、`crawl` は英語のままです。実行ごとに `record` / `crawl` の `--language` で上書きでき（フラグ > config > `auto`）、`serve` の **Settings** パネルの「出力言語」プルダウンからも設定できます。未知の値は `auto` へフォールバックします（パネルは HTTP 400 で拒否します）。この設定が制御するのは記述と調査の文章だけで、決定論的な `run` の判定には触れません。下記のデバイス `locale`（アプリや UI の言語を設定するもの）とは別物です。
- **フェイルクローズ。** `record`、`crawl`、`triage --ai` は、選択したプロバイダに使える資格情報が無いとき、プロバイダ別の明確なエラーで終了します。ホストされた既定先へ黙ってフォールバックするクライアントは決して構築しません。`run` は資格情報を一切参照しません（BE-0402）。
- **テキスト系入力は秘匿化しますが、スクリーンショットは秘匿化できません。** モデルへ送る要素ツリー、失敗のテキスト、（ユーザー指定もありうる）アラート指示は、証跡の書き出しと同じ run スコープの秘匿化（対象の `redact` キーと解決済みの秘密値）で隠します。スクリーンショットは画像であり、秘匿化はテキストを隠せても画素は隠せません。そこで二つ目の保証がスクリーンショットを受け持ちます。スクリーンショットを含むすべての入力は、あなたが設定したプロバイダ／エンドポイントにのみ送られます。
  web UI のエンリッチはサーバーの中で動き、UI から保存した秘密値も含めて同じ秘匿化を適用します。
- **画面に表示された秘密は画素に残ります（BE-0151）。** 画像はマスクできないため、アプリが画面に表示する秘密（入力したパスワード、OTP、画面上の個人情報など）は、AI が見るスクリーンショットの画素にそのまま残ります。`record` は毎ターンのライブ画面を、`triage --ai` は run の `runs/` 証跡に保存された失敗時点のスクリーンショット（あれば）を送ります。この画像は設定から解決した AI プロバイダへ送られます。秘匿化が覆うのはテキスト（ネットワーク、要素ツリー、ログ）に現れる `${secrets.X}` の値であって、アプリが画面に描画した内容ではありません。これが不意打ちにならないよう、対象が `secrets:` をバインドしているとき、`record` と `triage --ai` は一度だけ警告を出します。これは緩和策ではなく告知です（視覚的な証跡こそが目的だからです）。この露出を完全に避けたいなら、秘密を含むフローで AI による作成を使わないか、テスト対象アプリで秘密を画面に出さないようにします。
- **使用量とコストは属性付きの台帳に記録します（[BE-0196](../../roadmaps/BE-0196-ai-usage-cost-ledger/BE-0196-ai-usage-cost-ledger-ja.md)）。** すべての AI 呼び出しは、そのトークンが何に使われたか（コマンド、プロバイダ、モデル、シナリオ）を付けた 1 行を JSON Lines（JSONL）台帳に追記し、プロバイダにトークン単価があればドル換算のコストも付けます。これは記録のみで、ベストエフォートで書き出し、決定的な `run` の判定には一切触れません。`ai` の下の 2 つの任意フィールドで調整します。

  ```yaml
  defaults:
    ai:
      usageLedger: runs/usage.jsonl              # 任意: 台帳のパス（既定は runs/usage.jsonl、"" で無効化）
      pricing:                                   # 任意: 同梱のトークン単価を上書き（100 万トークンあたりのドル）
        api-key/sonnet: { input: 3.0, output: 15.0, cacheWrite: 3.75, cacheRead: 0.3 }
  ```

  `usageLedger` は JSONL のパスを指定します。既定は（gitignore された `runs/` ツリー下の）`runs/usage.jsonl` で、明示的に空文字列にすると永続化を無効にします。`pricing` は同梱のデフォルト単価表を上書きするもので、`"プロバイダ/モデル"` をキーにします（モデル部分はモデル id にファミリで一致します。たとえば `api-key/sonnet` は任意の `claude-sonnet-*` に適用します）。トークン単価を持たないサブスクリプションプロバイダ（`ant`、`claude-code`）は、捏造したドルの値ではなく null のコストとともにトークン数を記録します。上のテキスト入力と同じく、台帳が保存するのは件数、単価、ラベルだけで、プロンプトや応答の内容は保存しません。

### mailbox（`email` ステップ）

`targets.<name>.services.mailbox` には、[`email`](scenarios.md#emailメールで届くコードをメールボックスから取得) ステップが読むメールサーバーを書きます。対応するのは Internet Message Access Protocol（IMAP）と Post Office Protocol version 3（POP3）です。サーバーと認証情報は config に置くので、シナリオはどちらも名指ししません。

```yaml
targets:
  myapp:
    platform: ios
    subject: { id: com.example.myapp }
    services:
      mailbox:
        kind: imap                          # 必須。imap または pop3
        host: "${secrets.MAIL_HOST}"
        port: 993                           # 任意
        security: tls                       # tls（既定）または starttls
        username: "${secrets.MAIL_USER}"
        password: "${secrets.MAIL_PASSWORD}"
        folder: INBOX                       # imap のみ。既定は INBOX
```

`host`、`username`、`password`、`folder` には `${secrets.*}` を参照できます。ポートのデフォルト値は `kind` と `security` で決まります。

| `kind` | `tls` | `starttls` |
|---|---|---|
| `imap` | 993 | 143 |
| `pop3` | 995 | 110 |

どちらの `security` でも Transport Layer Security（TLS）を使い、サーバー証明書とそのサーバー名を検証します。平文のモードはありません。

`starttls` では、アップグレードが成功するまで認証情報を送りません。サーバーが `STARTTLS`（IMAP）も `STLS`（POP3）も提供しない場合、ステップは停止します。ログインにはユーザー名とパスワードを使います。OAuth を要求するサーバーには対応していません。

POP3 の受信箱は1つなので、`kind: pop3` に `folder` を書くと config エラーになります。

`kind` はレジストリからアダプタを選びます（[BE-0186](../../roadmaps/BE-0186-mailbox-provider-registry/BE-0186-mailbox-provider-registry-ja.md)）。組み込みのアダプタは `imap` と `pop3` です（[BE-0514](../../roadmaps/BE-0514-email-imap-pop3/BE-0514-email-imap-pop3-ja.md)）。未知の `kind` は config エラーとして run を停止します。

このステップは Hypertext Transfer Protocol（`HTTP`）でのメール受信をやめました。`url`、`headers`、`messages`、`fields` のどれかが残るブロックは読み込めません。`HTTP` のメールボックスは [`http`](scenarios.md#httpテストデータ準備用のリクエスト) ステップで読んでください。`http` ステップはまだステータスを待てないので、遅れて届くメールを待つには [BE-0515](../../roadmaps/BE-0515-http-status-wait/BE-0515-http-status-wait-ja.md) が必要です。

### Webhook 通知（`notify:`、BE-0099）

`notify:` はトップレベルの Webhook エンドポイントのリストで、`bajutsu run` が判定後の副作用として POST します。LLM を一切使わず、決定的な判定に影響することもない Slack 優先の配信経路です（[BE-0099](../../roadmaps/BE-0099-webhook-run-notifications/BE-0099-webhook-run-notifications-ja.md)）。

```yaml
notify:
  - format: slack                              # レンダラ。現状出荷しているのは slack だけ
    url: "${secrets.SLACK_WEBHOOK_URL}"         # webhook URL。${secrets.*} は実行時に解決
    on: [failure]                               # failure（既定）／change／recovery／always／start
    targets: []                                 # 任意: このシナリオ名だけに絞る。空なら run 全体が対象
```

- `on` は、このエンドポイントを発火させるイベントを選びます。`failure`（いずれかのシナリオが失敗、既定）、
  `always`（すべての run）、`change` / `recovery`（run 全体の判定が、同じ config ソースの直前の run から
  反転した場合。判定は runs ディレクトリ配下のその run の `manifest.json` から読みます）、`start`（run
  開始前に、専用のメッセージで 1 回だけ発火。`on` が `[start]` だけのエンドポイントはそこでしか発火せず、
  判定後には発火しません）。
- `targets`（トップレベルの config の `targets.<name>` マップとは無関係です）は、リストにある名前の
  シナリオだけに通知を絞ります。空（既定）なら run 内のすべてのシナリオが対象です。
- ターゲットは自分の `notify` を持ちません（[BE-0473](../../roadmaps/BE-0473-config-run-group-and-interrupts/BE-0473-config-run-group-and-interrupts-ja.md)）。
  どのターゲットの run もトップレベルのリストに送ります。`targets.<name>.notify` は読み込みに
  失敗し、エラーがトップレベルのリストを示します。
- 配信はベストエフォートです。タイムアウトに上限を設け、数回リトライし、失敗しても警告をログに出す
  だけです。判定や終了コードを変えることは決してなく、`--zip` や `--evidence-store` と同じ、判定後
  専用の規律に従います。現状レンダリングされるのは `format: slack` だけです（失敗したシナリオを最大 5
  件挙げ、残りは「…and N more」でまとめる Block Kit メッセージ）。未知の `format`、または `url` に
  未解決の `${secrets.*}` トークンが残っている場合は、壊れたペイロードを送る代わりに警告をログに出して
  スキップします。

### org（`orgs:`、マルチテナントのサーバ backend）

`orgs:` は、ホスト型サーバ backend のテナントを宣言します（[BE-0015](../../roadmaps/BE-0015-web-ui-public-hosting/BE-0015-web-ui-public-hosting-ja.md)）。各 org は、所属メンバーと、書き込みを許す GitHub Team（`editorTeams`）、その org が持つ targets を列挙します。所属メンバーの指定は3通りで、明示の GitHub login（`members`）、GitHub org 全体（`githubOrgs`）、単一の GitHub Team（`githubTeams`）です。

```yaml
orgs:
  acme:
    members: [alice, bob]                   # 明示の GitHub login
    githubOrgs: [acme-gh]                    # この GitHub org の全員（read:org の OAuth scope が必要）
    githubTeams: [acme-gh/qa]                # この Team の直接メンバー（GitHub org 全体は含めない）
    editorTeams: [acme-gh/scenario-maintainers] # これらの Team の直接メンバーは editor になり、サインインもできる
    allowedRepositories: [acme/app]          # これらのリポジトリの CI ジョブがこの org として振る舞える
    targets: [demo, checkout]
```

`allowedRepositories` は、人間の名簿の隣に並ぶ org の**機械**の名簿です（[BE-0414](../../roadmaps/BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity-ja.md)）。継続的インテグレーション（CI）のジョブが OpenID Connect（OIDC）トークンを交換して、この org として振る舞う短命のセッションを得られるリポジトリを挙げます。ロールは一切付きません。パイプラインを律するのは endpoint の許可リストであって、viewer／editor／admin ではありません。エントリには `"<owner>/<repo>"` という名前だけを書くか、その名前に `environment`、`ref`、`workflowRef` のいずれかの絞り込みを添えたオブジェクトを書きます。設定の手順、operator が指定しなければならない audience、交換の endpoint、名前の再利用とフォークにまつわる注意点は、[セルフホスティング](self-hosting.md#ci-ジョブを認証するbe-0414)にあります。

OAuth ログイン時にユーザは自分の org に割り当てられます。順に、明示の `members`、GitHub org メンバーシップからの `githubOrgs` 一致、直接の Team メンバーシップからの `githubTeams` または `editorTeams` 一致を見ます。Team を最後に見るのは、org に Team を足したときに既存の login の所属先を動かさないためです。以後はその org の targets だけが見え、run の artifacts／scenarios／baselines はその org 専用のオブジェクトストレージ prefix の下に置かれます。どの org にも挙げられていない target は単一の `default` org に入るので、`orgs:` ブロックの**無い** config はシングルテナントです。CLI とローカルの `serve` は `orgs:` を一切参照しません。

GitHub OAuth を構成すると、org メンバーシップがアクセスも決めます（[BE-0313](../../roadmaps/BE-0313-github-org-team-rbac/BE-0313-github-org-team-rbac-ja.md)）。サインインには構成済みの org への所属が必要です。`members`、`githubOrgs`、`githubTeams`、`editorTeams` のいずれかで所属すると、**viewer** ロールが付きます。viewer より上のロールは、Team のメンバーシップで決まります。

- org の `editorTeams` のいずれかの直接メンバーは、**editor** に昇格します。
- サーバ全体で 1 つ以上の admin Team（`BAJUTSU_OAUTH_ADMIN_TEAMS`。[セルフホスティング](self-hosting.md#2-github-oauth-を足す)を参照）のいずれかのメンバーは、**admin** になります。

`editorTeams` は昇格させるだけでなく、サインインも許します。書き込みを許した Team を `githubTeams` に重ねて書く必要はありません。`editorTeams` がリストなのは、`githubOrgs` と `githubTeams` がリストなのと同じ理由です。1つの org が複数の GitHub organization にまたがることがあり、枠が1つでは organization ごとの書き込み Team を挙げられません。旧来の単数形 `editorTeam` を書いた config もそのまま動きます。`serve` がそのキーを `editorTeams` に畳み込み、名前の変更が中途半端で単数形が複数形の隣に残っている場合は両方を畳み込みます。ただし、文書に載るのは複数形だけなので、名前は変更してください。

`githubTeams` の各エントリ、`editorTeams` の各エントリ、`BAJUTSU_OAUTH_ADMIN_TEAMS` の各エントリは、いずれも 1 つのフラットな Team で、`"<github-org>/<team-slug>"` の形で書きます。どれについても、その下にネストした Team は一致しません。比較は 3 つとも大文字小文字を区別しません。GitHub 自身が org login と Team slug をそう解決するからです。Team だけを名簿とする org は、GitHub の Teams API が答えることに依存します。`/user/teams` は fail closed で、Team を勝手に作り出しません。そのため API がエラーを返している間は、所属が Team だけの login は受け入れられるのではなく拒否されます。

OAuth を使う構成では、`orgs:` ブロックの宣言が必須です。ただし、構成済みの admin Team のメンバーだけは、構成済みの org への所属がなくてもサインインできます。GitHub の Teams API 自体がエラーを返している間を除きます。そのため、`orgs:` ブロックが壊れている、あるいは存在しない状態だけでは、admin 全員が締め出されることはありません。Team だけで許可された admin は、`orgs:` のどのエントリにも属さないため `default` org に置かれます。この復旧経路に頼るデプロイは、`default` という名前の実際の org を宣言しないでください。宣言すると、復旧した admin のユーザ行、audit の記録、オブジェクトストレージの prefix が、中立な catch-all ではなくそのテナントの中に入ってしまいます。

**データベースを繋いだデプロイでは、この6つのフィールドのうち5つを読むのは一度きりです**（[BE-0375](../../roadmaps/BE-0375-serve-org-lifecycle-management/BE-0375-serve-org-lifecycle-management-ja.md)）。`orgs` テーブルがまだ空だった1回の起動時に、`serve` は各 org のメンバーシップを、この serve を**起動したときの** config からデータベースへ写します。対象は `members`、`githubOrgs`、`githubTeams`、`editorTeams`、`allowedRepositories` です。以後のサインインはデータベースだけを見て解決します。この書き写しはデプロイの一生に一度だけです。org が1つでも入っている状態で起動すれば、廃止済みのものが1つあるだけでも何も写さないので、後から config を書き換えても、その config を積んだまま再起動しても、admin の与り知らないところでテナントが増えたり形を変えたりすることはありません。起動後に Web UI や `POST /api/config` で bind した config は、`orgs:` に何が書かれていても、そもそも一切書き写しません。

メンバーシップの編集は、以後この config ファイルではなく Orgs ページから行います。この5つのフィールドをここで書き換えても効果はありません。ただし5つのうち `allowedRepositories` だけは Orgs ページに項目がなく、`POST /api/orgs/<slug>/membership` から編集します。Orgs ページから保存しても、この値は消えずに残ります。`serve` は、まだこの5つを宣言しているエントリの org 名を挙げて警告を記録するので、operator は編集が消えたと戸惑う代わりに、ファイルが決定権を持たなくなったことに気付けます。ここで引き続き効くのは `targets` です。したがって、そうしたデプロイでは `targets:` だけに削ぎ落としたエントリが本来の姿になります。書き写しの起きる起動より前に削ぎ落としても安全なので、順序を誤る余地はありません。`targets` だけを宣言したエントリは書き写しの対象から外れるため、その org が「誰も受け入れない」状態で固定されることはありません。

同じ名前の target を2つの org がそれぞれ要求してもよく、どちらの org もその target に対して認可されます。bind している config が1つである以上、その名前が解決する `targets:` の定義は両者で共有されます。

**API 経由で bind した config――アップロードした bundle、compose した組、Git ソース――は、target の所有について `orgs:` ブロックを一切参照しません。** その config はある org **として** bind されたので、宣言されている target はすべてその org のものであり、ほかのどの org のものでもありません。ブロックに何が書かれていても変わりません。デプロイが管理していないファイルから所有を読むことは、そのファイルにメンバーシップを書かせないのと同じ信頼の問題であり、しかも黙って失敗していました。bundle の `orgs:` が唯一の target を自分の所属しない org のものだと主張していると、target の一覧が空になり、理由は何も示されませんでした。アップロードする bundle からは `orgs:` を外してください。そこでは何も決めません。データベースを繋いでいないデプロイは、以上のいずれとも無関係で、引き続きすべてのフィールドをこのファイルから読みます。

<a id="render-settle"></a>

## 描画画面の静止判定（`renderSettle`、BE-0547）

`targets.<name>.renderSettle` には、[`wait until: renderSettled`](scenarios.md#rendersettled) と、描画された画面で判定する `scroll` の閾値を置きます。キーはすべて省略できます。デフォルト値は [showcase アプリの計測結果](../../roadmaps/BE-0547-rendered-screen-settle-signal/misc/render-settle/README.md)に基づきます。

```yaml
targets:
  showcase-swiftui:
    renderSettle:
      quietArea: 0.02        # raise it for a screen with a large spinner
      onsetTimeout: 2
```

| キー | デフォルト値 | 意味 |
|---|---|---|
| `cellSize` | 4 | グリッドの 1 セルの辺。iOS は pt、Android は dp |
| `tolerance` | 4 | この輝度差を超えたセルを変化とみなす |
| `onsetArea` | 0.0025 | onset の段階を終える、画面の変化割合 |
| `quietArea` | 0.01 | quiet の段階で下回る必要がある変化割合 |
| `quietWindow` | 0.5 | その変化がない状態を保つ秒数 |
| `minSamples` | 3 | 直前の変化以降に必要な比較回数 |
| `onsetTimeout` | 2 | onset の段階に使える秒数。上限は 10 |
| `regionOnsetArea` | 0.01 | `scroll`：移動とみなす、スクロール領域の変化割合 |
| `regionQuietArea` | 0.01 | `scroll`：静止とみなす、スクロール領域の変化割合の上限 |

<a id="cycle-settle"></a>

## 繰り返し画面の静止判定（`cycleSettle`、BE-0562）

`targets.<name>.cycleSettle` は、同じ状態を繰り返す画面を settled とみなす条件を決めます。対象は `wait until: settled` と `wait until: renderSettled` です（[scenarios](scenarios.md#繰り返す画面)）。キーはすべて省略できます。デフォルト値は [showcase アプリの計測結果](../../roadmaps/BE-0562-cycle-aware-settle/misc/cycle-settle/README.md)に基づきます。

```yaml
targets:
  showcase-swiftui:
    cycleSettle:
      enabled: false         # a blink counts as unsettled for this app
```

| キー | デフォルト値 | 意味 |
|---|---|---|
| `enabled` | `true` | 繰り返す画面で `settled` と `renderSettled` が成立するか |
| `window` | 2 | 新しい状態が現れない秒数。上限は 10 |
| `minRecurrences` | 2 | 最後の新しい状態のあとに必要な、別の既出状態への移動回数 |
| `maxStates` | 16 | 保持する状態の最大数。超えると数え直す |

`renderSettled` では、判定の窓が `renderSettle.quietWindow` より短くなりません。さらに、最後の新しい状態のあとに `renderSettle.minSamples` 回の観測が必要です。2 つのグリッドの差が `renderSettle.onsetArea` 未満なら、同じ状態とみなします。

繰り返す画面の `settled` は、タイムアウトまで待たず、約 `window` 秒で戻ります。長い待ちに依存していたステップは、要素を待つ形に書き換えます。落ち着いた画面は読み込みが終わった画面ではなく、スピナーも settled になります。

## CLI からの選択

CLI（コマンドラインインターフェース）のすべてのコマンドは、`--target <name>` で 1 つのターゲットを選択し、`--config`（既定 `bajutsu.config.yaml`）で config を指定します。`--backend` はターゲットのプラットフォームを上書きせず、確認します。受け付けるのは、そのプラットフォーム、その actuator（`xcuitest` など）、`fake` のいずれかで、それ以外の値やカンマ区切りのリストは終了コード 2 で終了します（[cli](cli.md)）。ターゲットが 1 つのプラットフォームを指定するようになったので、[BE-0452](../../roadmaps/BE-0452-target-config-restructure/BE-0452-target-config-restructure-ja.md) は順序付きのフォールバックのリストを取り除きました。

### クロスブラウザマトリクス（`--browsers`、BE-0076）

`bajutsu run --browsers chromium,firefox,webkit` は、選んだシナリオをエンジンごとに 1 回ずつ実行し、**エンジン × シナリオの合否マトリクス**を 1 つ出力します。これは `--browser` と同じエンジン軸を複数指定する書き方で（web backend のみ。`--browsers chromium` は `--browser chromium` と同じであり、エンジンが 1 つなら通常の単一エンジン経路を通ります）、**指定したすべてのエンジンがすべてのシナリオに合格したときだけ**緑になります（all-must-pass）。Chromium と Firefox では緑なのに WebKit では赤になるシナリオは、描画エンジンの非互換が機械的に検出された箇所です。「Chrome では動くが Safari では壊れる」という、単一エンジンのテストでは決して見えない不具合がこれにあたります。判定はエンジンごとの既存の決定的な `run` の結果を集約したものに過ぎず、AI は判定に入りません。

各エンジンは専用のブラウザプールに対する独立した 1 パスなので、その証跡は `runs/<id>/<engine>/<NN-scenario>/` の下に置かれ、エンジン間で衝突しません。実行後は run のルートに `manifest.json`、`junit.xml`、`report.html` を **1 組だけ**まとめます。manifest はエンジンごとの判定を集約した `matrix` ブロックを持ち、report はエンジン × シナリオのグリッドを描画し、JUnit は各ケースにエンジンを織り込むので（`classname="bajutsu.<engine>"`）、CI からは `chromium.login` と `webkit.login` が別々のケースに見えます（[reporting](reporting.md#manifestjson)）。リストに未知のエンジンがあれば、`--browser` と同じく、どのブラウザも起動する前に終了コード 2 で終わります。3 つのエンジンはいずれも Linux 上でヘッドレス実行できるため、マトリクスは Mac もデバイスファームも要らず通常のゲート内で走ります。firefox／webkit のバイナリは実行時に取得します。

### Git リポジトリからの config（BE-0063）

`--config` は **Git ソース**も受け付けます。ローカルにチェックアウトせずに、テストリポジトリのスイートを実行できます（例：`bajutsu run --config github:acme/mobile-tests@v1.4.0:e2e/bajutsu.config.yaml --target checkout`）。

```
github:<owner>/<repo>[@<ref>][:<path>]                          # GitHub ショートハンド
git+https://<host>/<owner>/<repo>.git[@<ref>][#<path>]          # 一般形（ホストは将来用に予約）
```

- **現状で実装済みのホストは GitHub だけです。** 一般形 `git+https://<host>/…` は解析します（GitHub Enterprise / GitLab などへの拡張の余地を残すため）が、`github.com` 以外のホストは今のところ、黙って github.com を叩くのではなく明確なエラーで失敗します。
- Git ソースから実行した run は、解決したコミットを `manifest.json` の provenance（`configSource: { host, owner, repo, ref, sha }`）に**記録**します。ブランチ指定の run でも、実際に実行した正確なコミットが分かり、後から再現できます（[reporting](reporting.md#manifestjson)）。
- `<ref>` はブランチ、タグ、コミット SHA（既定はリポジトリのデフォルトブランチ）、`<path>` はリポジトリ内の config パス（既定はルートの `bajutsu.config.yaml`）です。スキームを認識できない値は、従来どおり**ローカルパス**として扱います。
- ref を不変のコミット SHA に解決し、その部分木を content-addressed なキャッシュ（`~/.cache/bajutsu/gitsrc/<host>/<owner>/<repo>/<sha>/`）に展開して、そこから config を読みます。config の `paths.scenarios` / `paths.baselines` / `paths.schemas` / `subject.path` は相対パスで、**チェックアウトのルート**を基準に解決します。これはローカル config が自身のディレクトリを基準にするのと同じ「config の置き場所を基準にする」ルールで、基準点が取得したツリーのルートになるだけです。YAML だけでなくツリー全体が付いてきます。取得してきた config は信頼できないので、パスはチェックアウト配下に**閉じ込め**ます。絶対パスや `../` による逸脱は拒否します。一方、operator が信頼できるローカルファイルは config ファイル自身のディレクトリを基準に解決し、閉じ込めません（兄弟ディレクトリを指してよい）。
- 取得したばかりのチェックアウトにはビルド済みバイナリが無く、手元で先にビルドする「最初の一回」もありません。そこで Git ソースの `run` は**アプリをオンデマンドでビルド**します。`subject.path` が設定されていてバイナリが無いとき、config の `subject.build` コマンドを**チェックアウトのルート**から実行し（`make -C demos/showcase swiftui-build` のようなコマンドの相対パスはそこを基準にします）、その後に実行を続けます。ビルドが失敗すれば明快に終了します。ローカルパスの `run` も、存在しないアプリを同じようにビルドします。作業ディレクトリは config ファイル自身のディレクトリで、iOS と Android のどちらのターゲットでも同じです。`run --rebuild` は、アプリがすでにあってもビルドを実行します（[CLI](cli.md#run)）。
- **固定コミット SHA**（`@<sha>`）は再現可能で、初回取得後はオフラインで動きます。ブランチ（やタグ）は毎回解決し直します。
- **非公開リポジトリには資格情報が要ります**（[BE-0224](../../roadmaps/BE-0224-github-private-repo-config-auth/BE-0224-github-private-repo-config-auth-ja.md)）。トークンは**取得のたびに**解決するので、ローテーションした秘密も再起動なしで反映されます。解決の順序は、設定済みの **GitHub App installation**（`BAJUTSU_GITHUB_APP_ID` と秘密鍵）、次に serve で入力した資格情報（`BAJUTSU_GIT_CONFIG_TOKEN`）、次に `GITHUB_TOKEN` / `GH_TOKEN`、次に `gh auth token`、それも無ければ匿名です。トークンはログに出しません。付与は**最小権限**にしてください。すべての非公開リポジトリに読み書きを与えてしまう classic の広い `repo` スコープの個人アクセストークン（PAT）ではなく、対象のリポジトリだけに **Contents: read** 権限で絞った**細粒度（fine-grained）**の PAT、または App installation を選びます。無人で動く self-hosted の `serve` は、人ではなくサービスに紐づく短命な installation トークンである **GitHub App** で認証してください（[self-hosting の非公開リポジトリへのアクセス](self-hosting.md#git-config-source-の非公開リポジトリへのアクセスbe-0224)を参照）。アクセスが無いときの取得失敗は、素の 404 ではなく、レート制限、組織のシングルサインオン（SSO）の認可不足、トークンの拒否、あるいは「`<owner>/<repo>` に Contents: read を持つ資格情報を用意してください」といった、**本当の原因**を名指すメッセージで報告します。
- `bajutsu run` にはゲート向けスイッチが 2 つあります。**`--config-offline`** はキャッシュを使いネットワークに触れません（オフラインでは解決できないので固定 `@<sha>` が必要）。**`--require-pinned-config`** は Git config がコミット SHA を固定していなければ失敗します。ゲートではブランチもタグも動きうるので、SHA だけを認めます。
- serve の UI も Git ソースを bind します。起動時の `serve --config github:…`、または「Open config」ダイアログの
  「From a Git repository」欄でチェックアウトを実体化し、そのルートから serve します（[cli → serve](cli.md#serve)）。**非公開**リポジトリ向けには、このダイアログに資格情報の入力欄があります（BE-0224）。細粒度の PAT や App トークンを入力すると、serve の秘密ストアを通じて **write-once** で保存します。値はマスクして表示し、二度と読み出しません（ローカルの serve ではプロセスの環境変数に保持し、ホスト型バックエンドでは組織ごとに暗号化して保存します）。アクセス不足の診断はダイアログ内にその場で表示します。
- 残りの後続: `record` / `crawl` の読み取り専用入力（生成物は SHA キーのキャッシュではなくローカルの `--out` に書く）です。

## 新しいターゲットのオンボーディング

新しいターゲットを追加するには、**アプリ側の準備と config への 1 エントリ追加**を行います。ツール本体への変更は不要です。

1. **実装規約を適用する**。主要要素に `accessibilityIdentifier` を（アプリの名前空間で）付け、状態を
   label / traits / value に露出させ、launch hook を用意し、アニメーションを無効化します。
2. **`targets.<name>` を追加する**。`platform` と `subject.id`（どちらも必須で、web のターゲットでは `subject.url`）に加え、必要に応じて `subject.launch.env` や `subject.idNamespaces` などを書きます。
3. **（任意）共通のセットアップを用意する**。ログインなどをコンポーネントのファイルに切り出し、ターゲットの `hooks.setup` から `use: { component: <file> }` で呼びます。すると、各シナリオ自身のステップより前に実行されます。シナリオは `preconditions.inheritSetup: false` でこれを外せます。
4. **`bajutsu doctor --target <name>` で検証する**。規約充足度スコアを見ます（下記）。
5. **シナリオを配置する**。識別子はそのアプリの名前空間で書きます。

どのバックエンドでも、コーディングエージェントがアプリのソースから手順 2 と手順 5 を下書きできます。
`bajutsu skill install` は、そのための Claude Code スキルをアプリのリポジトリにコピーします。Android では、
スキルは `android:id` の値を読みます。Compose の `testTag` を読むのは、アプリが testTag を resource id として
公開している場合です。スキルは下書きを端末なしで検査し、足りない識別子はセレクタを推測せずに報告します。
ターゲットが動くかどうかは、引き続き手順 4 で決まります。詳しくは [`skill install`](cli.md#skill-install) を参照してください。

## 識別子の命名規約

`accessibilityIdentifier` は **`<namespace>.<element>` のドット区切り**です。すべて小文字で、各セグメントは `[a-z0-9-]` です。先頭セグメントが名前空間で、`idNamespaces` に宣言した集合のいずれかである必要があります。

```
settings.reindex            # <namespace=settings>.<element=reindex>
home.search
list.row.<id>               # 動的行: 末尾は「データ由来の安定キー」（index 由来は禁止）
```

3 つの不変条件:

1. **画面内で一意**。同一画面に同じ id を 2 つ置きません（[selectors の曖昧検出](selectors.md#解決セマンティクス)）。
   繰り返し要素はデータ由来キーで一意化し（`list.row.3`）、集合操作には `idMatches` + `count` を使います。
2. **非ローカライズかつデータ由来**。id に表示文言を使いません（翻訳で壊れるため）。
3. **名前空間で前置**。すべての id を宣言済みの名前空間で始めます。

showcase の id カタログは [showcase](showcase.md)（全体は `demos/showcase/SPEC.md`）にあります。

## doctor（規約充足度スコア）

実装: `bajutsu/common/doctor.py`。**AI 非依存で決定的**です。1 画面の `query()`（CLI は actuator で取得した現在画面）を解析してスコアを出します。

> `doctor` はまず**実行可能ゲート**（`preflight.py`）を確認し、その後でスコアを出します。ゲートが確認する内容は、選んだバックエンドが必要とするものです。iOS（XCUITest）バックエンドなら `xcodebuild` / `xcrun`、および起動済みシミュレータ。web（Playwright）バックエンドなら Playwright パッケージとその Chromium ブラウザ（`uv sync --extra web` と `playwright install chromium`）です。続いて現在画面を採点します。web ターゲットでは新しいブラウザをターゲットの `subject.url` に遷移させてそのページを採点し、iOS では起動済みシミュレータの画面を採点します。スコアの対象は、依然として現在表示されている画面だけです（入口や現在画面のみで、全画面は網羅しません）。

### 指標（`Score`）

操作可能要素（trait ∈ `ACTIONABLE_TRAITS` = button / link / textField / searchField / textView / switch / slider / tab / cell）を母数として測定します。

web バックエンドでは、クロスオリジンの iframe から読んだ要素を除きます。埋め込んだ動画プレイヤーやチャットのコントロールには、アプリの開発者が id を付けられないからです。そのため、それらが `idCoverage` を下げることも、id の重複として数えられることもありません。同一オリジンの iframe はアプリ自身の画面なので、採点に含めます。

| 指標 | 定義 | しきい値（既定） |
|---|---|---|
| `idCoverage` | id を持つ操作可能要素の割合 | ✓ ≥ 0.9 / warn 0.7–0.9 / fail < 0.7 |
| `namespaceConformance` | id の先頭が `idNamespaces` に一致する割合 | 規約外を `off_namespace` に列挙 |
| `duplicateIds` | 1 画面内の id 重複数 | 1 件でも Blocked |

### グレード判定

- **Blocked**: 画面に actionable な要素が 1 つも無い（多くは空画面、まだ読み込まれていない、または想定外の画面で、`render` がその旨を示します）、id 重複あり、**または** `idCoverage` < `idCoverageFail`（既定 0.7）。
- **Ready**: `idCoverage` ≥ `idCoverageOk`（既定 0.9）**かつ** `namespaceConformance` == 1.0。
- **Partial**: それ以外（実行はできるが、座標フォールバックやフレーキーの予告）。

### しきい値の設定（`doctor`、BE-0024）

グレード判定に使う id カバレッジのしきい値は、トップレベルの `doctor` ブロックで変更できます。テスト用 id を付ける必要のない装飾的要素が多いアプリでは、しきい値を下げる（`idCoverageOk` や `idCoverageFail` を低めに設定する）ことで、ツール本体を変更せずに判定を緩められます。

```yaml
doctor:
  idCoverageOk:   0.85   # 既定 0.9。カバレッジがこの値以上で "Ready" の候補になります
  idCoverageFail: 0.6    # 既定 0.7。カバレッジがこの値未満で "Blocked" になります
```

両方とも [0, 1] の範囲で指定し、`idCoverageOk` は `idCoverageFail` 以上でなければなりません。範囲外の値は config 読み込み時に拒否されます。省略すると既定値（0.9 / 0.7）が適用されるため、既存の config はそのまま動きます。

### 出力

`render(score)` が人間向けのサマリを返します。不足している要素は **具体的に列挙**するので、id をどこに追加すればよいかがそのまま分かります。

```
grade: Partial
idCoverage: 0.83 (5/6)
namespaceConformance: 1.00
duplicateIds: 0
  missing id: label='Close' traits=['button'] frame=(...)
```

CLI の `doctor` は Blocked のとき終了コード 1 で終了します（[cli](cli.md#doctor)）。

[デバイスの条件](#デバイスの条件runson)があるときは、CLI が `runs:` セクションを加えます。`run` と同じように `--udid` のプールを読んで同じ run を作り、各 run に合うデバイスを並べます。`--scenario` がなければターゲット自身の run を、シナリオのファイルを指定すれば各シナリオの run を並べます。読み取るプールがないターゲットは、宣言した run だけを並べます。物理デバイスとグリッドのターゲットには、どちらもプールがありません。このセクションは情報の表示だけで、終了コードを変えません。スコア自体は、ターゲットの最初の run のデバイス（`record` が使うデバイス）を対象にします。
