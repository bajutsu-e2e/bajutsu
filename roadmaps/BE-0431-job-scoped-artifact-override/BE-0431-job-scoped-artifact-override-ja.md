[English](BE-0431-job-scoped-artifact-override.md) · **日本語**

# BE-0431 — アクティブな設定バインディングとは独立した、ジョブ単位のアーティファクト上書き

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0431](BE-0431-job-scoped-artifact-override-ja.md) |
| 提案者 | [@paihu](https://github.com/paihu) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0431") |
| 実装 PR | [#2034](https://github.com/bajutsu-e2e/bajutsu/pull/2034) |
| トピック | config の取得元 |
| 関連 | [BE-0393](../BE-0393-per-org-config-memory/BE-0393-per-org-config-memory-ja.md)、[BE-0413](../BE-0413-worker-app-binary-delivery/BE-0413-worker-app-binary-delivery-ja.md)、[BE-0268](../BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts-ja.md)、[BE-0160](../BE-0160-worker-credential-free-uploads/BE-0160-worker-credential-free-uploads-ja.md)、[BE-0336](../BE-0336-serve-device-farm-bounded-fan-out/BE-0336-serve-device-farm-bounded-fan-out-ja.md) |
<!-- /BE-METADATA -->

## はじめに

ホスティングされた`bajutsu serve`は、各ジョブを2つの入力に対して実行します。

- [ターゲット](../../docs/reference/glossary.md)の`appPath`。設定が名指す、ビルド済みアプリの
  binaryです。
- 同じ設定が名指すディレクトリの、scenarios。

現状、orgのserveがまだ持っていないものをジョブに使わせる唯一の方法は、orgの**アクティブな設定**を
差し替えることです。binaryとscenariosのどちらについても同じです。差し替えは、ジョブ単位の選択では
ありません。差し替えには、2つの作用があります。

- セッションを持たない呼び出し元（共有トークンやCIからのリクエスト）による差し替えは、デプロイの
  **フォールバック**バインディングを置き換えます。これは、セッションを持たないすべての呼び出し元が
  次に読む、唯一のレコードです。
- 差し替えは、orgの**記憶された設定**
  （[BE-0393](../BE-0393-per-org-config-memory/BE-0393-per-org-config-memory-ja.md)）も書き込みます。
  同僚の次のセッションが、最初の利用時にそれを引き継ぎます。

その後、
[BE-0413](../BE-0413-worker-app-binary-delivery/BE-0413-worker-app-binary-delivery-ja.md)が、バインド先の
ツリーのbinaryを、ジョブをリースしたworkerへ配送します。

本項目は、**ジョブ単位のアーティファクト上書き**を追加します。`run`へのリクエストが、保存済みの
`binary`アーティファクト、`scenarios`アーティファクト、またはその両方を名指します。名指しには、
それぞれsha256を使います。そのリクエストがdispatchするすべてのジョブは、名指されたアーティファクト
だけを解決の対象とします。

リクエストが名指さなかったレッグは、今日と同じように、orgのアクティブな設定バインディングを通じて
解決されます。バインディング自体は変わりません。そのバインディングに対して動く他のジョブやセッション
も、変わりません。

## 動機

継続的インテグレーション（CI）は、レビュー中の変更に対してrunを起動します。GitHubのpull requestは、
アプリケーションのコードと、それを動かすscenariosという2つを、同時に変更するのが普通です。したがって
CIが求めるrunは、「今回のビルドのbinaryを、このブランチのscenariosで動かす」ものになります。

今日この目的に使える経路は、
[`POST /api/compose`](../BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts-ja.md)と、
レガシーな単一zipの`POST /api/upload`の2つです。どちらも、dispatchのたびにorgのアクティブな設定を
差し替えます。この差し替えは、2つの別々の問題を引き起こします。

**1つ目の問題は、フォールバックバインディングの取り合いです。** すべてのCIリクエストは、ログイン用の
クッキーを運ばないので、セッションを持ちません。そのため、すべてのCIによる差し替えは、同じ
**デプロイのフォールバック**バインディング
（[BE-0393](../BE-0393-per-org-config-memory/BE-0393-per-org-config-memory-ja.md)）を置き換えます。
1つのデプロイに対する2つの並行したCIのdispatchは、この1つのレコードを取り合います。

`_register_and_dispatch`は、登録の時点でジョブの`cwd`と`bundle`を確定させます。そのため、損失が生じる
のは、呼び出し元自身の差し替えとその`run`との間の窓です。そこへもう一方の呼び出し元の差し替えが割り込む
と、runはそちらを解決の対象にしてしまいます。どちらの呼び出し元も、相手のジョブに触れるつもりは
なかったにもかかわらずです。

**2つ目の問題は、CIによる差し替えがCIの呼び出し元の外へ及ぶことです。** 同じ差し替えは、orgの
**記憶された設定**（[BE-0393](../BE-0393-per-org-config-memory/BE-0393-per-org-config-memory-ja.md)単位6）も書き込みます。同僚の*次の*セッションが、最初の利用時にそれを
引き継ぎます。あるCI runのために作られたビルドが、人間のWeb UIセッションが開くbinaryになり得ます。
そのメンバー自身が差し替えをしていなくても、起こります。

この2つの下には、3つ目のギャップがあります。
[BE-0413](../BE-0413-worker-app-binary-delivery/BE-0413-worker-app-binary-delivery-ja.md)は、1つの場合に
限って、binaryをリモートworkerへ配送します。その場合とは、リースされたジョブのバインディングが
[`Upload`](../BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts-ja.md)であるときです。
すべての`start_*`が合流する唯一の末尾が`_register_and_dispatch`であり、`Job.bundle`を刻む前に
`binding.upload is not None`という判定を行います。

次の2種類のジョブは、`bundle`を一切持ちません。

- Git由来の設定からdispatchされたジョブ。
- scenarioがサーバー側に保存された`materials`として運ばれるローカル設定から、dispatchされたジョブ。

こうしたジョブのリモートworkerは、configとscenarioのテキストを新規のワークスペースへ書き込みます
（`bajutsu/serve/server/worker_job.py`の`_materialize`）。しかし、そこにbinaryを置く手段がありません。
アプリは、そのworkerのディスク上にあらかじめ存在しているか、configの`build:`コマンドが取得してくる
必要があります。`build:`はシェルコマンドであり、アップロードされたbundleのサーバーコマンドにすでに
与えられているサンドボックス化
（[BE-0090](../BE-0090-uploaded-config-command-execution/BE-0090-uploaded-config-command-execution-ja.md)）
の外にあります。コントロールプレーンがコンテンツアドレス方式のアーティファクトとしてすでに持っている
binaryを、決定論的かつ認証情報不要な経路でそのworkerに届ける手段は、今日は存在しません。

3つのギャップはいずれも、同じ設計上の選択に行き着きます。配送が「どの設定がバインドされているか」に
絡め取られているのに対して、呼び出し元が実際に変えたい単位はジョブだからです。両者を切り離せば、CIの
runと人間のWeb UIセッションが、同じorgを共有しても互いを踏まずに済みます。`materials`ベースのジョブも、
アップロードされたbundleのジョブがすでに受けているのと同じ方法で、binaryを受け取れるようになります。

**検証可能な成果。** セッションを持たない2つの`run`ジョブを、API経由で同じデプロイに対して同時に
dispatchします。各ジョブは、自分自身の`binary`アーティファクトのsha256と、自分自身の`scenarios`
アーティファクトのsha256を名指します。どちらも、少し前にアップロードしたものです。両方のジョブが完了
し、それぞれが自分のscenariosを自分のbinaryに対して実行します。各runのマニフェストには、解決の対象と
した2つのsha256が記録されます。デプロイのフォールバックバインディングは変わりません。セッションを
持たない`GET /api/config`は、両方のジョブが戻った前後で同じ値を返します。

これは、今日は失敗します。ジョブ単位の経路がないため、どちらの呼び出し元も、まずこの1つの共有フォール
バックを差し替える必要があります。すると、2つ目の差し替えが、1つ目の呼び出し元のジョブが解決する対象
を変えてしまいます。

## 詳細設計

作業は、MECE（漏れなく重複なく）に3つの単位へ分かれます。

- ジョブ単位でスタンドアローンなアーティファクトを名指す部分
- そのアーティファクトを、ジョブの実行先へ届ける部分
- その接続点を固定するテスト

### 単位1 — アクティブなバインディングに触れない、ジョブ単位のアーティファクト参照

[BE-0268](../BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts-ja.md)は、
`binary`アーティファクトと`scenarios`アーティファクトを、それぞれ単体でアップロードして保存することを、
すでに可能にしています。どちらのアーティファクトも、sha256でコンテンツアドレス方式のまま保存されます。
`bind_artifact`は、何のアクティブな設定にもバインドせずに書き込みを終えます。本項目は、この保存先への
ジョブ単位の参照を追加します。

`start_run`は、任意項目`binaryArtifact`と`scenariosArtifact`の2つを受け付けます。どちらも、呼び出し元の
orgにすでに保存されているその種別のアーティファクトを名指す、sha256の16進ダイジェストです。
`valid_sha256`が、ダイジェストの形式を検証します。

#### リクエストが名指すレッグ

リクエストは、どちらか一方だけ、両方、あるいはどちらも名指さないことができます。**名指されなかった
レッグは、埋めるべき空白ではありません。** ジョブは、そのレッグを、今日とまったく同じように、orgの
アクティブな設定バインディングを通じて解決します。何も名指さないリクエストの挙動は、本項目が入る前と
変わりません。

このフォールバックが、2つのフィールドを互いに独立させます。アプリだけを作り直してscenariosを変えない
CIなら、`binaryArtifact`だけを名指します。scenarioを追加するpull requestなら、両方を名指します。

#### 上書きからのscenarioの解決

`scenariosArtifact`を名指すことは、要求されたscenarioを**どこから解決するか**を変えます。binaryの
レッグには、この変更に対応するものがありません。

今日の`start_run`は、ジョブができる前に、リクエストの`scenario`をバインド元に対して解決します。
`scope.runnable(...)`は、バインドされたツリーのscenariosディレクトリをglobします。ホスティングされた
デプロイでは、orgのscenarioストアからテキストを読み出して`materials`として送り出します。上書きの中
にしか存在しないscenarioは、この探索を既存の400で失敗します。scenarioを追加するpull requestは、まさに
その場合です。この小単位がなければ、このレッグは何も閉じません。

リクエストが`scenariosArtifact`を名指す場合、scopeは**上書き自身のエントリ一覧**に対して解決します。
serveは、workerを介さずにその一覧を読めます。`bind_artifact`が、アーティファクトをserveの
コンテンツアドレス方式のキャッシュ（`local_artifact_dir`）へ、すでに書き込んでいるからです。

探索を安全にする閉じ込めは、変わりません。クライアントの文字列はbasenameへ縮められ、信頼できる一覧に
対して`valid_scenario_ref`で検査されます。クライアントの決めた値がパスになることはありません
（[BE-0051](../BE-0051-serve-hardening-for-hosting/BE-0051-serve-hardening-for-hosting-ja.md)）。

ここから、2つの帰結が続きます。どちらも細部ではなく設計です。

- できあがる`Runnable`は、scenarioの`materials`を**持ちません**。workerは、1つのscenarioのテキストを
  埋め込みで受け取るのではなく、アーティファクト全体をリース経由で受け取って配置するからです。
  今日の`start_run`は、`on_worker`を`bool(materials)`から導いています。このフラグは、ジョブの
  トポロジーから決めるように変える必要があります。上書きを持つジョブは、materialsを一切送らなくても
  ワークスペース相対で動きます。
- 本項目は、`scenarios`の上書きを**zipに限り**、単一のYAMLファイルは明確なエラーで拒否します。zipの
  エントリは自分の名前を持っており、リクエストの`scenario`はその名前に対して照合されます。単一ファイル
  のアーティファクトは、dispatchの時点で名前を持ちません。リクエストのフィールドが運ぶのは、ダイジェスト
  だけです。compose自身の単一ファイル経路が成り立つのは、`POST /api/compose`がバイト列とは別にファイル名
  を受け取るからです。

#### フィールドを守るロール

2つのフィールドは、`POST /api/run`がすでに要求するeditorロールのままとします。`/api/config`、
`/api/upload`、`/api/compose`、アーティファクトのアップロードエンドポイントを守るadminロールへは、
上げません。

これらの経路がadminにある理由は、binaryを選ぶからではありません。**将来のrunが何を提供するかを、
org内のすべての呼び出し元に対して付け替える**からです。ジョブ単位の上書きは、1つのジョブについてだけ
選び、共有のレコードを何も書きません。これは、本項目全体が立脚している性質です。フィールドをadminで
守ると、ジョブ単位の選択に、共有状態の変更と同じ代価を課すことになります。さらに、動機が対象として
いるまさにそのCIの呼び出し元から、上書きが手の届かないものになります。

#### dispatch側の存在確認ゲート

dispatch側のゲートは、`artifact_exists`をそのままでは再利用できません。このヘルパーは、ストアの
エラーを意図的に「存在が確認できない」として扱います。そして、本物のミスと同じ
`200 {"exists": false}`を返します。そのまま再利用すると、一時的なエラーが確認済みのミスとして読み替え
られ、本項目が禁じる400にそのままなってしまいます。

本項目は、`artifact_exists`の背後に、3状態判定（存在、確認済みの不在、未確認）を切り出します。
`artifact_exists`自体は、`GET /api/artifacts/exists`をそのまま扱う薄いhandlerとして残ります。判定を
今の2状態へ絞り込みます。

dispatchゲートは、名指されたレッグごとに、この3状態の結果を読み取ります。

- 確認済みの不在であれば、ジョブを登録する前に400で拒否します。workerが後から取得しようとして初めて
  失敗が判明する、不透明なジョブ失敗にはしません。
- 存在が未確認であれば、再試行可能な503を返します。アーティファクトが一度もアップロードされていない
  と断定する400には、決してなりません。

`GET /api/artifacts/exists`自体は、今の2状態の契約を保ちます。確認済みのミスと未確認のどちらにも、
`200 {"exists": false}`を返します。既存の重複排除の呼び出し元は、どちらも「もう一度アップロードすれば
よい」と読んで安全なためです。クライアント側の挙動は変わりません。

#### アクティブなバインディングからの独立

この参照は、`Job.bundle`とは独立した新しい`Job`のフィールドとして運ばれます。`Job.bundle`は、[BE-0413](../BE-0413-worker-app-binary-delivery/BE-0413-worker-app-binary-delivery-ja.md)
が作った「`Upload`バインディングが解決するツリー」のままであり続けます。`state.binding_for`、
`bind_upload_config`、`remember_org_config_source`のいずれも変わりません。

異なるアーティファクトを名指す2つのジョブは、同じレコードを取り合いません。orgのバインド済み設定は
そのままで、1つのジョブだけがアーティファクトを名指す場合も、同じです。

#### 安定した契約としての保存キー

アーティファクトの保存キーは、4つの入力だけから決まる純粋な関数です。入力は、デプロイのオブジェクト
ストアのプレフィックス、org、アーティファクトの種別、sha256です。`artifact_store_key`が、
`bajutsu/serve/upload_artifacts.py`のorgの`uploads/<kind>/`プレフィックス配下で計算します。本項目は、
このキー構成を実装の詳細ではなく、安定した契約として扱います。

自前のバケットアクセス権を持つCIランナーを例に取ります。このランナーは、デプロイのプレフィックス、
自分のorg、種別、自分が計算したsha256を知っています。必要なのは4つすべてで、sha256だけでは足りません。
この4つがあれば、ランナーはそのキーへ直接バイトを書き込めます。`POST /api/artifacts/binary`は、
丸ごと省略できます。

dispatch APIが必要とするのは、結果としてできあがるsha256だけです。そのバイトをどう届けたかは問いません。
`GET /api/artifacts/exists`は、どちらの経路で書き込まれたsha256であっても、「このsha256はすでに保存済み
か」に同じように答えます。自前の認証情報と4つの入力すべてを持つ呼び出し元も、APIを経由した場合と同じ
アップロード省略を得られます。

#### 本項目が供給しない前提条件

本項目は、CIのジョブが提示できる資格情報を供給しません。バイトを書き込むことについては、serveの資格
情報を必要としない答えがあります。上で述べたキーへの直接書き込みです。dispatchでsha256を名指すこと
については、そのような答えがありません。

- `POST /api/run`は、editorロールを要求します。
- `POST /api/artifacts/binary`は、adminロールを要求します。
- GitHub OAuthを設定したデプロイでは、共有トークンがworkerのトラフィックだけに狭まります。そのため、
  素のbearerトークンはどちらのエンドポイントにも届きません（`docs/self-hosting.md`）。

そうしたデプロイには、今日CIのジョブへ差し出せる機械の身元がありません。本項目は、そのデプロイが
`POST /api/run`に対してすでに信頼している資格情報を、そのまま前提とします。トークン認証のデプロイ
であれば、共有トークンです。本項目は、そのリクエストにフィールドを2つ追加します。

OAuthのデプロイでCIのジョブに固有の身元を与えることは、認証についての別の意思決定であり、独自の脅威
モデルを伴います。配送の仕組みに便乗させず、それ自身の項目に委ねます。

### 単位2 — ジョブの実行先がどこであれ、上書きを届ける

ジョブが向かうdispatchのトポロジーは2つあり、上書きのレッグはそれぞれ異なる形で届きます。

| トポロジー | `binaryArtifact` | `scenariosArtifact` |
|---|---|---|
| ホスティングされたデプロイの`run`（[BE-0106](../BE-0106-post-completion-worker-model/BE-0106-post-completion-worker-model-ja.md)の`DbQueueExecutor`） | ジョブ自身のターゲットの`appPath`へ、ジョブ単位のワークスペース内で配置します | 同じワークスペース内で、そのターゲットのscenariosディレクトリへ配置します |
| シングルプロセスの`serve`の`run`（`LocalExecutor`） | 拒否します | 拒否します |

本項目が応えようとしているのは、ホスティングされたworkerのトポロジーです。この単位では、まずその配送を
述べたうえで、拒否に戻ります。クラウドバッチのファンアウトである`run-set`は、意図的な非ゴールです。
その理由は、workerの経路を述べたあとに一度だけ示します。

#### 署名と取得

リース時に、`worker_lease`は、名指された上書きごとにpresigned GETへ署名します。`bundle_urls`（[BE-0413](../BE-0413-worker-app-binary-delivery/BE-0413-worker-app-binary-delivery-ja.md)）
や`baseline_urls`（[BE-0160](../BE-0160-worker-credential-free-uploads/BE-0160-worker-credential-free-uploads-ja.md)）にすでに行っているのと、同じ方法です。リースは、署名したurlを`binary_url`と
`scenarios_url`という2つのキーで、追加で返します。

ジョブが運ぶ各sha256は、ストレージキーへ変換する前に、完全な16進ダイジェストとして再検証されます。
そのキーは、リースされたジョブ自身のorgへスコープを限ります。workerが値を持ち込むことはありません。

上書きを持つジョブに対して、リースがそのurlを一切署名しない場合を考えます。オブジェクトストアが設定
されていない場合です。このとき、workerはただちにジョブを失敗させます。bundleのリースがurlを一切署名
しなかった場合に、[BE-0413](../BE-0413-worker-app-binary-delivery/BE-0413-worker-app-binary-delivery-ja.md)がすでに同じ姿勢を取っています（`bajutsu/serve/cli/worker.py`の
「job needs bundle …, but the lease signed no url for it」）。失敗は、インストール時になって初めて
不透明に判明するのではなく、先に明示されます。

workerは、取得したそれぞれをハッシュ検証してから使います。[BE-0413](../BE-0413-worker-app-binary-delivery/BE-0413-worker-app-binary-delivery-ja.md)のストリーミングダウンロード兼検証の
経路を再利用します。

#### binaryの配置

binaryは、構成済みの`binary`レッグがすでに置かれる場所へ置かれます。workerは、ジョブ自身のconfigから
`appPath`を解決します。解決の対象は、ジョブが名指す1つのターゲットです。configが宣言するすべての
ターゲットではありません。`materialize_composition`の配置ループ
（`_place_scenarios_and_binaries_and_check_coherence`）は、web以外の*すべての*ターゲットの`appPath`に、
binaryを1つずつ書き込むからです。

この解決はプラットフォームを問いません。Androidターゲットの`appPath`も、iOSターゲットと同じように
扱われます。

バイト列は、`_place_binary`の「unzipするか、コピーするか」という分岐を通ります。分岐は、
`validate_bundle_config`が構成済みツリーに与えるのと同じ、[BE-0051](../BE-0051-serve-hardening-for-hosting/BE-0051-serve-hardening-for-hosting-ja.md)の経路閉じ込めのもとで動きます。この
書き込みは、`Upload`のツリーやGitチェックアウトが本来そこに置くはずだったものを上書きします。また、
`bundle`を一切持たない`materials`ベースのジョブが、ディスク上にまだ持っていないbinaryを受け取る経路
として、初めて機能します。

#### scenariosの配置

scenariosアーティファクトは、そのターゲットのconfigが名指すディレクトリへ配置されます。本項目は、その
ディレクトリの中身へマージするのではなく、**置き換え**ます。

置き換えには、専用の手順が要ります。置き換えは自動的に得られる性質だと読まれやすいのですが、実際には
得られません。`extract_bundle`は、zipのエントリを配置先へ書き込むだけで、何も削除しません。
`materialize_composition`でツリーが置き換わるのは、新しく作った空のディレクトリへ展開しているからに
すぎません。workerでは、配置先に、バインド元のツリーが置いたものがすでに入っています。そこでworkerは、
展開の前に、ターゲットのscenariosディレクトリを削除して空で作り直します。この操作も、他のすべての配置
と同じ[BE-0051](../BE-0051-serve-hardening-for-hosting/BE-0051-serve-hardening-for-hosting-ja.md)の閉じ込めのもとで行います。

置き換えることによって、runは、それを求めたブランチと一致します。マージにすると、ブランチ側で削除した
scenarioがディレクトリに残り続けます。ターゲットのディレクトリにあるscenarioすべてを対象とする
ファンアウトは、それを実行してしまいます。そのrunは、どのコミットにも対応しなくなります。

ここまではっきり削除と書けるのは、空にするディレクトリがジョブ自身のワークスペースの中にあり、バインド
元のツリーではないからです。下のワークスペースキーが、上書きを持つジョブに専用のツリーを与えます。

#### XCUITestのrunner

ここまでが、テスト対象のアプリについての話です。ただし、iOSでは、runがインストールする成果物は
アプリだけではありません。XCUITestはrunnerも必要とします。上書きはrunnerを運びませんが、多くの場合、
それは不要です。

- runnerはアプリに依存しません。1つのビルド済み`.xctestrun`とその成果物が、runの対象がどのアプリで
  あっても駆動します（[BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend-ja.md)）。ビルドが
  変わっても、runnerは変わりません。
- `xcuitest.testRunner`を指定しないSimulatorターゲットは、Bajutsuのwheelに同梱されたrunnerへ解決され
  ます（[BE-0292](../BE-0292-xcuitest-bundled-runner/BE-0292-xcuitest-bundled-runner-ja.md)）。wheelを
  インストールしたworkerはすでにそれを持っているため、runnerに関するものはジョブごとには一切運ばれ
  ません。
- `xcuitest.testRunner`を指定するターゲットでは、そのパスが自身のconfigのディレクトリを基準にrebaseさ
  れ、[BE-0051](../BE-0051-serve-hardening-for-hosting/BE-0051-serve-hardening-for-hosting-ja.md)によって閉じ込められます。アップロードされたbundleが自分のrunnerをツリー内に載せられるの
  は、この仕組みによります。そのツリーは、[BE-0413](../BE-0413-worker-app-binary-delivery/BE-0413-worker-app-binary-delivery-ja.md)がすでに配送します。

1つだけ、本項目では閉じない場合が残ります。実機ターゲット（`xcuitest.deviceType: device`）は、Bajutsuが
同梱できない署名済みrunnerを指定しなければなりません
（[BE-0288](../BE-0288-ios-device-signing-batch-build/BE-0288-ios-device-signing-batch-build-ja.md)）。
そのため、実機に対する`materials`ベースのジョブには、そのrunnerの配送経路が依然としてありません。本項目
がapp binaryについて閉じるのと、同じギャップです。

runnerはビルドではなくデプロイに属するため、ジョブ単位の上書きは形として適していません。署名済みrunner
の配送は、それ自体が別の問題です。その規模を見積もれる項目に委ねます。

#### ワークスペースキー

workerのワークスペースは、ジョブより長く生き続けます。`work`は、workerの生涯全体を通じて1つのディレクトリ
のままです。上書きを配置しながら、今日のワークスペースキーを変えずにおくと、その上書きが、同じworker上
で次にリースされるジョブへ持ち越されてしまいます。上書きを持たないジョブや、同じbundleを使うジョブは、
それと知らされないまま、持ち越されたものに対して動き始めることになります。そこで本項目は、上書き自体を
ワークスペースキーの一部にします。

| ジョブ | ワークスペース |
|---|---|
| bundleジョブ、上書きなし | `.bundles/<org>/<bundle id>`（今日と同じキーのまま、変わりません） |
| bundleジョブ、上書きが片方または両方あり | `(bundle id, 上書きの同一性)`でキー付けされた、専用のツリー |
| materialsベースのジョブ、上書きが片方または両方あり | workerの共有作業ディレクトリの代わりに、`(materials identity, 上書きの同一性)`でキー付けされたディレクトリ |
| materialsベースのジョブ、上書きなし | workerの共有作業ディレクトリ（今日と同じまま、変わりません） |

このキーに含まれる**上書きの同一性**は、名指されたレッグ全体から作るダイジェストです。`_composition_id`が
compose用のキャッシュキーをすでに作っているのと、同じ方法で作ります。種別の順序を固定してshaを連結し、
存在しないレッグは空のセグメントとして加わります。本物の64文字のダイジェストが、その空のセグメントと
衝突することはありません。

その隣に置く**materialsの同一性**は、materialsベースのジョブが自分のスペックにすでに載せているもの、
すなわちconfigのテキストとscenarioのテキストから作るダイジェストです。configが異なる`appPath`を名指す
2つのジョブを隔てるのは、この同一性です。

ジョブのツリーをこのようにキー付けしても、bundleの2度目のダウンロードを招いてはなりません。不用意に
書くと、まさにそれを招きます。`_bundle_workspace`が今日bundleのツリーをbundle idでキー付けしているのは、
「同じbundleを使う2つ目のジョブがそれを再利用し、何も取得しない」ためです。上書きを*そのキー*へ折り
込むと、新しいビルドのたびに別のキーになります。本項目が速くしようとしているまさにその作業で、bundle
のzipの完全な再取得と再展開が起きます。

そこで、2つのキーは分けたままにします。bundleキャッシュはbundle idのキーを保ち、取得は1度きりのまま
です。ジョブのツリーは、そのキャッシュ済みbundle**から**作る、上書き単位のディレクトリです。上書きの
代価は、ネットワークの往復ではなく、ローカルのコピーで済みます。引き継ぐディスクコストは[BE-0413](../BE-0413-worker-app-binary-delivery/BE-0413-worker-app-binary-delivery-ja.md)の
ものです。`docs/self-hosting.md`は、bundleキャッシュを刈り込むことでそれを管理するよう、運用者にすでに
案内しています。

上書きを名指さないジョブは、今日のキーをそのまま保ちます。既存の挙動は何も変わりません。上書きを持つ
ジョブだけが、専用のツリーを得ます。これにより、配置は構造的にジョブ単位になります。上のscenariosの
手順で、バインド元のツリーに触れずにディレクトリを空にできるのも、このためです。この設計は、
アーティファクトの同一性はその中身のダイジェストであり、異なる2つのbinaryは異なる2つのツリーになる
という、[BE-0413](../BE-0413-worker-app-binary-delivery/BE-0413-worker-app-binary-delivery-ja.md)自身の原則に従うものです。

#### シングルプロセスのトポロジー

シングルプロセスのローカル`serve`は、別のトポロジーです。そこでは、serve自身がジョブを実行し、運用者
自身のプロジェクトディレクトリで動きます。`_register_and_dispatch`は、どのトポロジーでもバインディング
から`job.cwd`を確定させます。判別の基準は、バインディングの種類ではありません。基準はexecutorで、
`LocalExecutor`か、ホスティングされたデプロイの[BE-0106](../BE-0106-post-completion-worker-model/BE-0106-post-completion-worker-model-ja.md)の`DbQueueExecutor`かです。

本項目は、`LocalExecutor`のデプロイでは、2つの上書きフィールドのどちらも、明確なエラーとともに**拒否**
します。拒否しなければ、`appPath`にある運用者のビルド出力や、運用者が編集中のscenariosを上書きする
ことになります。serveは、そこに配置を隔離するためのワークスペースを持ちません。workerではワークスペース
キーが解決している汚染の問題に、ローカルでは同等の答えがありません。運用者のプロジェクトディレクトリ
を黙って書き換えることは、prime directive 2が禁じる、予告のない副作用そのものです。

シングルプロセスの`serve`を使う運用者は、ファイルシステムへ直接アクセスできます。このフィールドがなく
ても、`appPath`を好きな場所へ向けられます。この拒否により、本項目は、それが解決しようとしている問題が
生じるトポロジーだけにスコープを保ちます。workerがジョブを実行し、serveがワークスペースを持つ、
ホスティングされた分離構成です。

#### クラウドバッチのファンアウト

クラウドバッチのファンアウトである`run-set`は、どちらの上書きも運びません。その理由は、レッグを届ける
のが難しいからではありません。**本項目が対象とする分離構成では、`run-set`は今日そもそも動きません。**

- Device Farmのパッケージは、`state.devicefarm_package_root`から作られます。この値は、`serve()`が起動時
  に設定します。
- workerは、自前の`ServeState`を、このフィールドなしで組み立てます。そのため、データベースのキューから
  リースされたクラウドバッチのジョブは、configとscenarioしか入っていない一時的なワークスペースへ
  フォールバックします。
- Device Farmの`APPIUM_PYTHON_TEST_PACKAGE`検証は、そのジョブを拒否します。パッケージのルートには、
  Bajutsu自身の`tests/`と`pyproject.toml`が必要だからです。
- checkoutではなくwheelからインストールしたBajutsuでも、この値は`None`になります。

`bajutsu/serve/jobs.py`は、この制限をバッチdispatcher自身のdocstringに書いています。

実行されない経路に上書きの分岐を設計することは、何もないものに対して設計することです。その経路に欠けて
いる2つの前提条件は、同じdocstringにすでに挙がっています。

- workerの状態へ配線された、パッケージルート
- **ホストをまたいで持ち運べる、アプリのアーティファクトのパス**

本項目は、後者を供給します。`binary`アーティファクトは、sha256で指定され、署名付きurlで取得され、
worker上で検証されます。これは、worker側の`run-set`が必要とする、持ち運べるパスそのものです。しかも、
`run-set`がそれを使うかどうかに関わらず存在します。上書きを`run-set`へ広げることは、パッケージルートを
配線する項目の仕事です。その項目は、本項目を重複させずに土台にできます。

#### 失敗とプロベナンス

取得の404または410は、[BE-0413](../BE-0413-worker-app-binary-delivery/BE-0413-worker-app-binary-delivery-ja.md)が扱う「bundle不在」（`bundle unavailable`）と同じ方法で、ジョブを終了
させます。ハッシュ不一致は別です。[BE-0413](../BE-0413-worker-app-binary-delivery/BE-0413-worker-app-binary-delivery-ja.md)は、ハッシュ不一致を一時的な扱いに分類します。そのため、
リースが失効し、次の試行で成功できます。切り詰められたダウンロード1回で、恒久的な失敗ジョブにはなりません。

いずれの場合も、誤ったbinaryや誤ったscenariosのままrunが始まることはありません。バインディングが本来
解決していたはずのものへ、黙ってフォールバックすることもありません。

runのマニフェストには、上書きした各sha256を、[BE-0073](../BE-0073-serve-zip-bundle-upload/BE-0073-serve-zip-bundle-upload-ja.md)がすでに持つbundleプロベナンスと並べて記録します。
どのアーティファクトを実際にインストールしたジョブだったかを、後から答えられる状態に保つためです。

### 単位3 — テストとドキュメント

ゲートは、ネットワークとSimulatorのどちらも使わずに各接続点をカバーします。

- `start_run`は、ジョブを登録する前に、orgのアーティファクトストアが保持していない`binaryArtifact`や
  `scenariosArtifact`を拒否します。
- 存在確認でdispatchゲートに一時的なストアのエラーが起きた場合は、アーティファクトが
  一度もアップロードされていないと断定する400ではなく503を返します。
- どちらのフィールドも名指さないリクエストは、今日とまったく同じようにdispatchされ、両方のレッグを
  orgのバインディングを通じて解決します。
- `binaryArtifact`だけを名指すリクエストは、scenariosをバインディングを通じて解決し続けます。
  `scenariosArtifact`だけを名指すリクエストは、`appPath`をバインディングを通じて解決し続けます。
- `scenariosArtifact`を名指すリクエストは、そのアーティファクトの中に**しか**存在しないscenario
  （orgのscenarioストアにもバインド元のツリーにもないもの）を実行します。今日は400になる、pull request
  の場合です。
- 同じジョブはscenarioの`materials`を一切送らず、それでもワークスペース相対で動きます。ワークスペース
  相対を決めるフラグが`bool(materials)`へ退行しないことを確かめます。
- 上書きの一覧にないscenario名は、既存の閉じ込めのエラーで拒否されます。パス区切りを含む名前は、探索の
  前にbasenameへ縮められます。
- 単一YAMLの`scenarios`上書きは、リクエストの`scenario`が決して一致しない生成名で配置されるのではなく、
  明確なエラーで拒否されます。
- どちらの上書きフィールドを持つジョブも、`POST /api/run`がすでに要求するeditorロールで受け付けられます。
- `worker_lease`は、対応する上書きを持つジョブに対して、リースされたジョブのorgに限定した
  `binary_url`と`scenarios_url`に署名します。
- 上書きを持つジョブでリースがそのurlを一切署名しなかった場合は、bundleジョブでurlが
  署名されなかった場合と同じように、ジョブはただちに失敗します。
- `bundle`を持たない`materials`ベースのジョブが、取得したアーティファクトをconfigの`appPath`へ配置して
  実行します。
- Androidターゲットの上書きは、iOSターゲットと同じ接続点を使って、自分自身の`appPath`に配置されます。
- iOSターゲットとAndroidターゲットの両方を宣言するconfigに対する上書きは、ジョブ自身のターゲットの
  `appPath`にだけ配置され、もう一方のターゲットの`appPath`は変わりません。
- `.app`のzipバンドルアーティファクトは、zipファイルのまま配置されるのではなく、ディレクトリへ展開
  されます。
- zip形式の`scenarios`上書きは、ターゲットのscenariosディレクトリを置き換えます。そのため、バインド先の
  ツリーにあって上書きにないscenarioは実行されません。単に展開するだけでは何も削除されないため、見落と
  されがちな場合です。
- 上書きを持つbundleジョブは、zipを取得し直すのではなくキャッシュ済みbundleを再利用します。そのため、
  上書き単位のツリーに2度目のダウンロードの費用はかかりません。
- バインド済みの`Upload`と2つの上書きの両方を持つジョブは、バインドされたツリー自身のbinaryやscenarios
  ではなく、上書きをインストールします。
- 異なるアーティファクトを名指す2つの並行ジョブは、それぞれ自分のものをインストールし、どちらもorgの
  アクティブな設定バインディングを変えません。
- 同じbinaryの上書きを名指す2つのmaterialsベースのジョブは、それぞれのconfigが異なる`appPath`を名指す
  場合、別々のワークスペースを得ます。
- binaryの上書きは共通でscenariosの上書きが異なる2つのジョブも、別々のワークスペースを得ます。上書きの
  同一性が両方のレッグを覆うためです。
- 上書きを持たないジョブが、それを持っていたジョブの後に同じworker上でリースされることが
  あります。この場合も、持ち越されたものではなく自分自身のバインディングのbinaryとscenariosに対して
  実行されます。これは、既存の「並行する2つのジョブ」の箇条書きではカバーされない、1つのworker上での
  逐次的な失敗です。
- 上書き取得時の404はジョブを失敗させます。この場合、インストール済みのものは残りません。一方で
  ハッシュ不一致は、ジョブを失敗させることなくリースだけ失効させ、再試行に委ねます。
- `LocalExecutor`のデプロイでdispatchされたジョブは、どちらの上書きフィールドも拒否され、運用者の
  `appPath`のbinaryとscenariosディレクトリはそのまま残ります。
- どちらの上書きフィールドを持つ`run-set`のリクエストも拒否されます。非ゴールが、散文の読み手任せでは
  なく実際に強制されることを確かめます。
- `scenariosArtifact`を伴う`run-set`のリクエストは、既存の`materials`拒否と同じ姿勢で拒否されます。

`docs/self-hosting.md`、`docs/cli.md`、およびそれぞれの日本語ミラーに、2つの上書きフィールドと、
それに対してジョブのマニフェストが何を記録するかについての段落を追加します。

## 検討した代替案

| 代替案 | 採用しなかった理由 |
|---|---|
| アーティファクトを生のオブジェクトストレージパス（`prefix/org/<path>`）で名指し、場所だけを根拠に信頼する | コンテンツアドレス方式を手放します。そのパスにあるオブジェクトは後から差し替わり得るため、runのマニフェストはどのバイト列をインストールしたのかを言えなくなります。また、[BE-0413](../BE-0413-worker-app-binary-delivery/BE-0413-worker-app-binary-delivery-ja.md)のsha再検証や[BE-0051](../BE-0051-serve-hardening-for-hosting/BE-0051-serve-hardening-for-hosting-ja.md)の閉じ込めがすでに閉じているパス検証の面を作り直すことになり、sha256による参照が与えない能力を何も追加しません。 |
| `binary`レッグだけを上書きの対象とし、scenariosは差し替えに委ねる | 動機となっている場合の半分しか閉じません。コードを変えるpull requestは、同じコミットでscenarioを追加・編集することが普通です。そのためCIのrunは、scenariosのためにorgのアクティブな設定を結局差し替えることになります。デプロイのフォールバックバインディングの取り合いと、orgの記憶された設定への書き込みという、本項目が取り除こうとしている2つがどちらも戻ってきます。 |
| ジョブ単位の上書きを`config`レッグにも広げる | configは、どのターゲットが存在するか、各ターゲットの`appPath`が何か、scenariosがどこにあるかを決めます。configを上書きすると、他の2つのレッグと2つのトポロジーが解決の基準にしている入力そのものが変わります。ジョブが名指したターゲットが、上書き後のconfigに存在しないこともあります。これは、本項目の動機がまだ求めていない答えを必要とします。ここで追加する2つのフィールドは任意かつ独立なので、`configArtifact`は後の項目が純粋に追加するだけの変更のままでいられます。 |
| 単一YAMLの`scenarios`上書きを、`POST /api/compose`と同じように受け付ける | composeが1つのYAMLファイルを扱えるのは、同じリクエストがバイト列とは別にファイル名を運ぶからです。dispatchのフィールドが運ぶのはダイジェストだけです。そのため単一ファイルの上書きは生成名で配置するしかなく、その名前はリクエスト自身の`scenario`の値と決して一致しません。つまりジョブは、呼び出し元がアップロードしたのとは別のscenarioへ解決してしまいます。zipに限れば、解決が必要とするエントリ名はアーティファクトの中に残ります。 |
| 2つの上書きフィールドを、アーティファクトやバインディングのエンドポイントと同じadminロールで守る | これらのエンドポイントがadminにあるのは、binaryを選ぶからではなく、org全体に対して*将来の*runが何を提供するかを付け替えるからです。ジョブ単位の上書きは1つのジョブについてだけ選び、共有のレコードを書きません。共有状態の変更と同じ代価を課すと、`POST /api/run`で認証する本項目対象のCIの呼び出し元から手の届かないものになります。 |
| 上書きの同一性をbundleキャッシュのキーへ折り込む | bundleのツリーは今日bundle idでキー付けされ、同じbundleの2つ目のジョブは何も取得しません。上書きを折り込むと新しいビルドごとに別のキーになり、本項目が応えようとしているCIの作業でbundleのzipの完全な再取得と再展開を強います。キーを分けたままにすれば、同じ分離がローカルのコピーで得られます。 |
| `scenarios`の上書きを、置き換えではなくバインド先ツリーのディレクトリへマージする | マージは、バインド先のツリーが持っていたものをそのまま残します。そのため、ブランチが削除したscenarioが残り、ターゲットのディレクトリ全体を対象とするファンアウトがそれを実行します。そのrunはどのコミットにも対応しません。CIの判定が必要とするものの逆です。 |
| 上書きを`run-set`のクラウドバッチファンアウトへ広げる | `run-set`は、本項目が対象とするserveとworkerの分離構成では動きません。workerの`ServeState`が`devicefarm_package_root`を持たないため、上書き以前にDevice Farmのパッケージ検証がジョブを拒否します。実行されない経路に分岐を作ることは、何もないものに対して設計することです。そのパッケージルートを配線する項目が、本項目がすでに提供する持ち運べるアーティファクトのパスを使って、上書きを広げられます。 |
| 今日の2つの経路と同じように、すべてのdispatchの前に差し替え（`bind`/`compose`）を要求する | orgのアクティブな設定を変更の単位にしてしまいます。すべてのセッションを持たないCIの呼び出し元は、自分のジョブが求めたアーティファクトを得る代わりに、1つのデプロイのフォールバックバインディングを取り合うことになります。加えて、この差し替えはorgの記憶された設定も書き込むため、あるメンバーの次のセッションがそれを引き継ぎます。 |
| アーティファクト用のpresigned PUTアップロードエンドポイントを、唯一サポートする転送手段として追加する | 動機となっているギャップを閉じるためには不要です。`POST /api/artifacts/binary`と`GET /api/artifacts/exists`は、すでに呼び出し元の重複排除とアップロードを今日可能にしています。presigned PUT版は、大きなbinaryについてコントロールプレーン自身のディスクを経由する往復を1回省けますが、それは後続の最適化であり、この項目を妨げるものではありません。この項目がdispatch時に交わす契約は、結果としてのsha256であって、それがどう届いたかではありません。 |
| 上書きを一切持たないすべてのジョブについて、bundle/Gitツリーから`appPath`を再配置する（または持ち越しを削除する） | materialsベースのジョブには、再配置の元になるソースツリーがありません。そのため、この経路には削除の手順とトポロジーごとの分岐が必要になりますが、ワークスペースをキー付けする方法なら分離が構造的になり、どちらも必要ありません。 |
| XCUITestのrunnerを、3つ目の上書きレッグとして運ぶ | runnerはアプリに依存せず、ビルドが変わっても変わりません（[BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend-ja.md)）。つまりrunnerはジョブではなくデプロイに属します。Simulatorターゲットはwheel同梱のrunnerへすでに解決され（[BE-0292](../BE-0292-xcuitest-bundled-runner/BE-0292-xcuitest-bundled-runner-ja.md)）、アップロードされたbundleは指定済みの`xcuitest.testRunner`を自分のツリー内に載せられます。本当に欠けているのは、実機かつmaterialsベースのジョブ向けの署名済みrunner（[BE-0288](../BE-0288-ios-device-signing-batch-build/BE-0288-ios-device-signing-batch-build-ja.md)）ですが、これはデプロイ単位の配送の問題であり、ジョブ単位の上書きでは解決しません。 |
| `record`と`crawl`にも上書きを提供する | 動機は、すべてが判定に向かうCIのdispatchであり、`run`が応えるものです。2つのTier-1オーサリング経路のどちらも、根拠になりません。`record`は自然言語のゴールに向けてAIとともに探索し、scenarioを書きます。`crawl`は幅優先で探索し、画面マップを書きますが、`docs/cli.md`はこれが決して合否判定のゲートではないと述べています。`record`の出力は、そのジョブより長く残ることも理由です。オーサリングされたscenarioはorgのscenarioストアへ永続化されます（`Job.record_save`、`out_path`）。一時的なジョブ単位のbinaryに対してオーサリングされた永続的なアーティファクトは、どのbinaryがそれを形作ったかの記録を持ちません。一方、`run`のマニフェストは上書きしたsha256を刻みます。この経路は、後の項目がそれ自身の根拠とともに追加できます。 |

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 単位1 — `binaryArtifact`と`scenariosArtifact`のリクエストフィールド。どちらも任意項目であり、
      存在確認を行います。両方とも`Job.bundle`とは独立に`Job`へ運ばれます。名指されなかったレッグは、
      引き続きorgのバインディングを通じて解決されます。`scenariosArtifact`を名指した場合は、リクエストの
      `scenario`の探索を上書きのエントリ一覧へ移し、scenarioのmaterialsを送らず、zipを必須にします。
- [x] 単位2 — 本項目は、workerのトポロジーで名指された上書きに署名・配送します。展開の前にターゲットの
      scenariosディレクトリを空にし、ジョブのツリーをbundleキャッシュとは別にキー付けします。
      `LocalExecutor`のデプロイと`run-set`では、どちらのフィールドも拒否します。runのマニフェストには、
      プロベナンスを記録します。
- [x] 単位3 — 各接続点のテストと、`self-hosting`/`cli`ドキュメント。

ログ：

- [#2034](https://github.com/bajutsu-e2e/bajutsu/pull/2034) — 単位 1〜3 を1つの変更で実装しました。
  `start_run` は `binaryArtifact` / `scenariosArtifact` を受け付けます。存在確認には3状態の
  `artifact_presence` を使い、存在しないと確定すれば 400、ストアが答えられなければ 503 を返します。
  リースは `binary_url` / `scenarios_url` に署名します。worker は上書きごとにキー付けしたツリーを作り、
  `place_overrides` で上書きを配置します。上の本文からは、現在のコードに合わせて次の3点を変えました。
  - `job_spec` はこれまで `provenance` を運んでおらず、worker で走った job のマニフェストには何も
    記録されていませんでした。spec で運ぶようにしたので、bundle の job（[BE-0073](../BE-0073-serve-zip-bundle-upload/BE-0073-serve-zip-bundle-upload-ja.md)）の欠落も解消します。
  - シナリオの探索では、アーティファクトを `_fetch_artifact`（ローカルキャッシュ、次にオブジェクト
    ストア）で読みます。アップロードを受けたのと別のレプリカには、ローカルのコピーがないためです。
  - worker のツリーのキーには target も含めます。バイナリはその target の `appPath` だけに置くので、
    含めないと同じ config の2つの target が1つのツリーを共有してしまいます。

## 参考

- [BE-0393 — org ごとに config を覚え、セッションごとに復元する](../BE-0393-per-org-config-memory/BE-0393-per-org-config-memory-ja.md)
  ——バインドが実際に動かすバインディングがどれかを定義する項目。
- [BE-0413 — アップロードされたアプリのbinaryを、ジョブを実行するworkerへ届ける](../BE-0413-worker-app-binary-delivery/BE-0413-worker-app-binary-delivery-ja.md)
  ——本項目がスタンドアローンなアーティファクトに対して再利用する、presigned GETによる配送とダウンロード検証の経路。
- [BE-0073 — config・シナリオ・アプリバイナリを zip でまとめてアップロードし Web UI から実行する](../BE-0073-serve-zip-bundle-upload/BE-0073-serve-zip-bundle-upload-ja.md)
  ——本項目の上書きしたsha256が加わる、runマニフェストのプロベナンスブロック。
- [BE-0268 — config・scenarios・アプリbinaryを、独立したコンテンツアドレス方式のアーティファクトとしてアップロードする](../BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts-ja.md)
  ——本項目がバインドせずに参照する、スタンドアローンでコンテンツアドレス方式の`binary`アーティファクトと`scenarios`アーティファクト。
- [BE-0325 — 変更されたレッグだけをアップロードして、アクティブな構成を再利用する](../BE-0325-compose-incremental-artifact-upload/BE-0325-compose-incremental-artifact-upload-ja.md)
  ——本項目のジョブ単位の上書きが、非破壊な代替手段として位置づく、compose時の利便性向上。
- [BE-0160 — presigned URLによる、認証情報不要なworkerアップロード](../BE-0160-worker-credential-free-uploads/BE-0160-worker-credential-free-uploads-ja.md)
  ——`binary_url`と`scenarios_url`が拡張する、presigned URLの仲介の仕組み。
- [BE-0090 — アップロードされたbundle設定からのコマンド実行の統治とサンドボックス化](../BE-0090-uploaded-config-command-execution/BE-0090-uploaded-config-command-execution-ja.md)
  ——本項目がなければ、`materials`ベースのジョブ自身のbinary取得が今日頼ることになる`build:`の統治。
- [BE-0106 — 完了後方式のworkerモデル](../BE-0106-post-completion-worker-model/BE-0106-post-completion-worker-model-ja.md)
  ——2つの上書き用urlが`bundle_urls`や`baseline_urls`と並んで参加する、リースのプロトコル。
- [BE-0292 — XCUITest ランナーを同梱して testRunner を省略可能にする](../BE-0292-xcuitest-bundled-runner/BE-0292-xcuitest-bundled-runner-ja.md)
  ——Simulatorのrunにrunnerの配送が不要な理由。本項目の上書きがアプリとそのscenariosだけを対象にできる根拠。
- [BE-0336 — serve から Device Farm へ投入する、デバイス数を制限したシナリオ単位の分割実行](../BE-0336-serve-device-farm-bounded-fan-out/BE-0336-serve-device-farm-bounded-fan-out-ja.md)
  ——本項目が非ゴールとして名指すクラウドバッチのファンアウト。そのパッケージルートがworkerの状態へ
  配線されることがなく、分離構成ではファンアウト自体が動かないためです。
