[English](BE-XXXX-config-only-bind.md) · **日本語**

# BE-XXXX — config だけを bind し、シナリオとバイナリは後から補う

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-XXXX](BE-XXXX-config-only-bind-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **承認済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| トピック | config の取得元 |
| 関連 | [BE-0268](../BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts-ja.md), [BE-0325](../BE-0325-compose-incremental-artifact-upload/BE-0325-compose-incremental-artifact-upload-ja.md), [BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override-ja.md), [BE-0510](../BE-0510-serve-run-import/BE-0510-serve-run-import-ja.md), [BE-0545](../BE-0545-serve-evidence-tab/BE-0545-serve-evidence-tab-ja.md) |
<!-- /BE-METADATA -->

## はじめに

本項目は、ホスト型の `bajutsu serve` に、設定（config）だけを bind できるようにします。config は target を定めます。シナリオとアプリバイナリは、それぞれの都合で後から届いてもかまいません。

現在のサーバーは、[BE-0268](../BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts-ja.md) の仕様どおり、config だけの合成を拒否します。target はシナリオディレクトリや `appPath` を指すことがあります。その config の合成は、config が指す成果物をすべて渡さない限り `400` で失敗します。

本項目は、この拒否を bind の時点から run の時点へ移します。bind 済みの config は不完全でもかまいません。不完全なツリーに対する run は、開始前に拒否されます。

## 動機

チームは、config だけを先に確定できることがよくあります。運用者が組織の config を先に固定します。バイナリは CI ジョブが後から、自分の都合で生成します。シナリオは作成者が各自のブランチから push します。所有者の分担は BE-0268 にも書かれています。

bind の手順は、この順序を無視します。config と同時に、シナリオとビルド済みバイナリを要求します。チームに残る手段は、ダミーの成果物を作ることだけです。ダミーを使うと、bind 済みのツリーが run の実際の動作を偽ります。

残りの leg を扱う仕組みは、実装済みの項目がすでに持っています。[BE-0325](../BE-0325-compose-incremental-artifact-upload/BE-0325-compose-incremental-artifact-upload-ja.md) の差分フローは、変わった leg だけをアップロードします。[BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override-ja.md) のジョブ単位 override は、1 回の run に固有のバイナリとシナリオを指定させます。どちらも完全な合成がすでにあることを前提にするので、最初の bind には役立ちません。

ここで「目的は証跡だけを置くサーバーだ」と考えるのは誤りです。取り込んだ run は、何も bind しなくても今すぐ動くからです。`POST /api/runs/import` は bind を参照しません（[BE-0510](../BE-0510-serve-run-import/BE-0510-serve-run-import-ja.md)）。Evidence タブも config なしで開きます（[BE-0545](../BE-0545-serve-evidence-tab/BE-0545-serve-evidence-tab-ja.md)）。起動フラグで切り替える viewer モードは、サーバーを 2 種類にするだけで、ここでは何も解決しません。

変更が届いたかどうかは、次の 3 点で観察できます。

- config の sha だけを渡した `POST /api/compose` の `200` 応答（従来は `400`）と、応答に並ぶ不足 leg の一覧
- 不足 leg を名指しして無効なままの、Replay タブの実行系の操作
- シナリオとバイナリを同じ config に合成すると有効になる、同じ操作（サーバーの再起動は不要）

変更は prime directive を守ります。run の経路に言語モデルの呼び出しは入りません。半端なツリーに対する run は引き続き開始を拒否されるので、拒否は決定的です。仕組みは config だけを読むので、アプリに依存しません。

## 詳細設計

作業は 4 つの単位に分かれ、互いに重なりません。bind、準備状況の報告、run のゲート、UI です。

### config だけを bind する

`materialize_composition` は、config 単独の入力を受け付けます。target がシナリオディレクトリを指し、シナリオ成果物が渡されていないときは、その leg を不足として記録し、ディレクトリを作りません。バイナリと `appPath` の組も同様です。現在の `_place_scenarios_and_binaries_and_check_coherence` は、この 2 か所で `CompositionError` を送出します。この 2 つの送出を、記録に置き換えます。

パスの閉じ込め検査は変えません。`validate_bundle_config` は、どの leg が届いたかにかかわらずサーバーを守る検査なので、合成ツリーの外へ出るパスを引き続き拒否します。渡された成果物が誤った場所に置かれる場合も、引き続きエラーです。エラーでなくなるのは、成果物が存在しない場合だけです。

合成 id は、3 つ組のダイジェストのままです。存在しない leg は空の区間として数えます。不足分を後から補うと、新しい合成が生まれ、以前の合成は自分の run のために有効なまま残ります。

### 不足分を報告する

`POST /api/compose` の応答と `GET /api/compose/current` の本体に、`missing` のリストを加えます。各要素は target と leg を示します（例：`{"target": "ios", "leg": "binary"}`）。完全な合成は空のリストを返します。この値はリクエストのたびに config から導出するので、保存された状態とずれません。

### 不足 leg に対する run を拒否する

ツリーを読むすべてのジョブ種別（`run`、`record`、`crawl`、`triage`）は、ディスパッチの前に、target の不足 leg を確認します。bind 済みの合成がその leg を持つか、リクエストがその leg のジョブ単位 override（[BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override-ja.md)）を持つなら、確認を通ります。そうでなければ、サーバーは `400` を返し、不足している leg を名指しします（例：「target `ios` にはバイナリ成果物が必要です」）。ジョブはキューに届きません。

さらに 2 つの場合が確認を通ります。`subject.build` を宣言する target では、worker 上でアプリをビルドするジョブはバイナリなしで通ります。fan-out はビルドしないので、バイナリが不足していれば引き続き拒否されます。この判断は、既存の `_named_bundle_app_refusal` が `allow_build` で下しているものと同じです。

ジョブ種別ごとに、読む leg だけを確認します。`triage` はシナリオだけを読むので、バイナリの不足で拒否されることはありません。

ゲートは、既存の `_named_bundle_app_refusal` の確認を拡張します。その確認の隣に、2 つ目のアプリ確認は加えません。

override は、存在しないシナリオディレクトリや `appPath` をすでに作ります（`place_overrides`）。この単位は、config だけを持つ合成に対する両方の場合を、テストで固定します。

取り込みと Evidence タブは、シナリオとバイナリを読みません。したがってゲートはこれらに触れません。

### UI に状態を表示する

Compose & load パネルは、config のゾーンだけの送信を受け付けます。bind の後は、不足している leg を、対応するドロップゾーンの隣に表示します。Replay、Record、Crawl の各タブは、leg が不足している間は実行系の操作を無効にし、無効な操作ごとに理由とパネルへのリンクを添えます。Evidence タブは変更しません。パネルを開き直して不足分をドロップする手順には、[BE-0325](../BE-0325-compose-incremental-artifact-upload/BE-0325-compose-incremental-artifact-upload-ja.md) の差分アップロードを使います。

## 検討した代替案

**起動フラグで切り替える専用の viewer モード**：フラグはすべての実行系機能を隠します。サーバーが 2 種類になり、設定を完了するには別のフラグで再起動する必要があります。採用した設計は、サーバーが持つものから同じ効果を導くので、2 種類目を作りません。

**bind は緩く通し、worker の中で run を失敗させる**：エラーが遅く、原因から遠い場所に現れます。ジョブがキューで待ったあとに失敗します。ディスパッチ前のゲートは、失敗をリクエストの場所に留めます。[BE-0268](../BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts-ja.md) が整合しない 3 つ組に対して意図したのも、この形です。

**整合性検査を通すためのダミー成果物**：空のシナリオ zip とスタブのバイナリなら、現在の検査を通ります。しかし bind 済みのツリーは、実行できないバイナリを持つと主張し、来歴の記録は何も指さない sha を示します。不在をそのまま記録するほうが誠実です。

**Evidence タブでの run zip のアップロードゾーン**：run の取り込みは、現在も `scripts/upload_run.py` だけが担っています。ブラウザのドロップゾーンは役に立ちますが、扱うのは証跡の取り込みであり、config の bind ではありません。別の項目が担うべきです。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [ ] config だけを bind する。
- [ ] 不足分を報告する。
- [ ] 不足 leg に対する run を拒否し、存在しないディレクトリへの override 配置をテストで固定する。
- [ ] UI に状態を表示する。
- [ ] ドキュメント：`docs/web-ui.md`、`docs/architecture.md`、およびそれぞれの `docs/ja/` ミラー。

## 参考

- [BE-0268 — 3 種の成果物を個別にアップロードし run ごとに合成する](../BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts-ja.md)
  — 本項目が bind 時点で緩める、合成と整合性検査。
- [BE-0325 — 変わった leg だけをアップロードし、アクティブな合成を引き継ぐ](../BE-0325-compose-incremental-artifact-upload/BE-0325-compose-incremental-artifact-upload-ja.md)
  — 部分的な合成を完成させる手順。
- [BE-0431 — アクティブな設定バインディングとは独立した、ジョブ単位のアーティファクト上書き](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override-ja.md)
  — 1 回の run が不足 leg を補う方法。
- [BE-0510 — 完了したローカルの run を serve に取り込み、そのリンクを返す](../BE-0510-serve-run-import/BE-0510-serve-run-import-ja.md)
  — 部分的な合成でも動く証跡の取り込み。
- [BE-0545 — 過去の run を閲覧する Evidence タブを serve に追加](../BE-0545-serve-evidence-tab/BE-0545-serve-evidence-tab-ja.md)
  — 取り込んだ run の読み取り専用ビュー。
