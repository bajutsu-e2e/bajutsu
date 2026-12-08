# AWS Device Farm で実行する

[AWS Device Farm](https://docs.aws.amazon.com/devicefarm/latest/developerguide/welcome.html) は、Amazon がホストする実機と仮想デバイスに対してテストを実行するデバイスクラウドです。Bajutsu は Device Farm の**カスタムテスト環境**を通じてここで動作し、予約されたデバイスに対して Android（adb）バックエンドを駆動します。決定的なコアには変更を加えません。

## バッチモデルと、ドライバーではなくサブミッターである理由

Device Farm はライブデバイスのプロバイダーではなく、**バッチ**サービスです。ネットワーク越しに操作するデバイスを貸し出すのではなく、Device Farm 側のホスト上で利用者のコマンドを実行します。そのホストには、予約されたデバイスに接続された `adb` がすでに用意されています。したがって、ここで提供するのは実行時のドライバーではなく、**CI 側のサブミッター**です。取得すべきデバイスが存在しないためです。サブミッターは、Bajutsu とシナリオをパッケージ化し、`bajutsu run --backend adb` を実行するテスト仕様とともにアップロードします。そのうえで、Device Farm にホスト上で実行させ、成果物を回収します。

サブミッターの中核は決定的なコアの外側、[`bajutsu/common/cloud/devicefarm.py`](https://github.com/bajutsu-e2e/bajutsu/blob/main/bajutsu/common/cloud/devicefarm.py)（`render_test_spec` / `build_package` / `submit_and_collect` と `DeviceFarmClient` / `Transfer` の seam、BE-0336）にすべて収まっています。他の呼び出し元からも再利用できます。[`scripts/devicefarm_submit.py`](https://github.com/bajutsu-e2e/bajutsu/blob/main/scripts/devicefarm_submit.py) は、引数解析と実際の boto3 / urllib アダプタだけを持つ薄いラッパーになりました。

アップロード、ポーリング、ダウンロードのしくみは、`run` や CI の判定経路に一切触れません。Bajutsu はローカルと同じように Device Farm の内側で動作し、同じ決定的なコアと、機械的に検査できるアサーションによる同じ合否を用います。そのため、サブミッターが報告する判定は **Bajutsu 自身の `manifest.json`** に由来し、Device Farm 独自の PASSED / FAILED 分類に依存しません。

## バッチトポロジーの注意点

以下は Device Farm 自体の性質です。将来 Device Farm 側が変わってもフローが気付かないうちに壊れないよう、サブミッターはこれらを文書化して扱います。

- **生の adb は副産物であって保証ではありません。** Device Farm がカスタム環境で第一級に扱う経路は Appium です。予約されたデバイスに対する `adb` は、ホストのツールチェーンに含まれるために利用できるのであって、Amazon が約束する契約ではありません。Bajutsu の Android バックエンドが必要とするのは「デバイスに接続された `adb` を備えたホスト」だけで、カスタム環境はそれを提供します。ただし、将来のプラットフォーム変更で失われうる副産物として扱ってください。
- **150 分のハードキャップ。** カスタム環境の 1 回の実行は 150 分が上限です。サブミッターはそれを超えてポーリングせず、CI ジョブを無限にブロックするのではなく、明示的に失敗させます。
- **APK のみ。** Device Farm の Android アプリのアップロードは `.apk` を受け付け、`.aab` は受け付けません。実行にはデバッグ APK をビルドしてください。
- **Appium コマンドごとのタイムアウト。** Device Farm の Appium コマンドごとのタイムアウトは、Bajutsu が用いる生の adb 経路には適用されません。実効的な上限は 150 分の実行キャップです。

Device Farm の iOS は実機で動作するため、下記の [iOS: 再署名と実機のケーパビリティ](#ios-再署名と実機のケーパビリティ) の 2 つの制約が加わります。

## iOS: 再署名と実機のケーパビリティ

実機で動作させることにより、Bajutsu が前もって織り込む点が 2 つあります（BE-0238）。いずれも Device Farm の分類ではなく物理デバイスそのものの性質なので、XCUITest バックエンドが駆動する実機（`runsOn.ios.kind: device`）であれば、Device Farm でもローカル接続のデバイスでも同じように当てはまります。

- **再署名でエンタイトルメントが剥がれます。** Device Farm はアップロードされた `.ipa` を自前のプロビジョニングプロファイルで再署名し、予約されたデバイスにインストールできるようにします。この再署名では、新しいプロファイルが持たないエンタイトルメント（多くは Push（`aps-environment`）と App Groups（`com.apple.security.application-groups`））が落ちます。剥がれたエンタイトルメントに依存するアプリの機能（リモートプッシュの登録、App Group の共有コンテナ）は再署名後のビルドでは動作しないため、そうした機能をアサートするシナリオは、App Store 版ではなく再署名後の挙動を前提にしてください。
- **simctl のデバイス制御と権限付与は適用されません。** Bajutsu の iOS デバイス制御（`setLocation`、クリップボード系のステップ、`push`、`clearKeychain`、`background` / `foreground`、ステータスバーの上書き）と権限付与は、いずれも `simctl` に支えられています。`simctl` が届くのはシミュレータだけで、物理デバイスには届きません。そのため実機では、XCUITest バックエンドはこれらを宣言しません。いずれかを使うシナリオは、デバイス操作を始める前に preflight で**スキップ**されます（BE-0082）。実行の途中で `simctl` エラーとして遅れて失敗する代わりに、明確な理由とともに弾かれます。XCTest ランナー自身が駆動する実機側のケーパビリティ（query、elements、スクリーンショット、タップ、2 本指ジェスチャー）は影響を受けません。
- **ホストとアプリは 2 つの経路でつながります。** 物理デバイスは自分専用のループバックを持ちます。Bajutsu は runner とアプリ内の応答器に usbmuxd で接続します。アプリは、ネットワークのやり取りをホストアドレスへ報告します。このアドレスは実行ごとに渡すか、`BAJUTSU_HOST_ADDRESS` で指定します。`bajutsu run` の前に、Device Farm のホストで doctor を実行してください。コマンドは `bajutsu doctor --udid "$DEVICEFARM_DEVICE_UDID" --environment-only` です。usbmuxd が予約した実機を列挙しない場合、doctor は失敗します。アプリが受け取るホストアドレスの一覧も示します。新しくインストールしたアプリには、2 つ目の経路が必要とする iOS のローカルネットワークの許可もありません。どちらの経路も、Device Farm ではまだ誰も検証していません（[iOS を実機とデバイスクラウドで動かす](ios-device-cloud.md)を参照してください）。

## テスト仕様

Device Farm は[カスタム環境のテスト仕様](https://docs.aws.amazon.com/devicefarm/latest/developerguide/custom-test-environment-test-spec.html)から実行を駆動します。これは `install`、`pre_test`、`test`、`post_test` の各フェーズにシェルコマンドを記した YAML ファイルです。サブミッターは、次のような仕様を生成します。

1. **install**：uv で Python 3.13 を用意し、アップロードしたテストパッケージから Bajutsu をその venv へインストールします。Device Farm のホストは Python が最大 3.12 までです（`devicefarm-cli use python` は Amazon があらかじめ用意したランタイムしか選べません）。一方、Bajutsu は 3.13 を要求します。そこで、ホストの標準 pip で uv を入れ、uv にスタンドアロンの 3.13 を取得させて、その venv へインストールします。これは暫定的な回避策で、Device Farm が 3.13 を提供したら取り除きます（サブミッターの `_python_bootstrap_commands` を参照）。adb バックエンドはサブプロセスだけで動くため、追加の extra を入れないベースのインストールで足ります。
2. **pre_test**：`adb devices` を実行し、予約されたデバイスが見えていること（シリアル解決の確認）を示します。呼び出し側は、`render_test_spec` の `pre_test_commands` パラメータを使って、独自のデバイス側セットアップをここに追加できます。渡したコマンドはプローブの後に、そのままの文字列で、指定した順序で差し込まれます。あるデプロイのバックエンドが実行前に必要とするもの（ネットワークリレーや VPN クライアントなど）を配置するための拡張点です。`build_package` の `extra_texts`（セットアップスクリプトをパッケージへ同梱するパラメータ）と組み合わせると、そのデプロイ固有のセットアップを `bajutsu/` の外に完全に置けます。このフックは Python API 専用です。`serve` エンドポイント、config フィールド、バッチリクエストのフィールドのいずれからも配線されません。そのため、クライアント由来の値が、実行時の AWS ロール認証情報を持つホスト上のシェルに到達することはありません。
3. **test**：シナリオごとに 1 回ずつ `bajutsu run --backend adb --udid booted` を実行します。あるシナリオが失敗しても、残りのシナリオの manifest は残ります。
4. **post_test**：`runs/` ツリー全体を `$DEVICEFARM_LOG_DIR` にコピーし、成果物が回収できるようにします。

showcase の 2 つのシナリオ向けにコミット済みの参照用仕様が [`demos/showcase/devicefarm/testspec.yml`](https://github.com/bajutsu-e2e/bajutsu/blob/main/demos/showcase/devicefarm/testspec.yml) にあります。

## サブミッターの使い方

オプションの extra をインストールします。

```bash
uv sync --extra aws        # boto3 を導入します
```

AWS の認証情報なしで、パッケージと仕様をローカルにビルドできます（アップロードされる内容を確認するのに便利です）。

```bash
uv run python scripts/devicefarm_submit.py \
  --scenario scenarios/firstlook.yaml --scenario scenarios/controls.yaml \
  --target showcase-compose --config showcase.devicefarm.config.yaml \
  --app-apk app-debug.apk \
  --package .=. \
  --package demos/showcase/devicefarm/showcase.devicefarm.config.yaml=showcase.devicefarm.config.yaml \
  --package demos/showcase/scenarios=scenarios \
  --package-only
```

実行には `showcase.devicefarm.config.yaml` を使います。これは `showcase-compose` ターゲットの Device Farm 版で、**`subject.path` を持ちません**。Device Farm はアップロードした APK を予約デバイスへ自分でインストールします。そのため adb バックエンドは、ローカルの APK を `adb install` せず、インストール済みのアプリを起動します（`app_path` が None のときの、既存の「インストール済みアプリに対して実行する」経路です）。これは環境ごとの違いなので、ツールではなく設定に置きます。

`--package SRC=ARCNAME` はそれぞれ、ファイルまたはディレクトリを `ARCNAME` の位置でテストパッケージに追加します（arcname に `.` を指定すると、ディレクトリをパッケージのルートに展開します）。渡すシナリオや設定のパスは、パッケージの**内側**でのパスです。`--package .=.` で Bajutsu をパッケージすると、`pyproject.toml` と `tests/` ディレクトリがルートに置かれます。サブミッターは空の `requirements.txt` をルートに合成します。これにより、実際のインストールはテスト仕様が行いつつ、アップロードは Device Farm の APPIUM_PYTHON_TEST_PACKAGE 検証を満たします。実行を投入するには、`--package-only` を外して `--project-arn` と `--device-pool-arn` を加え、環境に AWS の認証情報を設定します。サブミッターは、完了までポーリングし、成果物をダウンロードして、Bajutsu の判定を表示します。プロセスの終了コードが `0` になるのは、すべてのシナリオが合格したときだけです。

iOS ショーケースの場合は `--platform ios` を渡し、XCUITest バックエンドと iOS アプリのアップロード種別を選択します。先にデバイス署名済みの `.ipa` とランナーをビルドします（BE-0288）。ランナーのビルドは、ユーザーごとの[署名ファイル](ios-device-cloud.md#署名ファイル)を読みます（BE-0456）。

```bash
make -C demos/showcase swiftui-ipa-device    DEVELOPMENT_TEAM=<10 文字の Team ID>
make -C demos/showcase runner-build-device
```

次にサブミッターを実行します（`--package-only` でドライランになります。投入する場合は外して `--project-arn` と `--device-pool-arn` を追加してください）。

```bash
uv run python scripts/devicefarm_submit.py \
  --platform ios \
  --scenario scenarios/firstlook.yaml \
  --target showcase-swiftui \
  --config showcase.devicefarm.ios.config.yaml \
  --app demos/showcase/ios/swiftui/build/export-device/BajutsuShowcaseSwiftUI.ipa \
  --package .=. \
  --package demos/showcase/devicefarm/showcase.devicefarm.ios.config.yaml=showcase.devicefarm.ios.config.yaml \
  --package demos/showcase/scenarios=scenarios \
  --package BajutsuKit/Runner/build/dd-device/Build/Products=. \
  --package-only
```

`showcase.devicefarm.ios.config.yaml` は `runsOn.ios.kind: device`（XCUITest バックエンドがシミュレーターではなく実機を操作します）を設定し、`subject.path` を持ちません（Device Farm がアップロードした `.ipa` を予約デバイスへ自分でインストールします）。`--package BajutsuKit/Runner/build/dd-device/Build/Products=.` は、デバイス署名済みの `.xctestrun` とテストバンドルをパッケージのルートに配置します。これは設定の `driver.runner.testRunner: BajutsuRunner.xctestrun` が参照する場所です。再署名と simctl に関する注意事項は[上記](#ios-再署名と実機のケーパビリティ)をご参照ください。

Device Farm のジョブでは、`runsOn.ios.model` や `runsOn.ios.os` のようなデバイスの条件を使えません（[configuration](configuration.md#デバイスの条件runson)）。Bajutsu は run の前にデバイスを読み取り、条件を照合します。Device Farm が予約するデバイスには、事前に読み取るものがありません。そのため provider は、ターゲットが条件を宣言しているジョブを、アップロードの前に拒否します。宛先のブロックに入れずに `runsOn` のフィールドを直下に書いたままのジョブも同じです。拒否するときは、該当するフィールドを示します。`runsOn.ios.locale` と `runsOn.ios.seedPhotos` は条件ではなくデバイスの状態なので、引き続き使えます。`runsOn.ignoredSettings` も同様に使えます。これは照合する条件ではなく、この環境が適用できない設定を記録するものです。

## GitHub Actions ワークフロー

[`.github/workflows/devicefarm.yml`](https://github.com/bajutsu-e2e/bajutsu/blob/main/.github/workflows/devicefarm.yml) は、サブミッターを**手動でオプトインする**ワークフローとしてラップします。`workflow_dispatch` のみで起動し、push や pull request では動きません。したがってマージ経路には乗らず、必須チェックにもなりません。ワークフローの GitHub OpenID Connect（OIDC）トークンを `AWS_DEVICEFARM_ROLE_ARN` のロールと交換して短命の AWS 認証情報を発行し（静的なキーは使いません）、`devicefarm` という Environment にスコープします。プロジェクトとデバイスプールの Amazon リソースネーム（ARN）は、リポジトリ変数 `DEVICEFARM_PROJECT_ARN` と `DEVICEFARM_DEVICE_POOL_ARN` から読み取ります。この 3 つのいずれかが未設定のとき、ジョブは緑の no-op になります（`::notice::` を出すだけで、赤にはなりません）。運用者がアカウントを接続するまで、休止したままです。

ワークフローの入力 `route` で、投入するものを選びます。既定の `android` は、showcase の Compose の APK をビルドし、上のプールへ投入します。`ios-simulator` は macOS のランナーで動き、未署名の SwiftUI の Simulator 用 `.ipa` とランナーをビルドして、Device Farm の iOS Simulator のプールへ投入します（[iOS Simulator のターゲット](#ios-simulator-のターゲット)）。プールは 1 つの種類のデバイスしか持てないので、このプールは専用のリポジトリ変数 `DEVICEFARM_SIMULATOR_POOL_ARN` から読みます。この変数が未設定なら、`ios-simulator` も緑の no-op になります。

## serve からのディスパッチ

上記のサブミッターとワークフローはヘッドレスの経路です。1 回の実行が一式をまとめてパッケージ化し、そのシナリオを 1 台の予約デバイス上で順番に実行します。`bajutsu serve`（BE-0336）は、運用者がすでに実行のディスパッチと履歴の確認に使っている画面に、2 つ目の経路を加えます。そしてその形を変えます。1 回に直列化した実行ではなく、serve は**シナリオごとに 1 つの Device Farm 実行へと一式を展開（fan-out）**します。これによりシナリオは並列に走ります。同時に走る数の上限を決めるのは 1 台のデバイスではなく、各ワーカーのジョブ予算とサーバの同時実行の上限です。

ターゲットも fan-out のリクエストも、バッチプロバイダーを指定しません（BE-0484）。fan-out の各ジョブは、ターゲットのプラットフォームを扱えるワーカーへ振り分けられます。ローカルのワーカーと Device Farm ワーカーのどちらでもかまいません。ジョブがどこで動くかは、デプロイが動かすワーカーの顔ぶれで決まります。ターゲットに要るのは、Device Farm が予約デバイスへインストールするバイナリを指す `subject.path` だけです。

```yaml
targets:
  showcase-compose:
    platform: android
    subject:
      id: com.example.showcase
      path: app-debug.apk         # Device Farm が予約デバイスへインストールする APK
    paths:
      scenarios: demos/showcase/scenarios
```

サーバはこれらの実行を自分では投入しません（BE-0448）。fan-out の各ジョブは、キューでワーカーを待ちます。Device Farm ワーカーは、そのジョブを受け取れるワーカーの1つです。Device Farm ワーカーとは、ケーパビリティファイル `worker.yaml` に `environment: devicefarm` を設定したワーカーです。このワーカーが実行をパッケージ化して投入し、ポーリングして判定をサーバへ返します。AWS のロールはワーカーの環境変数に置かれ、サーバの環境変数には置かれません。サーバとワーカーは、1 台のマシン上の 2 つのプロセスとして同居できます。ワーカーは、このファイルを指定し、`--platform` を指定せずに起動します。

```yaml
# devicefarm.worker.yaml
version: 1
environment: devicefarm
maxJobConcurrency: 4    # Device Farm の実行を同時に最大 4 件まで持つ
drivers: [adb, xcuitest]
```

```bash
DEVICEFARM_PROJECT_ARN=arn:aws:devicefarm:us-west-2:123456789012:project:abc \
  bajutsu worker --worker-config devicefarm.worker.yaml --server-url http://localhost:8765
```

ワーカーは AWS へ、設定ファイルではなく自身の環境変数を通じて接続します。コミットされるターゲットに ARN や認証情報は残りません。**`DEVICEFARM_PROJECT_ARN`** はプロジェクトを指定します。AWS の認証情報は、boto3 が自分で探します（インスタンスロール、`AWS_*` 変数、名前付きプロファイル）。デフォルトのリージョンは `us-west-2` です。別のリージョンに固定したアカウントでは、**`DEVICEFARM_REGION`** で上書きします。ワーカーは起動時に次の 3 つの条件を確かめ、1 つでも満たさなければ理由を示して終了します。

- 環境変数 `DEVICEFARM_PROJECT_ARN` が設定されていて、プロバイダーとそのフックを読み込めます。
- ワーカーが Bajutsu のソースのチェックアウトから起動しています。各実行のパッケージはチェックアウトの `pyproject.toml`、`tests/`、`bajutsu/` を含みます。インストール済みの Bajutsu には、これらがありません。
- コマンドラインで `--platform` を指定していません。端末は Device Farm のホストに属するので、ワーカーは自分のデバイスを操作しません。

登録が済むと、ワーカーは `provider registered: devicefarm` を表示し、次のルーティング用のトークンを広告します。

- `environment:devicefarm`：通常の実行を、このワーカーから遠ざけます。
- `host:<os>`：どのワーカーも自分のマシンを表すために広告します。
- `job:run-intent`：fan-out のジョブの実行内容（run intent）を、自分の provider のバッチに変換できることを示します。
- `kind:<kind>`：`worker.yaml` の `kinds` に挙げた種類ごとに 1 つ広告します。既定は `[device]` なので、何も挙げなければ `kind:device` だけです。`kinds: [simulator]` なら `kind:simulator` だけを広告し、`kind:device` は広告しません（[iOS Simulator のターゲット](#ios-simulator-のターゲット)）。
- `platform:android` と `platform:ios`：Device Farm が扱うプラットフォームです。
- `route:android-device`：Android の実機のルートです。iOS は、worker.yaml で受け持つと宣言した種別に応じて `route:ios-device` と `route:ios-simulator` を広告します。

デバイスファミリーのトークンは広告しません。Device Farm はプラットフォームと、iOS ではデバイスの種類（Simulator か実機か）だけでデバイスを選ぶからです（[BE-0557](../../roadmaps/BE-0557-devicefarm-ios-simulator/BE-0557-devicefarm-ios-simulator-ja.md)）。そのため、`runsOn.ios.family` を指定したターゲットは、Device Farm のワーカーには振り分けられません。そのジョブは、そのファミリーの端末を持つローカルのワーカーを待ちます。そうしたワーカーが稼働するまで、ジョブは `bajutsu_unroutable_jobs` に数えられます。

fan-out のジョブは、ターゲットの `platform:<p>` トークンと `job:run-intent` を要求します。ターゲットのルートの `route:<route>` トークンも要求します。シナリオ自身の `cap:` と `setting:` のトークンも要求しますが、このワーカーはどちらも広告しないので、サーバーはこれらの要求を外して照合します。`kind: any` のターゲットは、代わりに `routeset:` トークン 1 つを持ちます（[能力に基づく振り分け](self-hosting.md#能力に基づくキューの振り分けbe-0166)）。Android の `any` のターゲットは、`route:android-device` を通じてこのワーカーに届きます。iOS の `any` のターゲットが届くのは、Simulator を受け持つと宣言したワーカーに、Simulator 側のトークンの集合を満たして届く場合だけです。実機側の集合は `runner:resolve` を必要とし、このトークンを広告するのはローカルのワーカーだけです。iOS のジョブは、さらにターゲットのデバイスファミリーのトークンと、実行が取る種別ごとの `kind:<kind>` トークンを要求します。種別は、リストで書いた `runsOn.ios.kind` か、それがなければドライバから決まる種別です。そのため、Device Farm で動かす iOS のターゲットは、スカラーの `kind: device` を宣言します。Simulator を受け持つと宣言したワーカー向けなら `kind: simulator` です。`host:` と `environment:` のトークンは要求しません。BE-0484 より前のワーカーは `job:run-intent` を持たないため、ジョブはキューに残ります。

`environment:devicefarm` を広告するワーカーは、fan-out のジョブだけをリースします。そのため、通常の実行が Device Farm ワーカーに届くことはありません。同じプラットフォームを扱うローカルのワーカーも、fan-out のジョブをリースできます。ワーカーに `environment:` という接頭辞のトークンを付けられるのは、この登録だけです。`--capabilities` と `$BAJUTSU_WORKER_CAPABILITIES` は、起動時にこの接頭辞を拒否します。`platform:`、`kind:`、`route:`、`runner:` も同じく拒否します。これらを渡されたワーカーは、接頭辞を示して起動を拒みます。

どのワーカーも扱えない fan-out のジョブは、ほかのジョブと同じくキューに残り、ルーティング不能として数えられます。キューを持たないサーバには fan-out を渡せるワーカーがないので、`POST /api/run-set` を拒否します。

fan-out のジョブがどこで動くかは、リースしたワーカーが決めます。そのため、同じシナリオが Simulator では成功し、クラウドのデバイスでは失敗することがあります。ワーカーは、自分の環境を `workerEnvironment` として実行の来歴に記録します。レポートは、その環境のワーカーで run-set のジョブが動いたことと、次の実行は別の場所に割り当てられうることを示します。

ヘッドレスのサブミッターと異なり、ワーカーはデバイス選択フィルターで実行あたり 1 台のデバイスを予約します。そのため、デバイスプールの ARN は不要です。

> **設定ファイルとシナリオの配置。** ワーカーはジョブごとに別々のパッケージを組み立てます。パッケージには、ソースのチェックアウトの上記 3 つの部分が入ります。インストールに必要なので、`pyproject.toml` が指定する readme とライセンスファイルも入ります。ジョブのバンドルディレクトリは `bundle/` の下に置きます。リクエストは、設定ファイルとシナリオをこのディレクトリからの相対パスで指定します。バンドルの中身は、設定ファイルの置き場所によって次のように決まります。
>
> - **サーバのディスク上の設定ファイル。** サーバは fan-out の時点で、設定ファイルのディレクトリ全体を zip にしてオブジェクトストアに保存します。fan-out のジョブはすべてこの 1 つのアーカイブを運び、リースはその署名付きダウンロードリンクを渡します。アーカイブからは、Device Farm のパッケージと同じく `.git`、`runs/`、`tmp/` などを除きます。そのため、シナリオが参照する fixture、コンポーネント、バイナリもそのまま届きます。設定ファイルは、ワーカーが探す名前である `bajutsu.config.yaml` として入ります。ジョブはサーバのマシン上のパスを指さないので、どのマシンのワーカーでもリースできます（BE-0465）。既定の `file://` ストアでは、リンクはサーバ自身を指します。
> - **アップロードされたバンドル。** ジョブはそのバンドルを運びます。
> - **シナリオストア。** ジョブは設定ファイルとシナリオの本文だけを運びます。
>
> 設定ファイルのディレクトリの外にあるシナリオでは、`POST /api/run-set` が 400 エラーを返します。ターゲットの `subject.path` は書かれたとおりに渡されます。相対パスであれば、ワーカーがバンドルディレクトリを基準に解決します。バイナリが見つからなければ、ワーカーは何もアップロードせずにジョブを失敗させます。
>
> **アプリケーションの配送。** サーバのディスク上の設定ファイルでは、バイナリはアーカイブの中に入っています。シナリオストアからのジョブはバイナリを運びません。このようなジョブのために、サーバは fan-out の時点で `subject.path` が指すファイルをオブジェクトストアに保存します。リースは、そのファイルの署名付きダウンロードリンクを運びます。ワーカーは、ジョブのディレクトリ内の同じ `subject.path` にバイナリをダウンロードします。そのうえで、ファイルのダイジェストがジョブの指定と一致するかを確かめます。この場合の `subject.path` は設定ファイルのディレクトリ内のファイルを指す必要があり、サーバにはオブジェクトストアが要ります。条件を満たさなければ、`POST /api/run-set` は 400 エラーを返します。

> **デバイス上の実行。** Device Farm は、テスト仕様が始まる前に、アップロードされたアプリを予約デバイスへインストールします。そのため、パッケージはバイナリを含めず、代わりに `devicefarm-host.worker.yaml` を含めます。テスト仕様の各実行は、このファイルを `--worker-config` として受け取ります。このファイルの `devicefarm-host` 環境は、デバイスが起動済みで、アプリもインストール済みであることを実行に伝えます。実行はインストール済みのビルドを起動し、`subject.path` をインストールしません。これは Android と iOS で共通です（BE-0465）。シナリオは、そこでビルドを入れ替えられません。`reinstall: clean` はインストール済みのビルドを残し、データだけを消去します。`install` ステップは、パッケージにバイナリがないため失敗します。iOS のデバイスでは、ほかの実機と同じく、`erase` と権限の付与が失敗します。

> **デバイスの種類。** Android のターゲットは `runsOn.android.kind: device` を設定します（[BE-0518](../../roadmaps/BE-0518-android-routes-and-kind-any/BE-0518-android-routes-and-kind-any-ja.md)）。Device Farm は実機の端末を予約しますが、Android のターゲットの既定値はエミュレーターです。このキーがないジョブは `route:android-emulator` を要求します。Device Farm のワーカーはこのトークンを広告しないので、ジョブはエミュレーターを持つワーカーを待ってキューに残ります。

### iOS のターゲット

iOS のターゲットも Android と同じように fan-out できます。違いは次のとおりです。

- ターゲットには `platform: ios` と `runsOn.ios.kind: device` を設定します。`subject.path` は、Device Farm のデバイス向けに署名した `.ipa` を指します（[iOS: 再署名と実機のケーパビリティ](#ios-再署名と実機のケーパビリティ)を参照してください）。
- ターゲットの `runsOn.ignoredSettings` に `install` を宣言します。iOS の実機では `subject.path` をインストールできないので、宣言がなければ実行がこの設定を拒否します。Device Farm では端末にビルドがすでに入っており、宣言はそのことを記録します。

  ```yaml
  runsOn:
    ignoredSettings:
      install: "Device Farm installs the .ipa before the test spec starts"
  ```
- `driver.runner.testRunner` は、実機向けにビルドした `.xctestrun` を指します。ランナーは `make -C demos/showcase runner-build-device` でビルドし、ビルドの `Products` ディレクトリを丸ごと設定ファイルのディレクトリへコピーします。ランナーはどの開発用証明書で署名しても構いません。プロファイルに Device Farm のデバイスが入っている必要もありません。
- 設定ファイルのディレクトリは、サイズの上限なしで丸ごと送られます。中身は、設定ファイル、シナリオ、`.ipa`、ランナーのビルド成果物だけにします。設定ファイルの隣に `DerivedData/` や `.xcarchive` などのビルド出力があると、それも送られます。
- Device Farm ワーカーの `drivers` には `xcuitest` を含めます。

ワーカーは、iOS のジョブを `XCTEST_UI` の実行として送ります。Android のジョブが使う `APPIUM_PYTHON` ではありません。iPhone がランナーをインストールするのは、その端末を含むプロファイルで署名されているときだけです。`APPIUM_PYTHON` ではランナーが自身の署名のまま届くので、プロファイルにない iPhone はインストールを拒みます（`0xe8008012`）。`XCTEST_UI` の実行では、Device Farm が予約した端末向けにテストパッケージを署名し直します。そのためパッケージは、ルートにランナーのアプリを置き、Bajutsu とジョブのバンドルを `bajutsu-package/` の下に置きます。バンドルにはランナーのビルド成果物を入れません。実行の前に、テスト spec が Device Farm の署名し直したランナーを `driver.runner.testRunner` の指す場所へコピーします。

fan-out は、Device Farm のホストへシークレットを運びません。`${secrets.*}` を読むシナリオは、そこで値を得られません。

### iOS Simulator のターゲット

Device Farm のワーカーは、iOS のターゲットを Device Farm の iOS Simulator で動かすこともできます（[BE-0557](../../roadmaps/BE-0557-devicefarm-ios-simulator/BE-0557-devicefarm-ios-simulator-ja.md)）。Simulator のターゲットは、上の実機のターゲットと次の 4 点が違います。

- ターゲットには `runsOn.ios.kind: simulator` を設定します。`subject.path` は、設定ファイルのディレクトリにある Simulator 用の `.ipa` を指します。ワーカーはこのファイルをアップロードし、Device Farm がテスト spec の開始前にインストールします。実行はそのビルドを操作します。ヘッドレスのサブミッターは `.ipa` を `--app` から受け取るので、下の showcase の設定ファイルは `subject.path` を書きません。
- アプリのアップロードは、未署名の Simulator 用ビルドです。`make -C demos/showcase swiftui-ipa-simulator` が、Simulator 用の `.app` を `.ipa` の中の `Payload/<name>.app` に収めます。Device Farm は Simulator 用のビルドを署名し直しません。
- `driver.runner.testRunner` は、`make -C demos/showcase runner-build` でビルドした未署名の Simulator 用ランナーを指します。実機のランナーと同じく、ビルドの `Products` ディレクトリを丸ごとコピーします。アプリとランナーのどちらのビルドにも arm64 が必要です。
- 生成するテスト spec は `ios_test_host: macos_tahoe` を設定します。2026-12 時点で Simulator を動かす host はこれだけです。Device Farm の [iOS の custom host のガイド](https://docs.aws.amazon.com/devicefarm/latest/developerguide/custom-test-environments-hosts-ios.html)は、Simulator の実行ではこの host を明示するよう求めています。

ワーカーは、このターゲットには種類が `VIRTUAL` のデバイスを、実機のターゲットには `PHYSICAL` のデバイスを予約します。Device Farm のデバイスプールは 1 つの種類のデバイスしか持てません。そのためヘッドレスのサブミッターは、`--device-pool-arn` のプールが別の種類のデバイスを予約するなら、何もアップロードする前に拒否します。showcase の設定ファイル [`showcase.devicefarm.ios-simulator.config.yaml`](https://github.com/bajutsu-e2e/bajutsu/blob/main/demos/showcase/devicefarm/showcase.devicefarm.ios-simulator.config.yaml) に、Simulator のターゲットの全体と投入のコマンドがあります。

Simulator での実行は、設定の route `ios-managed-simulator` を取ります（[設定](configuration.md)）。Simulator の起動とアプリのインストールは Device Farm が行うので、実行が Simulator を消去、再起動、差し替えることはありません。`erase`、`install`、`seedPhotos` を必要とするシナリオは、Device Farm のホストで、デバイスの操作の前に止まります。その時点で Device Farm は Simulator を予約しており、料金も発生しています。Device Farm のワーカーは `cap:` と `setting:` のトークンを広告しないので、serve はこうしたシナリオをこのワーカーから外しません。クリップボード、`background`、`foreground`、`clearKeychain`、デバイスグループのステップは、Device Farm のホストで動くことがまだ確かめられていないので、preflight が理由を示してスキップします。

Device Farm のワーカーは、`worker.yaml` の `kinds` で宣言するまで、Simulator のジョブをリースしません。

```yaml
version: 1
environment: devicefarm
kinds: [device, simulator]
drivers: [adb, xcuitest]
```

既定は `[device]` です。そのため既存のワーカーでは、Simulator の fan-out はこれまでどおりローカルのワーカーが受け持ちます。このリストは既定に足すのではなく置き換えます。ワーカーは挙げた種類ごとに `kind:<kind>` を広告するので、`kinds: [simulator]` なら `kind:device` を広告しなくなります。宣言したあとは、Simulator の fan-out はローカルのワーカーと Device Farm のワーカーのどちらにも届きうるので、先にリースしたワーカーが受け持ちます。どちらが動かしたかは、実行の `workerEnvironment` に記録されます。1 つのターゲットが両方のワーカーに合うことはありません。ローカルのワーカーは `.app` をインストールし、Device Farm のワーカーは `.ipa` をアップロードするからです。Simulator を受け持つと宣言した Device Farm のワーカーの隣では、iOS Simulator のローカルのワーカーを動かさないでください。

Device Farm は、iOS Simulator での実行を常にデバイス分単位の従量課金で請求します。iOS のデバイススロットは実機だけを対象とするので、定額のプランは Simulator での実行に適用されません（[デバイススロット](https://docs.aws.amazon.com/devicefarm/latest/developerguide/how-to-purchase-device-slots.html)）。下の `maxJobConcurrency` は、この請求を念頭に決めてください。

### ジョブ予算

予算を持つのはワーカーです。ワーカーの `worker.yaml` の最上位にある `maxJobConcurrency` が、同時に処理できるジョブ数の上限です。ジョブは、リースした時点からワーカーが結果を送るまで数えます。枠がすべて埋まっている間、ワーカーはリースの要求を一切送りません。その間も実行中の各ジョブのハートビートがワーカーを稼働中として登録し続けるので、待ちが溜まっても、キューの Device Farm ジョブがルーティング不能と表示されることはありません。結果を送り終え、証跡をアップロードしているだけのジョブは数えないので、ワーカーは次のジョブをリースできます。

処理中のジョブは、それぞれ Device Farm のデバイスを 1 台使います。そのため、ワーカーが 1 つなら `maxJobConcurrency` がデバイス数の正確な上限になります。ワーカーが複数あるときに使うデバイスの数は、各ワーカーの処理中のジョブ数の合計です。運用者は、各ワーカーの `maxJobConcurrency` の合計をアカウントのクォータ内に収めます。`maxJobConcurrency` を省くと、ワーカーはジョブを 1 つずつ処理します。ワーカー 1 つが使うデバイスは 1 台になり、Device Farm のクォータに対して安全なデフォルトです。`maxJobConcurrency: N` のワーカー 1 つの代わりに、ジョブを 1 つずつ処理するワーカーを `N` 個動かす構成も引き続き使えます。ただし、AWS の環境変数、ソースのチェックアウト、プロセスがそれぞれ `N` 個ずつ要ります。

`maxJobConcurrency` が 1 を超えるワーカーは、各ジョブを**スロット**で処理します。スロットとは、リースしたジョブ 1 つとそのハートビートを受け持つスレッドです。スロットは、ワーカーの作業ディレクトリ内の `.slots/<n>/` にある作業ディレクトリと、ジョブのログも受け持ちます。作業ディレクトリには、ジョブの実行結果を置きます。ジョブの `run-set` のグループがバイナリを用意しない場合は、アプリケーションのバイナリもここに置きます（後述）。スロットの作業ディレクトリは、証跡のアップロードが済んでからプールへ戻ります。そのため、前のジョブがまだアップロードしているディレクトリを、次のジョブが使うことはありません。ディスクは、スロットごとのアプリケーションのバイナリ 1 つ分、`.batch-groups/` にバイナリを用意したグループごとに 1 つ分、アップロード中のスロットの実行ツリーの分を見込んで用意します。

1つの `run-set` の fan-out に属するスロットは、アップロードを共有します（BE-0484）。

- **アプリケーションのアップロード**：バイナリを最初に必要としたスロットがアップロードし、ほかのスロットはその完了を待ちます。設定、バイナリ、プラットフォーム、ターゲットが同じジョブが 1 件でも実行中のあいだは、スロットはそのアップロードを使い回します。
- **テストパッケージ**：同じ fan-out のほかのスロットが作ったパッケージに自分のシナリオが含まれていれば、スロットはそのパッケージを使い回します。ライフサイクルフックが起動時の環境変数を設定した場合は、パッケージを使い回しません。パッケージに入る設定ファイルが、そのジョブだけのものになるからです。

アップロード済みのバンドルを持たず、シナリオをテキストで送る fan-out は、シナリオを `.batch-groups/<グループ ID>/` に集めます。パッケージはこのディレクトリから作るので、ワーカーがその fan-out のために集めたシナリオがすべて入ります。ワーカーは、そのワーカー上の fan-out の最後のジョブが終わった時点でディレクトリを削除します。共有したアップロードが失敗すると、その完了を待っていたスロットもすべて失敗します。使い回したアップロードでの実行を Device Farm が拒んだ場合、スロットは自分の分をアップロードし直して、もう一度スケジュールします。その再試行が成功した場合に限り、ワーカーは共有をやめ、再起動するまでジョブごとにアップロードします。同じエラーコードはほかの不正な引数にも返るので、拒否されただけで共有を止めることはありません。

ワーカーは、何かをアップロードする前に、リースした各シナリオを自分の `worker.yaml` と照らし合わせて検査します。この検査は、`bajutsu run --worker-config` が行う検査と同じものです（[ドライバー](drivers.md#worker-の能力検査be-0450)）。どのターゲットも、Device Farm のホストが実行するドライバーで判定します。Android のリクエストなら `adb`、iOS のリクエストなら `xcuitest` です。そのドライバーが `drivers` にないとき、またはシナリオが `maxTargetsPerJob` を超える数のターゲットを宣言しているとき、シナリオは検査に通りません。ワーカーが読めないシナリオファイルも通りません。このときジョブは `worker-capability-unsupported:` で始まる理由とともに失敗します。その結果は通常の結果の経路で送られ、Device Farm には何も届きません。保存済みの実行を再開するジョブは、以前の試行がその実行をすでに投入しているので、検査を省きます。

サーバは独自の予算を持ちません。ターゲットの `cloudBatchBudget` と `run-set` のリクエストの `deviceBudget` は、ターゲット設定の再構成（BE-0452）で取り除きました。`deviceBudget` をまだ指定するリクエストには、`maxJobConcurrency` を案内する 400 エラーを返します。

サーバの同時実行ジョブ数の上限は、fan-out のジョブにはリースの時点で適用します（BE-0484）。上限はサーバ全体、ユーザーごと、組織ごとの3種類です。キューで待っている fan-out のジョブは、上限の枠を占めません。一方、通常の実行は、キューで待つ間も枠を占めます。そのため、上限より大きな fan-out でもすべてのシナリオがキューに入り、ワーカーが順番に実行します。ワーカーは、空いているスロットをすべて1回のリースの要求で求めます。サーバは、上限に残った余裕の範囲で、1つの fan-out のジョブでスロットを埋めます。

### ターゲットの fan-out

Replay タブは、ブラウザから fan-out を投入できます（[Web UI](web-ui.md#replay-でシナリオを実行してレポートを読む)）。
**Fan out to workers** にチェックを入れ、シナリオを選んで Run を押します。このチェックボックスは、web のターゲットを含むすべてのターゲットで使えます。

`POST /api/run-set` リクエストがターゲットを fan-out します。`POST /api/run` と同じく editor 権限が必要です。ボディには `target` を指定し、任意で `scenarios` の部分集合を指定します。

```json
{ "target": "showcase-compose", "scenarios": ["firstlook.yaml", "controls.yaml"] }
```

`scenarios` を省くと、ターゲットのディレクトリにあるすべてのシナリオを実行します。要求された名前はいずれも、ディスパッチの**前**にシナリオへ解決されるため、未知の名前が 1 つあると、正しいものだけを fan-out して誤ったものでエラーにするのではなく、リクエスト全体を閉じて失敗させます。serve はシナリオごとに 1 つのジョブをキューに積みます。ターゲットのプラットフォームを扱うワーカーが、予算の許す範囲でリースします。serve は、要求をそもそも満たせないときには明示的に拒否します。

- `environment` フィールドを含むリクエスト。サーバが各ジョブをターゲットのプラットフォームで振り分けるので、リクエストは実行場所を指定しません。
- プラットフォームが `android`、`ios`、`web` のいずれでもないターゲット
- `subject.path` を持たない Android と iOS のターゲット。web のターゲットには不要で、`platform:web` を扱う Device Farm ワーカーはありません。
- 稼働中のワーカーがルートを駆動しているのに、どのワーカーも扱えないジョブ。それらのワーカーは、いずれもシナリオの `cap:` か `setting:` のトークンを1つ欠いています。レスポンスはシナリオ名を示し、欠けたトークンを `missing` に並べます。リクエスト全体が失敗し、ジョブは1つも積まれません。
- 設定ファイルのディレクトリの外にある設定やシナリオ（ワーカーがパッケージにするディレクトリの外です）
- サーバのディスク上の設定ファイルで、アーカイブを届けるオブジェクトストアをサーバが持たない場合
- サーバのディスク上の設定ファイルで、アーカイブで運べないパスを含む場合。ディレクトリの外へ出る設定のパス（絶対パスの `paths.scenarios` など）や、`tmp/` のように除外されるディレクトリの下にある `subject.path` やシナリオが該当します。拒否しなければ、ワーカーがアップロードした後に、Device Farm 上で初めて欠落に気づくことになります
- `scenarios` に同じシナリオを2回以上指定したリクエスト

継続的インテグレーション（CI）のパイプラインは、自分でアップロードしたプロジェクトもファンアウトできます（BE-0530）。
リクエストは、保存済みのプロジェクト bundle を `bundleArtifact` に sha256 で指定します。ファンアウトは、
その bundle の scenarios ディレクトリを一覧します。各ジョブは bundle を運ぶので、worker は bundle 自身の
ツリーをパッケージにします。リクエストには `binaryArtifact` も指定でき、target の `subject.path` のアプリを
置き換えます。

```json
{ "target": "demo", "bundleArtifact": "<sha256>", "binaryArtifact": "<sha256>" }
```

bundle がなければ、`serve` はファンアウトでの `binaryArtifact` と `scenariosArtifact` をどちらも拒否します。
bundle があれば、拒否するのは `scenariosArtifact` だけです。bundle の作り方とアップロードの手順は、
[セルフホストのガイド](self-hosting.md#プロジェクト-bundle-で-ci-の判定を実行するbe-0530)にあります。

1回のリクエストで積まれたジョブは、1つの**グループ**になります（BE-0484）。レスポンスは、積んだジョブの `jobIds` と並べて、グループを `groupId` で示します。

```json
{ "groupId": "5f0c…", "jobIds": ["41", "42"] }
```

`GET /api/run-set/<groupId>` でグループを読み出せます。各ジョブは、状態と、実行の `exitCode` と `runId` を持ちます。グループ全体の結果は `conclusion` フィールドに入ります。

| `conclusion` | 条件 |
|---|---|
| `pending` | キューに積まれたジョブか、リース中のジョブが残っている |
| `failure` | すべてのジョブが終わり、取り消されていないジョブのなかに、0 以外で終了したジョブか、判定を返さなかったジョブがある |
| `cancelled` | すべてのジョブが失敗なしで終わり、取り消されたジョブがある |
| `success` | すべてのジョブが終了コード 0 で終わった |

ジョブの `status` が `done` であることは、ジョブが終わったことを示すだけで、シナリオが通ったことは示しません。合否は終了コードが表します。継続的インテグレーション（CI）のパイプラインなどの呼び出し側は、`conclusion` が `pending` でなくなるまでこのルートをポーリングします。グループには、リクエストが指定したシナリオがすべて入ります。各シナリオがキューに入るか、リクエストが失敗して1つも入らないかのどちらかです。

パイプラインは、`groupKey` でグループに自分で名前を付けられます。キーに使えるのは、英字、数字、`. _ / : -` からなる128文字以内の文字列です。キーを付けると、リクエストを安全に再送できます。

- 同じキーで同じリクエストを送ると、既存のグループを返し、新しいジョブは積みません。このとき返る `jobIds` は、再送したリクエストではなく最初のリクエストの順に並びます。そのため、シナリオの並びを変えて再送したパイプラインは、`jobIds` とシナリオを位置で対応付けられません。
- 同じキーで別のリクエストを送ると、409 エラーになります。

次の項目がすべて一致する2つのリクエストを、同じリクエストとみなします。

- ターゲット
- シナリオの集合（順序は問いません）
- 設定
- アプリケーション
- 実行ラベル
- `failFast` フラグ
- リクエストが `notify` を指定したときは、その選択と公開先のリポジトリ

リクエストは実行場所を指定しないので、実行場所は比較に含めません。BE-0484 の unit 5 より前に登録したキーは環境も比較に含めていました。そのため、そのキーをアップグレード後にもう一度送ると 409 になります。BE-0499 より前に登録したキーも、同じく 409 になります。比較の対象に `failFast` フラグが加わったためです。

GitHub Actions のジョブは、次の4つの変数からキーを組み立てます。

- `GITHUB_RUN_ID`
- `GITHUB_RUN_ATTEMPT`
- `GITHUB_JOB`
- `strategy.job-index`（matrix のどの組み合わせかを示す番号）

そうすると、1回の試行のなかで再送してもグループは同じままで、意図して再実行すると新しいグループができます。

`POST /api/run-set/<groupId>/cancel` は、グループのうち終わっていないジョブをすべて取り消します。1つのジョブに対する `POST /api/jobs/<id>/cancel` と同じ処理で、グループの組織での editor 権限が必要です。レスポンスは、取り消したジョブを列挙します。キューで待っているジョブは、その場で `cancelled` へ移ります。リース中のジョブは、ワーカーが実行を止めるまで `leased` のままです。そのため、それまで `conclusion` は `pending` のままです。

リクエストに `failFast: true` を指定すると、最初の失敗でグループを止められます（BE-0499）。デフォルト値は `false` で、真偽値以外を指定すると 400 エラーになります。ジョブが失敗したとみなすのは、`failed` で終わったとき、または取り消されずに `done` で終わり、終了コードが 0 以外だったときです。終了コードをまったく返さなかったときも、この後者に含まれます。上の表で `failure` の条件にある「判定を返さなかったジョブ」が、これにあたります。`conclusion` と同じ規則です。最初に失敗したジョブは、グループの取り消しと同じく、同じグループの終わっていないジョブをすべて取り消します。キューで待っているジョブはその場で `cancelled` へ移り、リース中のジョブはワーカーの次のハートビートで止まります。

このフラグは合否を変えません。失敗したジョブを含むグループは、フラグの有無を問わず `failure` で終わります。停止までにほかのどのシナリオが動いたかは、リースの順序で決まります。そのため、同じグループを2回実行しても、動いたシナリオの集合は一致するとは限りません。

グループの読み出しでは、各ジョブが `cancelReason` を持ちます。取り消されて終わったジョブは、取り消しのルートが止めた場合に `user`、グループ自身の停止が止めた場合に `failFast` を返します。それ以外のジョブは `null` を返し、ワーカーが自ら止めたジョブも `null` になります。ジョブは最初に記録した理由を保ちます。そのため、人が取り消したジョブは、ワーカーが止まる前にほかのジョブが失敗しても `user` のままです。

リクエストには、グループを公開する sink のリスト `notify` も指定できます（BE-0500）。各 sink は、
`serve` が起動時に読むファイルでオペレータが定義します。そのため、リクエストに書くのは sink の名前で、
URL ではありません。`github-check` の sink は、グループを GitHub の check run として書き込みます。check は
`headSha` が指すコミットに付きます。

```json
{ "target": "demo", "notify": [{ "sink": "github", "headSha": "<40 桁の小文字の 16 進数>" }] }
```

次の場合、serve はリクエストを 400 エラーで拒否します。

- `notify` がオブジェクトのリストではないとき、または選択に `sink` と `headSha` 以外の欄があるとき。
- サーバーが定義していない sink を選んだとき、または同じ sink を2回選んだとき。
- `github-check` の選択に、40 桁の小文字の 16 進数からなる `headSha` がないとき。
- 呼び出し側がマシンセッションを持たないとき。check はセッションが検証したリポジトリに書き込まれます。
  ブラウザのセッションや共有トークンでは、`github-check` の sink を選べません。

sink のファイル、GitHub App、check の表示内容は、
[セルフホスティング](self-hosting.md#run-set-を-github-の-check-run-として公開する任意be-0500)で扱います。

どちらのルートも、呼び出し側が属していない組織のグループには 404 を返します。取り消しのルートは、グループの組織で編集者未満のロールしか持たないメンバーにも 404 を返します。そのグループを `GET` で読み取れる場合も同じです。パイプラインが扱えるのは自分の組織のグループだけで、読み取れますが取り消せません。マシン向けの許可リストは、グループのルートのうち `POST /api/run-set` と `GET /api/run-set/<groupId>` を開きます。グループの取り消しは開かず、人だけが行えます。

### 再起動とリースの喪失

実行は、サーバやワーカーの**再起動をまたいで永続**します。Device Farm は、スケジュールした実行ごとに Amazon リソースネーム（ARN）を付けます。ワーカーは、Device Farm が実行を受け付けるとすぐに、その ARN を HTTP でサーバへ送ります。サーバは、ジョブのリースを保持しているワーカーからの ARN だけを保存し、ほかのワーカーからの ARN は拒否します。すでに保存した ARN と同じ値の再送は、どのワーカーからでも成功します。通信の失敗や `5xx` のとき、ワーカーは最長 6 分まで送信を繰り返します。あとでジョブをリースしたワーカーは、保存された ARN をリースと一緒に受け取ります。そのワーカーは同じ実行のポーリングを再開し、再アップロードも再スケジュールもしません。そのため、150 分のポーリングの間、ジョブが使うデバイスは 1 台のままです。このためにデータベースへの接続を持つワーカーは要りません。

各実行は、Device Farm 上でジョブ ID を名前として持ちます。運用者は、ジョブ ID から実行を探せます。Device Farm が実行をスケジュールしたあと、サーバが ARN を保存する前にワーカーが止まることもあります。その実行には持ち主がいなくなります。ジョブはもう一度投入され、最初の実行は Device Farm が終わらせるまでデバイスを使い続けます。

ワーカーが実行を手放す場合は、次の 5 つです。

| 出来事 | 実行の扱い | ワーカーが送る結果 |
|---|---|---|
| サーバがジョブの取り消しをワーカーへ中継したか、`maxJobConcurrency` が 1 のワーカーに停止シグナルが届いた | ワーカーが Device Farm の `StopRun` 呼び出しで実行を止める | 取り消されたジョブ |
| `maxJobConcurrency` が 1 を超えるワーカーに停止シグナルが届いた | サーバが ARN を保存した実行は残し、次にジョブをリースしたワーカーが再開する。サーバが ARN を持たない実行は、誰も再開できないのでワーカーが止める | なし（リースは期限切れになり、次のワーカーが結果を送る） |
| サーバが ARN を保存したあとでリースを失った | 実行は続き、次にジョブをリースしたワーカーが再開する | なし（次のワーカーが結果を送る） |
| リースを失ったためにサーバが ARN に `409` を返した | 再開できるワーカーがいないため、ワーカーが実行を止める | 失敗の結果（リースが移っているので、サーバは無視する） |
| サーバがそれ以外の `4xx`（サーバか設定の誤り）で ARN を拒否したか、6 分の再送が尽きた | 再開の手がかりとなる ARN をサーバが持たないため、ワーカーが実行を止め、誤りをログに残す | その誤りを添えた、失敗したジョブ |

アップロードの途中で取り消しが届いた場合、実行はスケジュールされません。スロットを使うワーカーは、停止シグナルを取り消しではなく終了の合図として扱います。シグナルを受けるとリースの要求をやめ、処理中のリースはすべて期限切れに任せます。それらのジョブは、再起動したワーカーかほかのワーカーが引き継ぎます。ワーカーは、各スロットが実行を手放し、始まっていたアップロードが終わるのを待ってから終了します。2 回目の SIGINT を受けると、待たずに終了します。

同じ `worker.yaml` を指定した `bajutsu worker --once <spec.json>` は、サーバなしでバッチの仕様を 1 つ投入します。その `batch.app_path` はそのマシン上のパスであり、ARN は保存しません。SIGINT、SIGTERM、SIGHUP は、取り消しと同じようにスケジュール済みの実行を止めます。

これらはいずれも判定には触れません。各 Device Farm 実行は、ローカル実行とまったく同じく、Bajutsu 自身の `manifest.json` から合否を報告します。ワーカーはダウンロードした実行を収めてアップロードします。serve のレポートビューアと履歴は、その実行をほかの実行と同じように描画します。判定が出る前に投入が失敗した場合は、その理由をジョブのエラーとして送ります。投入とポーリングのしくみは `run` / CI の判定経路の外にとどまり、そこに大規模言語モデル（LLM）の呼び出しは載りません（prime directive 1）。

## バッチライフサイクルフック（BE-0435）

`render_test_spec` の `pre_test_commands` フック（BE-0432）は**デバイスホスト側のセットアップ**を担います。Device Farm ホスト上でシェルとして実行されるコマンドです。しかし、そこでは実行できないセットアップがあります。実行を投入するワーカーの中で、パッケージのビルド前に実行し、その結果をアプリの launch 環境変数として届ける必要があるものです（たとえば、短命な per-run クレデンシャルの発行）。

`BatchLifecycleHook` はそのギャップを埋めます。フックは、環境が `devicefarm` のワーカーの中で、`DeviceFarmBatchProvider.submit` の前後に実行されます。サーバはフックを実行しません。

- **`before_submit(ctx)`**：パッケージのビルド前に呼ばれます。`ctx.launch_env` にキーと値を追加すると、パッケージされる config の `targets.<target>.subject.launch.env` にマージされ、アプリが launch 環境変数として受け取ります。
- **`after_run(ctx, verdict)`**：判定収集後（または判定前に失敗した場合は `verdict=None`）に `finally` の中で逆順に呼ばれます。あるフックの `after_run` が例外を送出しても、残りのフックは実行されます。判定を収集できた場合、`submit` はティアダウンの失敗をすべてログに出力し、1 つも送出しません。クレデンシャルの解放に失敗しても、完了した実行が破棄されることはありません。判定が得られる前に失敗した場合は、失敗したフックのうち最後に登録されたものの例外が伝播します。残りは `submit` がログに出力します。

`BatchContext` には実行の `request`、`work_dir`、`job_id`（再起動をまたいで安定した per-job 識別子）、および変更可能な `launch_env` 辞書が含まれます。

worker によるディスパッチ（BE-0448）以降、`work_dir` はジョブのバンドルディレクトリであり、リクエストのパスはこのディレクトリからの相対パスです。`request.config` と `request.scenario` は常に相対パスです。`request.app_path` はターゲットの `subject.path` を書かれたとおりに運びます。バイナリを読むフックは、相対パスを自分の作業ディレクトリではなく `ctx.work_dir` を基準に解決します。`run-set` の fan-out のスロットは、1つの `work_dir` を共有することがあります（BE-0484）。そこから作ったパッケージは、ほかのジョブも使い回します。そのため、フックは `ctx.work_dir` を読み取り専用として扱います。ソースのチェックアウトからパッケージを組み立てる worker では、バンドルはパッケージ内の `bundle/` の下に置かれます。そのため、Device Farm のホスト上で設定ファイルからの相対パスを指す `pre_test_commands` のコマンドには、`bundle/` の接頭辞が必要です。

### フックの配線

フックは**プロセス起動時にのみ**配線されます。環境変数 `BAJUTSU_BATCH_HOOKS`（`module:factory` パスのカンマ区切りリスト）を通じてです。Bajutsu は各モジュールをインポートし、指定されたファクトリ関数を呼び出してフックインスタンスを生成します。`maxJobConcurrency` が 1 を超える worker では、すべてのスロットでこのインスタンスを共有するので、フックは同時に呼ばれることがあります。そのため、フックはスレッドセーフに作り、実行ごとの状態は `ctx.job_id` をキーにして持ちます。

```bash
BAJUTSU_BATCH_HOOKS=myapp.hooks:make_proxy_hook,myapp.hooks:make_audit_hook \
  bajutsu worker --worker-config devicefarm.worker.yaml
```

デプロイ側はフックモジュールをワーカーのイメージに同梱し、その変数で名前を指定します。読み込めないフックがあると、ワーカーは起動時に終了します。`serve` のエンドポイント、config のフィールド、バッチリクエストのフィールドは、いずれもフックを選択も設定もしてはなりません。フックの同一性は、デプロイ時の環境からのみ与えられます（`pre_test_commands` と同じ信頼境界です）。

```python
# myapp/hooks.py
from bajutsu.serve.batch_provider import BatchContext, BatchLifecycleHook

class ProxyHook(BatchLifecycleHook):
    def before_submit(self, ctx: BatchContext) -> None:
        psk = _mint_session_key(ctx.job_id)
        ctx.launch_env["PROXY_HOST"] = "proxy.internal"
        ctx.launch_env["PROXY_PSK"] = psk

    def after_run(self, ctx: BatchContext, verdict) -> None:
        _revoke_session_key(ctx.job_id)

def make_proxy_hook() -> ProxyHook:
    return ProxyHook()
```

> **セキュリティ上の注意。** `ctx.launch_env` 経由で注入された値はパッケージされる run config に載り、デプロイ自身の Device Farm プロジェクトにアクセスできるプリンシパルから見えます。秘密値を注入するフックは、長命な値ではなく**短命な per-run 値**を発行してください。

### キー衝突ガード

デバイス上のマージ順序は `{**target_env, **preconditions.subject.launch.env}` で、シナリオの `preconditions.subject.launch.env` が target レベルの値より優先されます。フックが注入したキーとシナリオの preconditions が衝突する場合、注入された値は暗黙的に上書きされます。これを早期に表面化させるため、`submit` はシナリオファイルを確認し、衝突があれば**投入時点でシナリオ名、キー、ファイル名を明示してエラー**を発生させます。アップロードは開始されません。

### checkpoint 再開時の動作

再起動によってワーカーが再リースされた場合、`before_submit` はスキップされます（実行は既にスケジュール済みでパッケージ済みです）。しかし、再開した実行の判定収集後に `after_run` は実行されます。`before_submit` でクレデンシャルを発行するフックは、`ctx.job_id` をキーとして永続化しておくことで、`after_run` が再起動後に取得・解放できるようにしてください。

## シリアル解決を手動で実証する

唯一の経験的な未知は、Bajutsu の Android バックエンドが Device Farm ホストの予約されたデバイスを拾えるかどうかです。`pre_test` の `adb devices` にそのデバイスが並び、`bajutsu run --udid booted` がそれを解決するはずです。これをエンドツーエンドで実証するには、実際の AWS アカウント、認証情報、Device Farm プロジェクト、そして課金が必要です。そのため、これは決定的な `make check` ゲート（クラウドのアカウントなしでどこでも動く必要があります）には**含めません**。実施は手動の手順とします。

1. `us-west-2` に Device Farm のプロジェクトとデバイスプールを作成し、それぞれの ARN を控えます。
2. showcase の Compose デバッグ APK をビルドします（`make -C demos/showcase/android compose-build`）。
3. サブミッター（またはワークフロー）を 1 つのシナリオ、たとえば `scenarios/firstlook.yaml` に対して実行します。
4. ダウンロードした成果物から、`adb devices` に予約されたデバイスが並んだこと、そしてシナリオが期待どおりの判定を持つ `manifest.json` を生成したことを確認します。サブミッターは CUSTOMER_ARTIFACT の zip（マニフェストを含む `runs/` ツリー）を保存先に展開し、Device Farm のファイル形式の成果物（`adb devices` の出力を含むデバイスログやテスト仕様のログ）はその隣の `logs/` サブディレクトリに書き出します。

自分のアカウントで確認できたら、ワークフローはより広いシナリオ一式を必要に応じて実行できます。

## iOS のデバイス署名を手動で実証する

iOS には、Android の経路にはない未知が加わります。バッチのアップロードが**署名済みのデバイスビルド**を伴わなければならない点です。Device Farm はアプリを物理デバイスへインストールするため、シミュレーター用レーンが出力する未署名の `.app` ではなく、デバイス用の `.ipa` が必要になります。さらに XCUITest ランナーは、あらかじめデバイスで有効な署名を持っていなければなりません。Device Farm はアプリを再署名しますが、ランナーは再署名しないためです（BE-0288）。したがって iOS の経路をエンドツーエンドで実証するには、ビルドに署名するための **Apple Developer アカウント**と、**AWS Device Farm アカウント**の両方が必要です。そのため、これは決定的な `make check` ゲート（未署名のまま、Apple や AWS のアカウントなしでどこでも動きます）には**含めません**。実施は手動の手順とします。

1. `us-west-2` に Device Farm のプロジェクトと iOS デバイスのデバイスプールを作成し、それぞれの ARN を控えます。
2. 署名済みのデバイス成果物を 2 つビルドします。アプリには 10 文字の Apple Team ID を渡してください。その team を Xcode にサインインさせておくと、`-allowProvisioningUpdates` が開発用プロファイルを発行できます。ランナーは代わりに[署名ファイル](ios-device-cloud.md#署名ファイル)を読みます（BE-0456）。ファイルを明示するときは `SIGNING=<path>` を渡します。

   ```bash
   make -C demos/showcase swiftui-ipa-device    DEVELOPMENT_TEAM=<10 文字の Team ID>
   make -C demos/showcase runner-build-device
   ```

   1 つ目はアプリの `.ipa` を `demos/showcase/ios/swiftui/build/export-device/BajutsuShowcaseSwiftUI.ipa` に出力します。2 つ目はデバイス署名済みの `BajutsuRunner.xctestrun` を `BajutsuKit/Runner/build/dd-device/Build/Products` の下に出力します。未署名の成果物を作ることはありません。`DEVELOPMENT_TEAM` が未設定のアプリのビルドと、署名ファイルがないランナーのビルドは、明確なメッセージとともに早期に失敗します。
3. iOS プラットフォームを選択して、1 つのシナリオ（たとえば `scenarios/firstlook.yaml`）を投入します。使うのは上記の [サブミッターの使い方](#サブミッターの使い方) と同じ `--platform ios` のコマンドで、そのドライラン用の `--package-only` を外し、代わりに `--project-arn <project-arn> --device-pool-arn <device-pool-arn>` を加えて実行を投入します。そのコマンドはランナーの `Products` ディレクトリをまるごとパッケージ（`--package BajutsuKit/Runner/build/dd-device/Build/Products=.`）するため、`.xctestrun` がその隣で `__TESTROOT__` として参照するテストバンドルも一緒にアップロードされます。ファイル単体では足りません。`--platform ios` は、XCUITest バックエンド、`IOS_APP` のアップロード種別、そして予約デバイスが解決に使う `--udid "$DEVICEFARM_DEVICE_UDID"` 引数を選択します。
4. ダウンロードした成果物から、シナリオが期待どおりの判定を持つ `manifest.json` を生成したことを確認します。Android の経路と同じく、サブミッターは CUSTOMER_ARTIFACT の zip（マニフェストを含む `runs/` ツリー）を保存先に展開し、Device Farm のファイル形式の成果物はその隣の `logs/` サブディレクトリに書き出します。判定は Bajutsu 自身の `manifest.json` から読み取り、Device Farm の PASSED/FAILED の分類からは読み取りません。落とされたエンタイトルメントに依存する機能では再署名後の挙動を、`simctl` に支えられたデバイス制御や権限付与を使うシナリオでは preflight によるスキップを、それぞれ見込んでください。いずれも上記の[実機の注意事項](#ios-再署名と実機のケーパビリティ)の 2 点です。

自分のアカウントで確認できたら、Android と同じように、ワークフローはより広い iOS のシナリオ一式を必要に応じて実行できます。

## iOS Simulator での実行を手動で実証する

[iOS Simulator のターゲット](#ios-simulator-のターゲット)の概念実証を、2026-12-01 に手動で行いました。未署名の showcase のビルドが、Device Farm の iPhone 16 Simulator で `scenarios/firstlook.yaml` に合格しました。判定は、Bajutsu がテスト用マシンで書いた `manifest.json` から出ています。この実行と、同じホストで `simctl` の機能を順に確かめた結果から、Device Farm の文書が iOS について明らかにしていなかった事実が定まりました（[BE-0557](../../roadmaps/BE-0557-devicefarm-ios-simulator/BE-0557-devicefarm-ios-simulator-ja.md)）。

| 問い | 結果 |
|---|---|
| `pre_test` の前に Simulator が起動し、アプリが入っているか | はい |
| `$DEVICEFARM_DEVICE_UDID` が Simulator を指すか | はい |
| テスト spec から `xcrun simctl` を呼べるか | はい（`pbcopy` を除く） |
| `IOS_APP` のアップロード種別が Simulator 用の `.ipa` を受け付けるか | はい |
| Simulator での `XCTEST_UI` の実行が独自のテスト spec に従うか | はい |

未解決の問いが 2 つ残ります。

| 問い | 答えに左右されるもの |
|---|---|
| `ios_test_host: default` で、Simulator の `macos_tahoe` の固定を置き換えられるか | spec が固定する test host |
| プラットフォームだけの選択で Android emulator が予約されうるか | Android のデバイスの選択 |

概念実証は host を固定していたので、1 つ目の問いには答えていません。2 つ目は iOS の実行では答えられません。実証を繰り返すには、`us-west-2` に iOS Simulator（`DEVICE_TYPE` が `VIRTUAL`）のデバイスプールを作り、showcase の Simulator 用の設定ファイルにある投入のコマンドを実行します。ワークフローを `route: ios-simulator` で起動しても構いません。判定は Bajutsu 自身の `manifest.json` から読み取り、Device Farm の PASSED/FAILED の分類からは読み取りません。
