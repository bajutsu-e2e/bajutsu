[English](BE-XXXX-maestro-actuator-spike.md) · **日本語**

# BE-XXXX — 取り外せるトランスポート境界の背後に Maestro の actuator を置く

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-XXXX](BE-XXXX-maestro-actuator-spike-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| 実装 PR | [#2902](https://github.com/bajutsu-e2e/bajutsu/pull/2902) |
| トピック | ドライバとバックエンドのアーキテクチャ |
<!-- /BE-METADATA -->

## はじめに

本項目は、Android 向けの actuator として `maestro` を追加します。利用は任意です。この actuator は、Bajutsu 独自の常駐サーバーの代わりに、Maestro を通して画面を読み取り、操作します。Maestro はオープンソースのモバイル UI 自動化ツールです。

本項目は、Bajutsu 自身の runner を Maestro に置き換えることを提案しません。依存のリスクを検討した結果、現時点では置き換えの費用が得られる効果を上回ると判断しました。代わりに、引き返せる実験を作ります。実験では、Bajutsu が Maestro の上に乗れるかを測ります。Maestro 固有のコードは、`make check` で確かめられる削除作業によって、いつでも取り除けます。

actuator の下には、小さなトランスポートのインタフェースを 1 つ置き、実装を 2 つ用意します。1 つ目は、呼び出しのたびに Maestro の Command Line Interface（CLI）を起動します。2 つ目は、Model Context Protocol（MCP）のサーバーを常駐させ、標準入出力で話しかけます。第 1 段階では、速さとべき等性を測り、既存のシナリオのうち Maestro の範囲に収まるものを数えます。

## 動機

Bajutsu は Android を、端末上の常駐サーバーと、それに話しかける Python の driver で操作しています。driver だけで 19 ファイル、約 4,100 行あります（`bajutsu/common/drivers/adb/`）。サーバーの管理コードは、さらに約 1,600 行です（`bajutsu/common/backend_cli/adb_resident/`）。iOS も、常駐の XCUITest runner で同じ負担を負っています。

Maestro も、同じ仕事のために端末上の driver を自分で保守しています。仕事の中身は、アクセシビリティツリーの読み取りと、ジェスチャの注入です。この仕事を Maestro に任せれば、保守を減らせるように見えます。以下の節では、本項目が何かを約束する前に、この考えを検討します。

### Maestro の上に乗ると何が加わるか

Maestro に乗っても、依存は減りません。Maestro は、Bajutsu の runner と同じプラットフォームのフレームワークを動かしています。Android では UI Automator、iOS では XCTest です。Maestro に乗ることは、Bajutsu とこれらのフレームワークのあいだに、第三者の層を 1 段加えることを意味します。

この層には、実際の利点があります。Maestro は、新しい Android、iOS、Xcode への追従を、広い利用者層とともに引き受けます。多くの場合、壊れた箇所は Bajutsu より先に Maestro の利用者に見つかるはずです。Maestro は Apache-2.0 のライセンスなので、今の版は将来どうなってもフォークできます。Bajutsu を上に置けば、シナリオの形式、selector の解決、合否の判定は Bajutsu のものとして残ります。

同じ層は、リスクも持ち込みます。

| リスク | 中身 |
|---|---|
| 保守が増えうる | `adb` の経路には、Maestro にない機能がある。端末側での再解決（BE-0339）、picker、root のない端末での 2 本指のジェスチャが自前の runner を残すため、2 本の経路を保守することになりうる |
| 公開されていない契約 | 階層の JSON と端末側のプロトコルは内部仕様。公開の契約は flow の YAML 構文と CLI に限られる |
| 優先度を決めるのは他者 | Maestro は 1 社が主導し、Maestro Cloud を販売している。決定論や操作の高々 1 回の保証といった Bajutsu の要求は、その計画に入らない |
| 不安定さへの立場の違い | Maestro は組み込みの待機とリトライで不安定さを吸収する。Bajutsu は即座に失敗させる立場をとる（BE-0049） |
| 供給網の拡大 | JVM と Maestro の配布物が、ツールチェインに加わる |

### Maestro のコミュニティは続くか

2026-12-03 時点で、Maestro の公開リポジトリは活発に動いていました。今年はほぼ毎月、CLI を公開しています。直近 26 週では、31 人が 238 件のコミットを行いました。同じ期間に集中も見られ、上位 2 人がコミットの約 6 割を占めます。未解決の Issue は 340 件あり、そのうち 32 件は半年以上コメントがありません。

ライセンス上、フォークはいつでもできます。ただしフォークすれば、端末側の Kotlin と Swift のコードを自分で保守することになります。その負担は、採用で減らそうとした保守を上回ります。公平のために、Bajutsu 側の数字も記します。Bajutsu のコミットも、人間の 2 人に集中しています。社内で開発すれば優先度を自分で決められますが、その利点が生きるのは、手を動かす人が足りている場合です。

このリポジトリには、すでに前例があります。BE-0290 は、第三者の actuator である idb を廃止しました。idb は 2 本目の backend として残されていましたが、その能力は XCUITest の部分集合でした。2 本の経路の保守は、正当化できなくなりました。Maestro の actuator も、同じところに行き着く可能性があります。

### ほかのツールで補えるのはどこか

こうしたリスクには、Maestro にできないことはほかのツールで補えばよい、という反論があります。2026-12-03 に両方のコードを照らし合わせたところ、この主張は大半の不足について成り立ちました。境界は、操作経路の内か外かではありません。Android の UI 自動化の接続を必要とするかどうかです。

Android では、UI 自動化のクライアントは 1 つの端末に 1 つしか接続できません。Maestro の端末側の driver は、動いている間この接続を持ち続けます。Bajutsu の常駐サーバーと `uiautomator dump` は同じ接続を使うため、Maestro と並べては動かせません。一方、シェルの命令はこの接続を使いません。`input`、`am`、`cmd` がその例で、`pm`、`screencap`、`sendevent` も同じです。これらは同じ端末で Maestro と並べて動かせます。

不足の大半は、Maestro の命令か、こうしたシェルの命令で埋まります。

| 不足 | 埋め方 | 根拠 |
|---|---|---|
| Uniform Resource Locator（URL）を開く | Maestro の `openLink`、または view の intent を付けた `am start` | `AndroidDriver.openLink` |
| 別のアプリの画面 | `am start` のあと、Maestro で画面を読む | Bajutsu の `_bring_forward` も `am start` を使う |
| 写真の選択 | Maestro の `addMedia` のあと、picker をタップする | `AndroidDriver.addMedia` |
| マルチバイト文字の入力 | Maestro 独自の入力メソッドを使う `inputText` | Maestro の PR #3211（2026-07-01 にマージ） |
| テキスト選択 | Ctrl+A、Ctrl+C、Ctrl+V を送る `input keycombination` | Bajutsu のテキスト選択もこの方式 |
| Maestro にないキー | キーコードを送る `input keyevent` | Bajutsu の `press` もこの方式 |
| 2 本指のジェスチャ | root のある端末での `sendevent` | Bajutsu の代替経路もこの方式 |

埋まらない不足は 3 つです。1 つ目は picker です。Bajutsu の常駐サーバーが要り、Maestro にも picker の命令はありません。ホイールをスワイプしては読み直す方法はありますが、遅くなります。2 つ目は、root のない端末での 2 本指のジェスチャです。Maestro の端末側のプロトコルは 1 本の指しか扱えず、経路がありません。マルチタッチを求める issue #1489 は、2023 年から開いたままです。3 つ目は、通知バナーの検知です。手順 0 で、Maestro の階層にシステムの UI が含まれるとわかりました。通知バナーもそこに現れるかは、手順 6 で確かめます。

それぞれの段階の大きさは、計測で示せます。showcase のシナリオのうち、`adb` で動く 93 本を対象に、preflight を通る本数を数えました。

| capability 集合 | 収まる本数 | 残りに欠けているもの |
|---|---|---|
| Maestro の命令だけ | 85 | テキスト選択 5、picker 2、2 本指 1 |
| シェルの命令を加える | 90 | picker 2、2 本指 1 |
| エミュレータの root を加える | 91 | picker 2 |

最後の列はシナリオの本数で、どのシナリオも欠けている capability は 1 つだけです。以前の計数の 78 本は、3 つの capability を不足として扱っていました。URL を開く操作、別のアプリの画面、写真の選択です。前の 2 つには、Maestro の命令か、同じことをするシェルの命令があります。写真の選択にはありません。ピッカーを見つけるには各ノードのパッケージが要りますが、Maestro の階層にはそれがありません。そのため後述の *Capabilities* は `SELECT_PHOTOS` を外し、出荷した範囲が受け入れるのはこの表の 90 本ではなく 88 本です。

### 実行全体を誰が調整するか

ツールをどう組み合わせても、全体を調整する役が 1 つ要ります。調整役は、実行前に capability を確かめます。操作、待機、検証の順にステップを進め、selector を解決し、条件を待ちます。ダイアログやアプリの終了に対処し、通信を、それを起こしたステップに結びつけます。規則に従って証跡を残し、すべての結果を 1 つの合否にまとめます。Bajutsu では、この仕事を `bajutsu/common/orchestrator/` が担っています。

Maestro を調整役にすると、実行は Maestro の待機とリトライの方針で決まります。ほかのツールの観測を合否に入れるには、つなぎのコードを手で書く必要があります。そのコードは、やがて社内ツールに育ちます。Bajutsu を調整役にすれば、Maestro は画面を読んで座標をタップするだけで、判定は Bajutsu の原則で下されます。本項目は、Bajutsu を調整役に保ちます。

### 本項目の成果

ここまでの検討から、置き換えを約束することは避け、計測の余地を残す判断をしました。本項目は、残る問いに答えるための最小の実験を作り、答えを生かしにくくする仕組みは足しません。成果は次の 4 つです。

- トランスポートのインタフェースの下に置く、任意利用の Android 向け actuator
- 2 つのトランスポートの速さとべき等性を測るハーネス
- actuator の capability 集合に収まるシナリオを数える preflight の計数
- 排除にかかる手間をテストで固定する仕組み

この項目を始めた時点では、未知数が 2 つありました。手順 0 でそれぞれを一度測り、手順 6 で両方を本格的に測ります。1 つ目は遅延です。Maestro のどちらの入口にも単発のタップ命令はなく、操作のたびに flow を 1 回実行します。CLI は実行ごとに Java Virtual Machine（JVM）を起動し、端末側の driver も起動し直します。デフォルトでは driver の再インストールも伴い、`--reinstall-driver=false` で止められます。MCP サーバーは、端末ごとに 1 つの driver の接続を呼び出しをまたいで保ちます。2 つ目は、べき等性です。flow の実行リクエストを送ったあとで、返信が失われたとします。このとき、ジェスチャが届いたかどうかはわかりません。どちらか判断できないトランスポートには、実行を任せられません。

成果は、短い報告として観察できます。本項目の完了後、Android エミュレーター上で 1 つのコマンドを実行すると、各トランスポートと `adb` について 3 つの結果が出ます。1 つ目は、画面の読み取りにかかる時間の中央値と 95 パーセンタイル値です。2 つ目は、タップにかかる時間の同じ 2 つの値です。3 つ目は、トランスポートに障害を注入したときに端末が受け取ったタップの回数です。この回数は 0 か 1 でなければならず、2 になってはいけません。

ユニットテストは、actuator の集合で preflight を通る showcase のシナリオの割合を出力します。メンテナーはこの数字を根拠に、トランスポートの採用、actuator を脇道として残すこと、排除のいずれかを決められます。パッケージと一覧の登録箇所を削除しても `make check` が緑のままなら、actuator が排除可能なままだったことも示せます。

## 詳細設計

### 対象範囲

第 1 段階の対象は Android だけです。`adb` actuator には、エミュレーターの lane（`android-e2e.yml`）と、比較に使える適合テストのハーネスがすでにあります。利用は任意です。`--backend android` は従来どおり `adb` に解決され、`--backend maestro` を指定した実行だけが `maestro` を使います。

iOS と web は対象外です。iOS は保守の負担がもっとも大きい一方で、Simulator の検証に時間がかかるため、Android の結果を待ちます。Maestro Cloud と、MCP サーバーの Cloud 向け tool も扱いません。

Maestro の flow ファイルを Bajutsu のシナリオとして取り込む機能も、本項目では扱いません。この案は、Maestro の公開契約のうちもっとも安定した flow の構文だけに依存します。そのため、すべての選択肢の中でロックインがもっとも小さく、独立した項目に値します。Maestro の端末側 driver を直接呼ぶ案も採りません。理由は「検討した代替案」に書きます。`adb` actuator、シナリオの文法、デフォルトの backend 解決は、変更しません。

### actuator の置き場所

`bajutsu/common/backends.py` は、platform を actuator の一覧へ、安定性の順に展開します。`maestro` はこの展開に加えず、`PLATFORMS["android"]` は `adb` だけを持ち続けます。Android の候補が 2 つになると、デフォルトが変わってしまうからです。BE-0240 のシナリオ単位の選択は、最後の候補をもっとも豊かなものとみなして昇格します。その最後の候補は、機能の少ない `maestro` になります。

代わりに、任意利用の actuator の小さな表で、`maestro` を `android` の platform に対応させます。`KNOWN_ACTUATORS`、`backend_override`、`platform_of` がこの表を読みます。この表は driver のパッケージの外、`bajutsu/common/opt_in_actuators.py` に置きます。`--backend maestro` は解決でき、`--backend android` から `maestro` は見えません。同じモジュールの `host_actuator` は、`maestro` を `adb` に対応させます。preflight、設定、pipeline、doctor の各モジュールは、これまで actuator の名前を `"adb"` と比べていました。いまは `host_actuator(name)` と比べるため、どのモジュールも `maestro` を名指ししません。サーバーが標準で起動する worker は、任意利用の actuator を公開しません。

起動、権限、デバイス制御、証跡の取得は、`Driver` のインタフェースを通りません。これらは environment（`AndroidEnvironment`）の仕事です。environment は adb ベースのまま残し、新しい actuator が再利用します。立ち上げが常駐サーバーを起動するため、手順 5 でサブクラス `MaestroEnvironment` を加えました。このサブクラスは常駐サーバーを省き、終了時に自分で作った driver を閉じます。親クラスは変えません。

設定のスキーマにはフィールドを加えません。環境変数 `BAJUTSU_MAESTRO_TRANSPORT`（`cli` または `mcp`）でトランスポートを選びます。この切り替えは実験のためのもので、アプリごとの設定ではありません。スキーマに触れなければ、排除のときに設定の移行が要りません。

Maestro のプロセスは、必ず `MAESTRO_CLI_NO_ANALYTICS` と `MAESTRO_DISABLE_UPDATE_CHECK` を設定して起動します。この 2 つで分析とアップデート確認が止まり、実行はどちらの通信にも左右されなくなります。driver は、`maestro --version` の結果を `maestro_version()` で返します。

### トランスポートの境界

Maestro へのアクセスは、すべて 1 つの `Protocol` を通します。driver は、どの入口を使っているかを知りません。`Protocol` のメソッドは 4 つです。

`hierarchy()` は、生のビュー階層のテキストを返します。CLI は `maestro hierarchy` を実行し、MCP は `inspect_screen` を呼びます。`run_flow(yaml, timeout)` は、flow を 1 つ実行して結果を報告します。CLI は `maestro --device <serial> test` を実行し、MCP は `yaml` を付けて `run` を呼びます。`describe()` は、manifest に残す Maestro のバージョンを返します。`close()` はプロセスと端末を解放します。MCP サーバーの入力を閉じて、サーバーに Maestro の端末側 driver を止めさせます。そのあと、シェルの経路で `am force-stop dev.mobile.maestro` を実行します。パッケージが残っても害はありません。Maestro は、次の起動で両方を入れ直すからです。CLI トランスポートはこのデフォルトの再インストールを保ち、`--reinstall-driver=false` を渡しません。手順 0 では、このフラグを付けると、正常に終わっても driver が残りました。

スクリーンショットは、既存の adb の証跡プロバイダーに任せます。したがって、`Protocol` にスクリーンショットのメソッドは要りません。

どちらのトランスポートも、呼び出しのたびに端末を指定します。CLI は `--device`、MCP の tool は `device_id` を受け取ります。Maestro は、serial をポート 5037 の adb サーバーだけで探し、`ANDROID_ADB_SERVER_PORT` を読みません。そこに serial がないと、エミュレータのポートを 1 つずつ試します。手順 0 では、この探索がエミュレータのコンソール用ポートで応答を待ち続け、タイムアウトしませんでした。そのため、トランスポートは Maestro を起動する前に、ポート 5037 のサーバーに serial があるかを確かめます。なければ、理由を示して起動を拒否します。

呼び出しの途中で Maestro のプロセスが終わると、端末側の driver は動いたまま残ることがあります。この driver は UI 自動化の接続を持ち続けるため、Bajutsu の `adb` の読み取りが応答しなくなります。トランスポートは、異常終了のあとにも同じ `am force-stop` を実行します。また、MCP の返信には、言語モデルに宛てた文章の部分が含まれます。MCP トランスポートは JSON の部分だけを使い、残りを捨てます。さらに、サーバーは起動のたびに、ポート 9999 で Web のビューアーを開きます。1 台のマシンで MCP サーバーを 2 つ動かすと、このポートで衝突します。この実験では、MCP トランスポートを 1 台のマシンに 1 つだけ動かし、並列の実行は対象外とします。

### 画面の読み取り

mapper が、生の階層を `Element` の値へ変換します。各値は、識別子、ラベル、traits、frame を持ちます。Maestro は、`hierarchy` と `inspect_screen` の JSON スキーマを公開していません。手順 0 で実際の出力を `tests/fixtures/maestro/` に fixture としてコミットしたので、mapper はこれに合わせて書きます。2 つの入口は、別々の形式を使います。CLI は属性名をそのまま出力します。`inspect_screen` は、`rid` や `txt` のように属性名を略し、明示したデフォルトと同じ値を省きます。mapper は、両方を 1 つの形にそろえます。

各ノードは、`resource-id`、`text`、`accessibilityText` を持ちます。`hintText`、`bounds`、`class` も持ちます。状態を表すフラグは `clickable`、`enabled`、`focused` で、ほかに `checked`、`selected`、`scrollable` があります。パッケージ名を持つノードはありません。そのため、前面のアプリの確認には、シェルの経路で `dumpsys activity activities` を読みます。階層にはシステムの UI も含まれ、手順 0 ではステータスバーと開いた通知シェードを確認しました。

selector の解決は、共通の基底層に残します。`resolve_unique` は、曖昧な一致や一致なしを、他のすべての backend と同じように失敗させます。Maestro が候補を選ぶことはありません。

### 操作の実行

この actuator は `SEMANTIC_TAP` を宣言しません。共通の基底層が selector を frame に解決し、`tap_point` を呼びます。操作は、命令を 1 つだけ持つ flow になります。YAML は、許可リストにもとづくビルダーモジュールが生成します。ユニットテストは、ビルダーの出力に `launchApp`、`clearState`、`runFlow`、`repeat` が含まれないことを検証します。これらの命令は、タップの副作用として、テスト対象のアプリを変えてしまうからです。`tapOn` には必ず `retryTapIfNoChange: false` を付け、同じテストで検証します。タップを再試行すると、1 回だけ届けるという規則を破るからです。flow の先頭の `appId` は、ビルダーが対象の設定から書き込みます。そのため、driver がアプリ名を持つことはありません。

許可リストでは、driver の各メソッドに、flow の命令を 1 つずつ対応させます。`tap_point(p)` は、`point: "x,y"` を付けた `tapOn` です。`double_tap` と `long_press` は、解決した中心に対する `doubleTapOn` と `longPressOn` です。Maestro は長押しを固定の時間だけ保つため、driver は指定された時間を記録しますが、その時間どおりには押せません。`swipe` と `scroll` は、始点と終点と長い所要時間を付けた `swipe` です。所要時間を長くして、スクロールを非慣性に保ちます（BE-0326）。`type_text` は `inputText` です。Maestro 2.7.0 以降は、独自の入力メソッドでマルチバイト文字も入力します。`delete_text` は `eraseText`、`back` は `back` に対応します。`press_key` は、どのキーもシェルの経路を通します。`input keyevent` を 1 回呼べば、ステップが求める回数だけキーを押せます。Maestro では 1 回押すごとに flow が 1 つ要ります。手順 0 では、`tapOn`、`inputText`、`scrollUntilVisible`、`extendedWaitUntil` を Maestro 2.13.0 で動かしました。許可リストのそのほかの命令は、手順 6 で、導入したバージョンに対して動かします。

Maestro の命令にない操作は、シェルの経路が受け持ちます。この経路は、UI 自動化の接続を使わない `adb shell` の命令だけを実行します。テキスト選択は `input keycombination`、そのほかのキーは `input keyevent` です。URL を開く操作とアプリの切り替えは `am start` です。前面のアプリの確認は `dumpsys activity activities`、後始末は `am force-stop dev.mobile.maestro` です。この経路は `uiautomator` を実行せず、Bajutsu の常駐サーバーも起動しません。どちらも Maestro と接続を取り合うからです。シェルの命令の許可リストは、ユニットテストで固定します。

トランスポートの呼び出しは、3 通りのどれかで終わります。driver は、それぞれを別に扱います。この規則は、BE-0339 が `adb` actuator で定めたものと同じです。

**リクエストが出る前に失敗した場合。** 起動の失敗や、書き込み前にパイプが閉じた場合は、トランスポートのエラーです。driver はトランスポートを再起動して、1 回だけ再試行します。端末には何も届いていないため、再試行は安全です。

**リクエストが出たあとで、返信が来ない場合。** タイムアウトや、返信の前にパイプが閉じた場合は、届いたタップを隠すことがあります。トランスポートは `MaestroActUncertain` を送出します。driver はこれを捕まえて警告を記録し、ジェスチャが届いたものとして処理を続けます。再送はしません。ジェスチャが届かなければ、1 つの条件待ちが失敗するだけです。ジェスチャが余分に届くと、シナリオの残りを壊すことがあります。

**Maestro がエラーを返した場合。** 命令は完了していません。ステップは、Maestro のメッセージを付けて失敗します。

### capability の宣言

この actuator は、`adb` の capability 集合から出発し、Maestro と並べて動かす経路のないトークンを除きます。除くトークンは次の 6 群です。

1 群目は、常駐サーバーのほかに経路のない `PICKER_WHEEL` と `RENDER_GRID` です。2 群目は `MULTI_TOUCH` です。Maestro と並べて動かす経路は root を要し、この実験は root を前提にしません。3 群目は `HANDLE_NOTIFICATION_BANNER` です。手順 0 で確かめられたのは通知シェードまでで、通知バナーはまだです。Maestro の階層に通知バナーが現れると確かめるまで除きます。手順 6 のエミュレーターにも、通知バナーを出すボタンのない古い showcase が入っていました。4 群目は `SELECT_PHOTOS` です。写真の picker を探すには各ノードのパッケージ名が要りますが、Maestro の階層にはパッケージ名がありません。5 群目は `DEVICE_GROUP` です。メンバーごとに MCP サーバーを起動することになり、どのサーバーも同じポートでビューアーを開きます。6 群目は `APP_TRACE` です。`adb` の actuator は、タグで絞った `logcat` として独自の区間処理で記録します。新しい driver の区間処理は、動画と端末のログだけを扱います。

`TEXT_SELECTION`、`OPEN_URL`、`APP_CONTEXT` は残します。`press` のキーのトークンもすべて残します。いずれも、Maestro の命令かシェルの経路が受け持ちます。

`adb` の集合は、もともと `SEMANTIC_TAP`、`HANDLE_SYSTEM_ALERT`、`network` を持っていません。新しい集合にも、これらはありません。`network` のトークンはネイティブな観測を意味し、どちらの actuator も提供しません。`request` のアサーションは、アプリ側のコレクターが受け持つため、引き続き動きます。

読み取り、スクリーンショット、証跡のトークンは宣言したまま残します。`QUERY`、`ELEMENTS`、`SCREENSHOT`、`VIDEO`、`DEVICE_LOG` です。デバイス制御と権限のトークンも残します。environment が driver の外で、adb を使って提供するからです。除いたトークンを必要とするステップは、他の backend と同じく、実行の開始前に preflight で失敗します。

### 比較ハーネス

`ondevice` マーカー付きのテストモジュールを 1 つ用意します。起動済みのエミュレーターで動かし、3 種類の測定を報告します。CLI のコマンドも Makefile のターゲットも追加しないため、排除のときはモジュールを削除するだけで済みます。

**遅延。** `query()` と `tap_point` を、MCP のトランスポートと `adb` で 30 回ずつ実行します。CLI のトランスポートは 1 回に数秒かかるため、5 回にとどめます。`adb` の行はダンプの経路で測ります。常駐サーバーは Maestro と接続を取り合うからです。p50 と p95 を表にして出します。合否の閾値は設けません。

**読み取りの純粋性。** 静止した画面で `query()` を 20 回続けて呼びます。20 個の要素リストは、すべて一致しなければなりません。

**操作が高々 1 回届くこと。** ボタンを押すとカウンターが増える画面を使います。ハーネスは 50 回タップして、カウントが 50 になることを確かめます。次に、リクエストが出た直後にトランスポートを終了させて、1 回タップします。このときカウントは 0 か 1 でなければなりません。トランスポートは `MaestroActUncertain` を送出し、driver は再送してはいけません。

遅延に合否の線を引かないのは、採用の判断がゲートの判定ではなく、メンテナーの仕事だからです。べき等性の 2 つの測定は、合否を判定します。書き込みの直後にトランスポートを終了させる注入は、ハーネスが自前で加えます。BE-0305 の障害注入の lane を手本にします。画面の再投入は、BE-0114 と BE-0270 の仕組みを再利用します。カウンターは、手順 0 で使った showcase の Log 画面のものを、手順 6 でも使います。

4 つ目の測定には、端末が要りません。ユニットテストが、`demos/showcase/scenarios/` に対して、actuator の capability 集合で preflight をかけます。通ったシナリオの割合と、通らなかった各シナリオに欠けている capability を出力します。割合については何も検証しないため、割合が下がってもゲートは失敗しません。

### actuator の排除

排除の手間は設計上の目標であるため、テストで固定します。結合点は 4 つあります。1 つ目は、新しいパッケージ `bajutsu/common/drivers/maestro/` です。2 つ目は、`bajutsu/common/opt_in_actuators.py` の任意利用の actuator の表と、それを読む `backends.py` の行です。3 つ目は、`factories.py` とプロビジョニングの要件に 1 つずつある分岐です。preflight、設定、pipeline、doctor の各モジュールは `host_actuator` を読むため、変更は要りません。4 つ目は、ドキュメントの節です。

手順 5 で、該当する行をすべて数え上げ、21 行を台帳としてテストの中に記録しました。このテストは、`bajutsu/` のパッケージ外で `maestro` という語を検索し、結果が台帳と食い違えば失敗します。パッケージ外に新しい参照が増えると、その結合に見合う価値があると誰かが判断するまで、ゲートが通りません。

actuator を排除するには、パッケージと台帳の行を削除します。新しいテストとドキュメントの節も削除します。最後に `make check` を実行します。BE-0290 が idb の actuator を廃止したときも、同じ経路をたどりました。

### 手順 0 でわかったこと

手順 0 では、Android 15 のエミュレータで、showcase の Compose アプリに対して Maestro 2.13.0 を動かしました。3 つの問いには、次の答えが出ました。

**命令 1 つの flow は、アプリに手を出しません。** flow の前後でアプリのプロセス ID は変わらず、画面の状態も保たれました。ただし、MCP の経路でも、flow の先頭に `appId` の設定部が必要です。

**階層にはシステムの UI も含まれます。** ステータスバーと、開いた通知シェードの文字が現れました。通知バナーは確かめていません。端末に入れた showcase のビルドが古く、バナーを出すボタンがなかったためです。

**Maestro と並べても、シェルの入力は届きます。** `input tap`、`input keycombination`、`input keyevent` で送ったタップとキーは、いずれも効きました。一方、`uiautomator dump` は応答せず、40 秒のタイムアウトで打ち切りました。

`inputText` で入力した、絵文字を含むマルチバイト文字は、そのまま入りました。入力メソッドも、元のものに戻りました。

| トランスポート | 画面の読み取り | タップ |
|---|---|---|
| CLI | 4.1〜5.9 秒 | 6.4〜8.0 秒 |
| MCP | 中央値 0.09 秒、初回 2.6 秒 | 中央値 0.89 秒、最大 1.53 秒 |

CLI は、呼び出しのたびに JVM と端末側 driver を起動します。driver の再インストールを省いても、ほとんど速くなりませんでした。MCP でカウンターを 15 回タップすると、値は 15 増えました。

タップの要求を送った直後に Maestro のプロセスを終了させる試験を、8 回行いました。内訳は MCP サーバーが 4 回、CLI が 4 回で、終了までの時間は 0.1〜7 秒です。カウンターの増分は毎回 0 か 1 で、2 になったことはありません。8 回では性質を証明できないため、手順 6 であらためて測ります。

終了させた MCP サーバーは、毎回、端末側の driver を残しました。CLI でも、driver や 2 つのパッケージの片方は残る場合がありました。`maestro hierarchy --reinstall-driver=false` は、正常に終わっても driver を残しました。トランスポートの境界に加えた後始末は、これらに対処するためのものです。

設計にかかわる観察が、ほかに 2 つあります。Homebrew 本体の `maestro` は別の製品で、Maestro のドキュメントが案内する tap は `mobile-dev-inc/tap` です。また、MCP サーバーは、ローカルのポート 9999 で Web のビューアーを起動します。

### 作業の分解

各手順は独立した単位です。レビュアーは 1 つの手順だけを読めますし、各手順で 1 つのコミットを作ります。

**手順 0、Maestro の調査。** 製品コードは触りません。ファイルは `tests/fixtures/maestro/` と本項目です。`hierarchy` と `inspect_screen` の出力の fixture がツリーに入れば完了です。進捗ログは、次の 3 つの問いにも答えます。1 つ目は、命令 1 つの flow がアプリを再起動、または初期化するかどうかです。2 つ目は、Maestro の階層にシステムの UI が含まれるかどうかです。3 つ目は、Maestro の driver が動いている間に、シェルの `input` の命令が届くかどうかです。前提はありません。

**手順 1、トランスポートの境界。** 手順では、`Protocol` と flow のビルダーを加えます。シェルの経路とエラーも加えます。ファイルは、`bajutsu/common/drivers/maestro/` の `transport.py`、`flows.py`、`shell.py`、`errors.py` です。偽のトランスポートを使ったユニットテストが通れば完了です。このテストには、命令 1 つの許可リストのテストとシェルの許可リストのテストが含まれます。前提は手順 0 です。

**手順 2、階層の mapper。** ファイルは、同じパッケージの `hierarchy.py` です。手順 0 の 2 つの形式の fixture が、同じ要素に変換されることを、ゴールデンテストで確かめれば完了です。前提は手順 0 です。

**手順 3、CLI と MCP のトランスポート。** ファイルは `cli_transport.py` と `mcp_transport.py` です。偽の `maestro` 実行ファイルを、両方のトランスポートから動かすユニットテストが通れば完了です。1 つのケースでは、プロセスを終了させます。前提は手順 1 です。

**手順 4、`MaestroDriver` と capability 集合。** ファイルは `maestro_driver.py` です。偽のトランスポートに対するユニットテストが通り、`capabilities()` が宣言した定数と一致すれば完了です。preflight の計数テストも、割合を出力します。前提は手順 1 と手順 2 です。

**手順 5、登録とドキュメント。** actuator を登録し、environment を再利用します。台帳のテストを加え、doctor とドキュメントを更新します。ファイルは、`backends.py`、台帳に載るその他のファイル、`docs/internals/maestro-actuator.md`、`mkdocs.yml` と `docs/internals/README.md` のナビゲーション行です。`--backend maestro` が actuator に解決され、台帳のテストが通り、`make check` が緑になれば完了です。前提は手順 3 と手順 4 です。

**手順 6、端末上のハーネス。** 適合性、べき等性、遅延の検査を加えます。検査は、ほかの端末上のモジュールと並べて `tests/test_maestro_ondevice_android.py` に置きます。エミュレーターでハーネスが動き、表と結果が進捗ログに記録されれば完了です。前提は手順 3 と手順 5 です。

手順 6 のあとで、メンテナーは 3 つの判断のどれかを、本項目の進捗ログに記録します。1 つ目は、範囲内のケースでトランスポートを採用することです。2 つ目は、actuator を任意利用の脇道として残すことです。3 つ目は、上の排除の手順に従う別の変更で取り除くことです。

## 検討した代替案

| 代替案 | 概要 | 採らなかった理由 |
|---|---|---|
| Bajutsu をやめて Maestro に移る | テスト資産を Maestro の flow に書き直す | 決定論、AI に頼らない判定、深い検証という Bajutsu の存在理由が失われる |
| runner を置き換え、不足はほかのツールで補う | Maestro が操作し、残りをシェルの命令が担う | picker と root のない端末での 2 本指のジェスチャには自前の runner が要り、2 本の経路が残る |
| 端末側 driver を直接呼ぶ | iOS の HTTP サーバーと Android の gRPC サーバーを Python から呼ぶ | 内部プロトコルで文書がなく、Maestro の更新で黙って壊れうる |
| CLI トランスポートだけにする | ステップごとに CLI を呼んで終える | 常駐プロセスの問いに答えられない。CLI は 1 つのトランスポートとして残す |
| ハイブリッド | Maestro が操作し、常駐サーバーが読む | 2 つが UI 自動化の接続を取り合う |
| Maestro の JVM ライブラリを同一プロセスで使う | Java のブリッジ経由でクライアントを読み込む | ブリッジが 2 つ目のランタイムとビルド依存を持ち込む |
| Maestro の flow を取り込む | flow ファイルを Bajutsu のシナリオに変換する | 目的が異なる。実行時の依存なしに Maestro の利用者を迎える案 |

1 行目の案は、コードベースを小さくする代わりに、Bajutsu の原則を手放します。決定論や検証の深さより、広く使われている道具を重視するチームには合う選択です。Bajutsu は、その逆の優先度のために存在しています。

取り込みの案は、本項目と競合しません。Maestro の公開契約のうちもっとも安定した flow の構文だけに依存するため、表の中でロックインがもっとも小さい案です。独立した項目として扱うべきものです。

採用の遅延に固定の閾値を置く案も退けました。測定の前に決めた数字は、推測にすぎません。判断はメンテナーの仕事です。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 手順 0：Maestro を調査し、出力の fixture をコミットする
- [x] 手順 1：トランスポートの境界、flow のビルダー、エラー
- [x] 手順 2：階層の mapper
- [x] 手順 3：CLI と MCP のトランスポート
- [x] 手順 4：`MaestroDriver`、capability 集合、preflight の計数
- [x] 手順 5：登録、台帳のテスト、doctor、ドキュメント
- [x] 手順 6：端末上の適合性、べき等性、遅延のハーネス

ログは次のとおりです。

- 2026-12-03：Bajutsu の runner の置き換えではなく、引き返せる実験として提案をまとめた。preflight の計数では、showcase の 93 本のうち 78 本が宣言した capability 集合に収まった。
- 2026-12-03：cli-2.13.0 時点の Maestro のソースを確かめ、不足の一覧を正した。URL を開く操作、アプリの切り替え、写真の選択、マルチバイト文字の入力には Maestro の命令がある。テキスト選択とそのほかのキーは、シェルの命令として Maestro と並べて動く。actuator の集合をこれに合わせて広げ、93 本のうち 90 本が収まるようになった。picker と root のない端末での 2 本指のジェスチャは、引き続き扱えない。
- 2026-12-03：手順 0 をエミュレータで実施し、fixture をコミットした。MCP トランスポートは、中央値で画面の読み取りに 0.09 秒、タップに 0.89 秒かかった。CLI は 1 回あたり 5〜8 秒かかった。終了させた Maestro のプロセスは、UI 自動化の接続を持った driver を残したため、トランスポートの境界に後始末を加えた。Maestro が端末に届くのは、ポート 5037 の adb サーバー経由だけである。詳細は「手順 0 でわかったこと」にある。
- 2026-12-03：手順 1 から手順 5 を 1 つの変更にまとめた。actuator は `--backend maestro` で解決され、`--backend android` では解決されない。パッケージの外でこの actuator を名指しする 21 行は、台帳のテストで固定した。`adb` の actuator が実行できる showcase のシナリオ 93 件のうち、preflight を通るのは 88 件である。picker が 2 件、写真の選択が 2 件、2 本指のジェスチャーが 1 件で足りない。写真の選択を除いたため、90 件から減った。
- 2026-12-03：手順 6 を、Android 15 のエミュレーターと Maestro 2.13.0 で実施した。20 回続けた読み取りは、すべて同じ要素の一覧を返した。50 回のタップで、カウンターはちょうど 50 増えた。要求の送信直後に断ち切ったタップは、5 回中 5 回とも反映されなかった。どの回もトランスポートが `MaestroActUncertain` を送出し、driver は再送しなかった。許可リストの命令は、マルチバイト文字の入力を含めてすべて動いた。遅延は次の表のとおりで、単位は秒である。

  | actuator | 回数 | 読み取り p50 | 読み取り p95 | タップ p50 | タップ p95 |
  |---|---|---|---|---|---|
  | `maestro`、MCP | 30 | 0.22 | 0.42 | 1.13 | 1.48 |
  | `maestro`、CLI | 5 | 5.67 | 7.89 | 8.89 | 9.88 |
  | `adb`、ダンプの経路 | 30 | 2.13 | 2.28 | 0.05 | 0.05 |

  MCP サーバーは 2 回、30 秒のあいだ応答しなくなった。1 回目は長押しの直後である。2 回目は遅延の計測中で、全テストがマシンに負荷をかけていた。このときは起動し直したサーバーも止まり、driver は 1 回の再試行の後に読み取りを失敗させた。負荷のないマシンで再実行すると通った。3 つの結論のどれを採るかは、まだメンテナーが決めていない。

## 参考

- [Maestro MCP のドキュメント](https://docs.maestro.dev/get-started/maestro-mcp)：tool の一覧と stdio トランスポート。
- [Maestro CLI のコマンドとオプション](https://docs.maestro.dev/maestro-cli/maestro-cli-commands-and-options)：`--device`、`test`、サブコマンド。
- [Maestro CLI の環境変数](https://docs.maestro.dev/maestro-cli/environment-variables)：分析とアップデート確認を止めるスイッチ。
- [Maestro のリポジトリ](https://github.com/mobile-dev-inc/maestro)：本文で引いたライセンス、リリース履歴、コミットの活動。
- [Maestro の PR #3211](https://github.com/mobile-dev-inc/maestro/pull/3211)：Android でのマルチバイト文字の入力。
- [Maestro の issue #1489](https://github.com/mobile-dev-inc/maestro/issues/1489)：マルチタッチを求める、開いたままの要望。
- [Maestro の issue #3797](https://github.com/mobile-dev-inc/maestro/issues/3797)：2.13.0 の driver が Android 17 で失敗するという、開いたままの報告。
- [BE-0007](../BE-0007-android-backend/BE-0007-android-backend-ja.md)：この actuator が並ぶ Android backend。
- [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit-ja.md)：リトライに頼るツールと対比した、Bajutsu の不安定さへの立場。
- [BE-0114](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite-ja.md) と [BE-0270](../BE-0270-android-adb-driver-conformance/BE-0270-android-adb-driver-conformance-ja.md)：適合テストの契約と adb のハーネス。
- [BE-0240](../BE-0240-ios-capability-aware-actuator-selection/BE-0240-ios-capability-aware-actuator-selection-ja.md)：`maestro` を platform の展開から外す理由となる、シナリオ単位の選択。
- [BE-0339](../BE-0339-adb-device-side-actuation/BE-0339-adb-device-side-actuation-ja.md)：結果が不確かな操作の、高々 1 回の規則。
- [BE-0305](../BE-0305-driver-resilience-fault-injection/BE-0305-driver-resilience-fault-injection-ja.md)：障害注入の lane。
- [BE-0290](../BE-0290-xcuitest-default-ios-backend/BE-0290-xcuitest-default-ios-backend-ja.md)：第三者の actuator を廃止した前例。
