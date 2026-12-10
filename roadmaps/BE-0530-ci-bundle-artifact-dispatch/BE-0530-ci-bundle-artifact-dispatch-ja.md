[English](BE-0530-ci-bundle-artifact-dispatch.md) · **日本語**

# BE-0530 — アップロードしたプロジェクトのbundleをリクエストごとに指定して、CIのdispatchを実行する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0530](BE-0530-ci-bundle-artifact-dispatch-ja.md) |
| 提案者 | [@paihu](https://github.com/paihu) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0530") |
| 実装 PR | [#2667](https://github.com/bajutsu-e2e/bajutsu/pull/2667) |
| トピック | config の取得元 |
| 関連 | [BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity-ja.md)、[BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override-ja.md)、[BE-0073](../BE-0073-serve-zip-bundle-upload/BE-0073-serve-zip-bundle-upload-ja.md)、[BE-0243](../BE-0243-upload-bundle-durable-storage/BE-0243-upload-bundle-durable-storage-ja.md)、[BE-0268](../BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts-ja.md)、[BE-0393](../BE-0393-per-org-config-memory/BE-0393-per-org-config-memory-ja.md)、[BE-0492](../BE-0492-worker-command-execution-policy/BE-0492-worker-command-execution-policy-ja.md)、[BE-0484](../BE-0484-job-group-lease/BE-0484-job-group-lease-ja.md)、[BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch-ja.md) |
<!-- /BE-METADATA -->

## はじめに

継続的インテグレーション（Continuous Integration、CI）のパイプラインは、**machine identity**として
`bajutsu serve`に接続します（[BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity-ja.md)）。対象は、ホスティングされた`serve`です。パイプラインは、GitHub ActionsのOpenID
Connectトークンをserveのログインに交換します。このログインは1つのorgとして動作します。
アーティファクトのアップロードとrunのdispatchはできますが、configのバインドはできません。
`POST /api/config`、`POST /api/upload`、`POST /api/compose`は、いずれも許可リストの外にあるからです。

本項目は、パイプラインが自分のプロジェクトを持ち込めるようにします。新しいアーティファクトの種類
`bundle`は、プロジェクトのzipを保存するだけで、何もバインドしません。zipには、config、シナリオの
ツリー、configが参照するファイルのうちconfigのディレクトリ内にあるものが入ります。新しいリクエストフィールド`bundleArtifact`は、
保存したbundleをsha256で指定します。新しいコマンド`bajutsu bundle`は、同じBajutsuとPythonであれば、同じツリーから常に同じ
sha256になるように、そのzipを書きます。`POST /api/run`と`POST /api/run-set`の両方がこのフィールドを
受け付けます。そうしたリクエストは、どのバインディングでもなく、指定したbundleに対して実行されます。
`binaryArtifact`による上書き（[BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override-ja.md)）を重ねて、アプリのバイナリを差し替えることもできます。
`run-set`でも同じです。

その結果、CIの判定はコミットだけで決まります。config、シナリオ、アプリは、すべてパイプラインが
アップロードしたものです。orgやデプロイが何をバインドしているかは関係しません。

## 動機

### machine identityはデプロイのフォールバックを読み、multi-orgのデプロイではそれが空になる

machine identityは、`binding_for(None, org)`でconfigを解決します。[BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity-ja.md)は、これを意図して
選びました。ログインごとにslotを持たせると、トークンを交換するたびにGitかbundleの取得が走ります。
さらに、`MAX_SESSION_BINDINGS`で上限を決めたmapから、メンバーのslotを押し出してしまいます。
`None`での呼び出しは、代わりにデプロイのフォールバックのバインディングを読みます。この
バインディングには、`serve`を起動したときのconfigが入っています。

multi-orgのデプロイでは、orgごとにconfigが異なるため、運用者は`--config`なしで`serve`を起動します。
するとフォールバックは空になります。パイプラインからの`POST /api/run`と`POST /api/run-set`は、
どれも`open a config first`（400）を返します。このようなデプロイでは、CIの判定をまったく実行
できません。

### 回避策は、どれもメンバーか並行するパイプラインに負担を残す

パイプラインがdispatchの前にcomposeしてはならない理由は、[BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity-ja.md)がすでに挙げています。
`POST /api/compose`は、orgのアクティブなconfigをバインドし直します。orgの記憶された設定
（[BE-0393](../BE-0393-per-org-config-memory/BE-0393-per-org-config-memory-ja.md)）も書き込むため、メンバーの次のログインがそれを引き継ぎます。同じorgの2つのパイプラインは、
1つのバインディングを取り合います。その結果、一方のジョブがもう一方の求めたものを実行します。
[BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity-ja.md)は、dispatch時に指定するジョブ単位の参照という答えを示しました。ただし、そのフィールドは後の
項目に委ねています。本項目は、[BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity-ja.md)が想定した3つの組み合わせの代わりに、bundleへの参照としてそれを定めます。

shared tokenによるバインドにも、より広い範囲で同じ問題があります。ログインを持たない呼び出し元が
読むフォールバックを、すべてのorgについて置き換えてしまいます。

### レッグ単位の上書きでは、プロジェクトを運べない

[BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override-ja.md)は、ジョブごとにバイナリとシナリオのツリーという2つのレッグを上書きします。configも
変えるパイプラインには、3つ目のレッグがありません。3つのレッグを組み合わせても、次の点が足りません。

| 足りない点 | 理由 |
|---|---|
| 別ディレクトリのファイル | 上書きのzipはターゲットのscenariosディレクトリにだけ置かれ、configが別のディレクトリに置くfixtureやcomponentはworkerに届きません |
| configからの相対パス | 上書きのツリーには`bajutsu.config.yaml`とscenariosディレクトリしかなく、その外を指すパスは何も指しません |
| レッグ間の整合 | 別々にアップロードした3つのレッグには整合の検査が要るが、1つのチェックアウトをzipにしたbundleは最初から整合しています |

`run-set`は、今は`_run_set_refusal`で両方の上書きを拒否しています。Issue [#2639](https://github.com/bajutsu-e2e/bajutsu/issues/2639)は、この拒否を
外すことを求めています。

アップロードしたbundle（[BE-0073](../BE-0073-serve-zip-bundle-upload/BE-0073-serve-zip-bundle-upload-ja.md)）は、すでにツリー全体を運びます。workerは、bundleをsha256で
取得できます（[BE-0243](../BE-0243-upload-bundle-durable-storage/BE-0243-upload-bundle-durable-storage-ja.md)）。欠けているのは、bundleをバインドしないまま、リクエスト単位で指定する方法です。

### 確かめられる結果

GitHub Actionsのworkflowが、`--config`なしで起動したmulti-orgのデプロイを対象にするとします。
workflowは、bundleとバイナリをアップロードします。続いて、`bundleArtifact`と`binaryArtifact`を
付けて`POST /api/run-set`を送ります。グループが実行され、各runのマニフェストにbundleのsha256が
記録されます。本項目の前は、同じリクエストが`open a config first`を返します。実行の後も、orgの
記憶された設定と、どのメンバーのバインディングも変わりません。アプリのソースを含まないconfigのディレクトリから`--no-app`で作っていれば、アプリのコードだけを変えた後の
コミットでは、新しいbundleをアップロードしません。そのsha256に対して、`exists`がすでに真を返すからです。

## 詳細設計

### 単位1 — 保存だけを行う`bundle`アーティファクト

`POST /api/artifacts/bundle`は、ほかのアーティファクトの種類と同じく、zipをそのまま本文として
受け取ります。orgは、ほかの種類と同じく`org_for`で求めます。`org_of`は、パイプラインについて
ユーザーの行を見つけられないからです。

この経路は、`POST /api/upload`がバインドの前に行う処理を、次のとおり再利用します。

| 処理 | 役割 |
|---|---|
| ストリーミング時のサイズ上限`MAX_UPLOAD_BYTES` | 受け取るzipの大きさを抑えます |
| `materialize_bundle` | orgごと、sha256ごとのキャッシュへ展開し、ツリーを検証します |
| `_locate_config_or_heal` | bundleの`bajutsu.config.yaml`を見つけます |
| `upload_store_key`へのオブジェクトストア書き込み | すべてのレプリカとworkerが同じキーで解決できるようにします |

この経路はそこで止まり、`state.bind_upload`と`remember_org_config_source`は呼びません。
レスポンスは、ほかの種類と同じ形の`{ok, kind, sha256, size}`です。

`GET /api/artifacts/exists`は、`kind=bundle`を受け付けます。これにより、パイプラインはストアに
すでにあるbundleのアップロードを省けます。この種類では、`upload_store_key`のオブジェクトと展開
キャッシュを調べます。

`POST /api/artifacts/bundle`は、`bajutsu/serve/gate.py`にあるmachine identityの許可リストに
加わります。[BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity-ja.md)が許可した3つの種類と並ぶ形です。存在の確認は、すでに許可リストにあります。
この経路は、3つの同類の経路と同じく、`bajutsu/serve/authz.py`の`_ADMIN_PATHS`にも加えます。加えないと、
viewerを含むサインイン済みのすべてのメンバーがbundleを保存できてしまいます。

### 単位2 — `run`と`run-set`の`bundleArtifact`

`bundleArtifact`を指定したリクエストは、保存されたbundleから、そのリクエスト限りの
`ConfigBinding`を組み立てます。bundleの解決は`restore_uploaded_config`と同じ順で、展開
キャッシュを先に、次にオブジェクトストアを見ます。最後のバインドだけを省きます。リクエストは、
`binding_for`の代わりにこのバインディングを使います。そのため、ジョブはターゲット、シナリオ、
ルーティングをbundleに対して解決します。

| 問い | 答え |
|---|---|
| bundleを指定できる呼び出し元 | dispatchできるすべての呼び出し元です。machine identityも含みます |
| sha256が指すbundle | 呼び出し元のorgの下に保存されたものです。別のorgが同じ内容をアップロードしていても、それには解決しません |
| 存在しないsha256 | 400を返し、ストアが答えられなければ503を返します。`artifact_presence`と同じ3状態の確認を、`upload_store_key`に対して行います |
| パスの閉じ込め | 各ターゲットのパスのフィールドを、bundleの中へ付け替えます（`Effective.rebased`、[BE-0051](../BE-0051-serve-hardening-for-hosting/BE-0051-serve-hardening-for-hosting-ja.md)） |
| コマンドの信頼 | ジョブは`uploaded`のconfigの取得元を持ち、workerはそのコマンドポリシーを適用します（[BE-0492](../BE-0492-worker-command-execution-policy/BE-0492-worker-command-execution-policy-ja.md)） |
| ジョブが運ぶもの | バインドしたアップロードと同じく、`Job.bundle`にbundleの`worker_ref`を入れます |
| org外のターゲット | `_target_forbidden`で拒否します。この関数と`ServeState.targets_for`は、`org`を呼び出し元のorgとしたリクエスト限りのバインディングを読みます。`binding_for`のままでは、どちらも空のフォールバックを読んでしまいます |

既存の2つの上書きは、bundleと次のように組み合わさります。

| `bundleArtifact`と併せるフィールド | 結果 |
|---|---|
| `binaryArtifact` | 受け付けます。バイナリは、[BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override-ja.md)がbundleごとにキー付けする上書き用のワークスペースの中で、bundleのツリーにあるターゲットの`appPath`へ置かれます |
| iOSかAndroidのターゲットで、`binaryArtifact`がなく、bundleの`appPath`にファイルもない | 拒否します（400）。ターゲットにインストールするものがないからです。アップロードしたbundleの中にこのファイルがあるかは、今は誰も確かめていないので、新しい検査になります。webのターゲットは何もインストールしないので、対象外です |
| `scenariosArtifact` | 拒否します（400）。bundleがすでにシナリオのツリーを持っており、取得元が2つあるとrunのプロベナンスが曖昧になります |

`run-set`では、リクエストがbundleも指定している場合に限り、`_run_set_refusal`は`binaryArtifact`を
拒否しなくなります。bundleがなければ、`run-set`は引き続き両方の上書きを拒否します。[BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch-ja.md)は、各上書きを
Device Farmのリクエストに対応付けられるまで、この拒否を残していました。その対応付けのために、workerを
変える必要はありません。workerは、すでにバッチのジョブに上書きのツリーを作ります。commit `4986e51b5`以降は、
上書きを持つジョブをグループのアップロードの共有からも外しています。

`run-set`のfan-outは、バインドしたアップロードと同じく、bundleのscenariosディレクトリを列挙します。
このとき、シナリオのscopeも、上のorgの検査と同じくリクエスト限りのバインディングを読みます。
bundleのsha256と`binaryArtifact`のsha256は、グループのリクエストダイジェスト（[BE-0484](../BE-0484-job-group-lease/BE-0484-job-group-lease-ja.md)）に含めます。
そのため、同じ`groupKey`を別のbundleや別のバイナリで再利用すると、409 Conflictを返します。各runのマニフェストは、プロベナンスにsha256を
記録します。`binaryArtifact`のダイジェストは、その隣に記録します。

### 単位3 — 再現可能なzipを書く`bajutsu bundle`コマンド

bundleのsha256は、`exists`が確認するキーです。そのため、中身が変わらない限り、zipも変わってはいけません。
チェックアウトをそのまま`zip`にすると、この条件を満たせません。zipは、エントリごとの更新日時、mode、
拡張フィールドを記録するからです。GitHub Actionsのチェックアウトは、すべてのファイルの更新日時を
チェックアウトした時刻にします。`git archive`は代わりにコミットの時刻を入れるので、コミットごとに
バイト列が変わります。

zipを書く仕組みの大半は、すでにあります。`build_package`は、ツリーをソートした順に走査し、
`is_package_excluded`を適用し、シンボリックリンクを飛ばします。`_store_config_dir`は、run-setの
bundleをこれで書き、configを決まった名前でルートに置いています。`build_package`に欠けているのは
再現性です。各ファイル自身の更新日時とmodeを記録してしまいます。

本単位は、`build_package`を再現可能にします。そのうえで、新しいコマンド
`bajutsu bundle <config> --out <zip>`をその上に作ります。コマンドは、次の規則でzipを書きます。

| 性質 | 規則 |
|---|---|
| エントリ | configのディレクトリを、パスの順にソートして走査し、書き込みます |
| 除くもの | シンボリックリンクと、`.git`、`.venv`、`.env`など`is_package_excluded`が除くパス |
| 日時 | すべてのエントリで1つの固定値。runのzipで`zip_tree`がすでに行っている方法（[BE-0060](../BE-0060-run-report-zip-export/BE-0060-run-report-zip-export-ja.md)） |
| mode | 0644。実行ビットが立ったファイルだけ0755 |
| 拡張フィールド | なし |
| 圧縮 | 固定のレベルのDeflate |
| config | `_locate_config_or_heal`が探す名前`bajutsu.config.yaml`で、元のファイル名にかかわらずbundleのルートに置きます |
| 外を指すパス | ターゲットのパスのフィールドがbundleの外を指すと、そのフィールドを示して失敗します。`_bundle_refusal`の閉じ込めの手順を再利用し、アップロード時と同じく元とは別のディレクトリを基準に閉じ込めます |

`--no-app`を付けると、各ターゲットの`appPath`を除きます。これにより、ビルドが変わってもbundleの
sha256は変わりません。アプリは、パイプラインが`binaryArtifact`で送ります。

副次的な効果として、`_store_config_dir`がrun-setのために書くbundleのダイジェストも安定します。
このダイジェストは`_app_digest`を通じて`_compat_key`に入ります。そのため、変わらないツリーに対する2つのfan-outは、
ジョブが同時に動いている間、アプリのアップロードを共有できます。

コマンドはzipのsha256を出力するので、パイプラインはアップロードの前に`exists`で確認できます。
コマンドはパイプラインのマシンで動き、サーバーとは通信しません。デバイスとAIは使いません。

### 単位4 — テストとドキュメント

高速なテストスイートで、ネットワークとデバイスを使わずに、次の接続点を確かめます。

| 確かめること | 内容 |
|---|---|
| 保存 | 保存したbundleが何もバインドせず、記憶された設定も書かないこと |
| 実行 | フォールバックのconfigがない状態で、bundleに対してrunとrun-setをdispatchできること |
| 拒否 | 存在しないダイジェスト、別のorgのダイジェスト、bundleと併せた`scenariosArtifact`、iOSかAndroidのターゲットでアプリのファイルも`binaryArtifact`もないbundleを拒否すること |
| bundleコマンド | 同じツリーなら、ファイルの日時や、実行ビット以外のmodeが違っても同じバイト列を書くこと。除くパスと、`--no-app`での各`appPath`を除くこと。configのディレクトリの外を指すパスで失敗すること |
| 権限 | アップロードの経路がviewerを拒否すること |
| ダイジェストとworker | リクエストダイジェストがbundleとバイナリで変わること。`binaryArtifact`を伴うbundleで、workerが正しいツリーを作ること |

ドキュメントには、フィールド、新しいアーティファクトの種類、コマンド、GitHub Actionsの例を加えます。
英語と日本語の両方で、次のページに加えます。

| ページ | 加える内容 |
|---|---|
| `docs/self-hosting.md` | CIからのdispatchの手引きと、GitHub Actionsの例 |
| `docs/devicefarm.md` | `run-set`のフィールド |
| `docs/architecture.md` | アーティファクトの種類と、リクエスト限りのバインディング |
| `docs/cli.md` | `bajutsu bundle`コマンド |

### 範囲外

| 本項目で扱わないこと | 今のままのこと |
|---|---|
| machine identityのデフォルトのconfig | `bundleArtifact`がなければ、machine identityは引き続きデプロイのフォールバックを読みます |
| シナリオの再帰的な列挙 | run-setは、どのシナリオストアとも同じく、ディレクトリ直下のシナリオだけをfan-outします |
| configだけの上書き | configを変えるパイプラインは、bundleをアップロードします |
| bundleなしの`run-set`での上書き | `run-set`は`binaryArtifact`と`scenariosArtifact`を引き続き拒否します |

`run-set`の上書きを求めるIssueが2つ開いています。Issue [#2639](https://github.com/bajutsu-e2e/bajutsu/issues/2639)は、両方のフィールドを求めています。
Issue [#2646](https://github.com/bajutsu-e2e/bajutsu/issues/2646)は、Gitを取得元とするconfigでの`scenariosArtifact`を求めています。CIにとっては、
`binaryArtifact`を伴うbundleがどちらの要求も満たします。本項目の実装をもって、2つのIssueを閉じます。

## 検討した代替案

| 代替案 | 採用しなかった理由 |
|---|---|
| machine identityに専用のバインディングslotを持たせる | slotでも、dispatchのたびにバインドが必要です。同じorgの2つのパイプラインが、バインドとdispatchの間で互いのslotを上書きします。[BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity-ja.md)は、`POST /api/compose`について同じ競合を指摘しています。 |
| machine identityにorgの記憶された設定を読ませる | 記憶された設定は、メンバーが最後にバインドしたものです。メンバーがブランチのconfigを試すと、CIが実行する内容が、CI側の変更なしに変わります。また、pull request自身のconfigはrunに届かないままです。 |
| `configArtifact`のレッグを加え、リクエストごとに3つを組み合わせる | 上書きはscenariosディレクトリにだけ置かれるため、その外のfixtureやcomponentはworkerに届きません。3つのレッグには整合の検査も必要ですが、1つのチェックアウトをzipにすれば不要です。 |
| `POST /api/upload`をmachine identityに開放する | この経路はbundleをバインドし、orgの記憶された設定も書き込みます。その書き込みこそ、本項目が避けたいメンバー側への影響です。 |
| 展開したツリーのダイジェストをbundleのキーにする | 同じツリーなら、どう作ったzipでも一致するようになります。代わりに、[BE-0243](../BE-0243-upload-bundle-durable-storage/BE-0243-upload-bundle-durable-storage-ja.md)が作った、zipのsha256が保存のキーでありworkerが取得するキーでもあるという前提が崩れます。そのキーを読むすべての箇所が変わります。 |
| 再現可能なzipの作り方を各パイプラインに任せる | 各パイプラインが、更新日時、mode、エントリの順序の規則を見つけ直すことになります。どれかを誤ったパイプラインは毎回新しいbundleをアップロードし、その理由を知る手がかりもありません。 |
| バイナリをbundleの中に必須とする | ビルドはコミットごとに変わりますが、configとシナリオはあまり変わりません。`binaryArtifact`を分ければbundleのsha256が安定し、bundleは一度、バイナリはビルドごとにアップロードすれば済みます。バイナリを含むbundleも、引き続き使えます。 |
| バインドされたconfigのまま、`run-set`で両方の上書きを受け付ける | 閉じたpull request [#2649](https://github.com/bajutsu-e2e/bajutsu/pull/2649)がこれを実装しました。Gitを取得元とするconfigでは、fan-outがリポジトリ全体を送るため、`scenariosArtifact`を拒否するしかありませんでした。また、multi-orgのデプロイではバインドされたconfigが空のままです。 |

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 単位1 — バインドせずに保存する`bundle`アーティファクトの種類、その`exists`の確認、
      アップロードの経路のmachine identityの許可リストへの追加。
- [x] 単位2 — `POST /api/run`と`POST /api/run-set`の`bundleArtifact`。リクエスト限りの
      バインディング、orgの検査、組み合わせの規則、リクエストダイジェスト。
- [x] 単位3 — 再現可能なzipを書く`bajutsu bundle`と、その`--no-app`。
- [x] 単位4 — 各接続点のテスト。`self-hosting`、`devicefarm`、`architecture`、`cli`の各ページの英日両方。

ログ：

- [#2667](https://github.com/bajutsu-e2e/bajutsu/pull/2667) — 単位 1〜4 を1つの変更で実装しました。`POST /api/artifacts/bundle` は bundle を
  バインドせずに保存し、`exists?kind=bundle` で保持を確かめられます。`run` と `run-set` の
  `bundleArtifact` は、`ServeState.pinned_binding` でリクエスト限りの binding を固定します。何も
  バインドしないまま、`binding_for` を読む箇所はすべて bundle を読みます。`build_package` を再現可能にし、
  その上に `bajutsu bundle` を作りました。設計とは、今のコードに合わせて次の4点が異なります。
  設計が `appPath` と呼ぶ config のフィールドは、[BE-0470](../BE-0470-subject-group-rename/BE-0470-subject-group-rename-ja.md) 以降 `subject.path` なので、メッセージと
  文書はその名前を使います。`--no-app` の名前は変えていません。アプリの確認はディレクトリも受け付けます。
  シミュレータの `.app` はディレクトリだからです。bundle の target は、バインドしたアップロードと同じく、
  すべて保存した org のものです（[BE-0375](../BE-0375-serve-org-lifecycle-management/BE-0375-serve-org-lifecycle-management-ja.md)）。org の境界は保存キーで、別の org のリクエストからは解決できません。
  `subject.build` を宣言した target の `run` は、worker がアプリをビルドするのでアプリの確認を省きます。
  `run-set` では確認を残します。デバイスクラウドの worker はビルドしないからです。

## 参考

- [BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity-ja.md) — machine identity、その許可リスト、後の項目に委ねたジョブ単位の参照。
- [BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override-ja.md) — 本項目の土台となる、ジョブ単位の`binaryArtifact`/`scenariosArtifact`の上書き。
- [BE-0073](../BE-0073-serve-zip-bundle-upload/BE-0073-serve-zip-bundle-upload-ja.md)と[BE-0243](../BE-0243-upload-bundle-durable-storage/BE-0243-upload-bundle-durable-storage-ja.md) — アップロードしたbundleと、そのsha256をキーとする永続的な保存。
- [BE-0268](../BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts-ja.md) — 代替案で比べた、3つのアーティファクトの組み合わせ。
- [BE-0393](../BE-0393-per-org-config-memory/BE-0393-per-org-config-memory-ja.md) — ログインごとのバインディングと、orgの記憶された設定。
- [BE-0492](../BE-0492-worker-command-execution-policy/BE-0492-worker-command-execution-policy-ja.md) — アップロードしたconfigに対するworkerのコマンドポリシー。
- [BE-0484](../BE-0484-job-group-lease/BE-0484-job-group-lease-ja.md) — グループ、`groupKey`、リクエストダイジェスト。
- [BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch-ja.md) — `run-set`の上書きを拒否のまま残した、Device Farmのworkerのdispatch。
- [`docs/ja/self-hosting.md`](../../docs/guides/self-hosting/server.md) — 本項目が拡張する、CIからのdispatchの手引き。
