[English](BE-0552-config-only-bind.md) · **日本語**

# BE-0552 — config だけを bind し、シナリオとバイナリは後から補う

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0552](BE-0552-config-only-bind-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0552") |
| 実装 PR | [#2720](https://github.com/bajutsu-e2e/bajutsu/pull/2720) |
| トピック | config の取得元 |
| 関連 | [BE-0268](../BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts-ja.md), [BE-0325](../BE-0325-compose-incremental-artifact-upload/BE-0325-compose-incremental-artifact-upload-ja.md), [BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override-ja.md), [BE-0510](../BE-0510-serve-run-import/BE-0510-serve-run-import-ja.md), [BE-0545](../BE-0545-serve-evidence-tab/BE-0545-serve-evidence-tab-ja.md) |
<!-- /BE-METADATA -->

## はじめに

本項目は、ホスト型の `bajutsu serve` に、設定（config）だけを bind できるようにします。config は target を定めます。シナリオとアプリバイナリは、それぞれの都合で後から届いてもかまいません。

現在のサーバーは、[BE-0268](../BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts-ja.md) の仕様どおり、config だけの合成を拒否します。
config が指す成果物をすべて渡さない限り、合成は `400` で失敗します。
シナリオディレクトリや `appPath` が、その成果物の例です。

本項目は、この拒否を bind の時点から run の時点へ移します。
bind 済みの config は不完全でもかまいません。
不完全なツリーに対する run は、開始前に拒否されます。この拒否は決定的です。

以下で繰り返し使う語を 3 つ定めます。**leg** は、合成を構成する 3 種の成果物（`config`、`scenarios`、`binary`）のそれぞれです。**合成**は、サーバーが 1 組の leg から組み立てるツリーです。**不足 leg** は、target の config が指していて、渡された成果物のどれも埋めていない leg です。

## 動機

チームは、config だけを先に確定できることがよくあります。運用者が組織の config を先に固定します。バイナリは CI ジョブが、自分の都合で後から生成します。シナリオは作成者が各自のブランチから push します。所有者の分担は [BE-0268](../BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts-ja.md) にも書かれています。

bind の手順は、この順序を無視します。config と同時に、シナリオとビルド済みバイナリを要求します。
チームに残る手段は、ダミーの成果物を作ることだけです。
ダミーを使うと、bind 済みのツリーが run の実際の動作を偽ります。

残りの leg を扱う仕組みは、実装済みの項目がすでに持っています。[BE-0325](../BE-0325-compose-incremental-artifact-upload/BE-0325-compose-incremental-artifact-upload-ja.md) の差分フローは、変わった leg だけをアップロードします。[BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override-ja.md) のジョブ単位 override は、1 回の run に固有のバイナリとシナリオを指定させます。どちらも完全な合成がすでにあることを前提にするので、最初の bind には役立ちません。

ここで「目的は証跡だけを置くサーバーだ」と考えるのは誤りです。取り込んだ run は、何も bind しなくても今すぐ動くからです。`POST /api/runs/import` は bind を参照しません（[BE-0510](../BE-0510-serve-run-import/BE-0510-serve-run-import-ja.md)）。Evidence タブも config なしで開きます（[BE-0545](../BE-0545-serve-evidence-tab/BE-0545-serve-evidence-tab-ja.md)）。起動フラグで切り替える viewer モードは、サーバーを 2 種類にするだけで、ここでは何も解決しません。

変更が届いたかどうかは、次の 3 点で観察できます。

- config の sha256 だけを渡した `POST /api/compose` の `200` 応答（従来は `400`）と、応答に並ぶ不足 leg の一覧
- 不足 leg を名指しして無効なままの、Replay タブの実行系の操作
- シナリオとバイナリを同じ config に合成すると有効になる、同じ操作（サーバーの再起動は不要）

変更は prime directive を守ります。run の経路に言語モデルの呼び出しは入りません。半端なツリーに対する run は引き続き開始を拒否されるので、拒否は決定的です。仕組みは config だけを読むので、アプリに依存しません。

## 詳細設計

作業は 4 つの単位に分かれ、互いに重なりません。bind、準備状況の報告、run のゲート、UI です。4 つの単位が連携する様子は、末尾の例で示します。

### config だけを bind する

`materialize_composition` は、config 単独の入力を受け付けます。
target がシナリオディレクトリを指し、シナリオ成果物が渡されていないとします。
このとき関数は、その leg を埋めないままにし、ディレクトリを作りません。バイナリと `appPath` の組も同様です。

現在の `_place_scenarios_and_binaries_and_check_coherence` は、この 2 か所で `CompositionError` を送出します。2 つの送出はなくなり、関数は従来どおりツリーを返します。
bind は準備状況の記録を保存しません。単位「不足分を報告する」が、不足 leg をリクエストのたびに config から導くからです。

パスの閉じ込め検査は変えません。
`validate_bundle_config` は、どの leg が届いたかにかかわらずサーバーを守ります。
合成ツリーの外へ出るパスは、引き続き失敗します。
渡された成果物が誤った場所に置かれる場合も、引き続きエラーです。エラーでなくなるのは、成果物が存在しない場合だけです。

合成 id は、leg 3 つ組のダイジェストのままです。存在しない leg は、空の文字列として連結されます。不足分を後から補うと、新しい合成が生まれます。以前の合成は、自分の run のために有効なまま残ります。

### 不足分を報告する

`POST /api/compose` の応答と `GET /api/compose/current` の本体に、`missing` のリストを加えます。
各要素は target と leg を示します（例：`{"target": "ios", "leg": "binary"}`）。
完全な合成は、空のリストを返します。

サーバーは、このリストをリクエストのたびに config から計算します。
そのため、保存された状態とずれません。
UI と run のゲートは、同じ情報源を読みます。

### 不足 leg に対する run を拒否する

ツリーを読むジョブ種別は 5 つあります。`run`、run set の fan-out（`POST /api/run-set`）、`record`、`crawl`、`triage` です。
各種別は、ディスパッチの前に、自分の target の不足 leg を確認します。
種別ごとに、読む leg だけを確認します。`triage` はシナリオだけを読むので、バイナリの不足で拒否されることはありません。

不足 leg が確認を通る場合は、次の 3 つです。

| 場合 | leg が通る理由 |
|---|---|
| bind 済みの合成がその leg を持つ | 不足がありません。 |
| リクエストがその leg のジョブ単位 override を持つ | ジョブが自前の成果物を持ち込みます（[BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override-ja.md)）。 |
| `subject.build` を宣言する target に対する、単発の `run`、`record`、`crawl` | worker がアプリをビルドするので、バイナリは要りません。 |

fan-out はビルドしないので、バイナリが不足していれば引き続き拒否されます。
現在の `subject.build` の免除は `run` だけに及びます。`allow_build=True` を渡すのは `start_run` だけだからです。
`record` と `crawl` へ広げるのは、既存の挙動の継承ではなく、本項目の決定です。

ゲートは、各ディスパッチの入口がリクエストの binding をすでに解決する位置に置きます。
`_named_bundle_app_refusal` の中には置きません。
その確認は名前付き bundle の経路だけで動き、対象は `run` と fan-out だけです。
bind 済みの合成に対するゲートを担えません。
名前付き bundle の経路は、アプリ確認を 1 つだけ保ち、新しいゲートは 2 つ目を加えません。

ほかの不足 leg に対しては、サーバーが `400` を返し、不足している leg を名指しします（例：「target `ios` にはバイナリ成果物が必要です」）。ジョブはキューに届きません。

override は、存在しないシナリオディレクトリや `appPath` をすでに作ります（`place_overrides`）。本単位は、config だけを持つ合成に対する両方の場合を、テストで固定します。

取り込みと Evidence タブは、シナリオとバイナリを読みません。したがってゲートはこれらに触れません。

### UI に状態を表示する

Compose & load パネルは、config のゾーンだけの送信を受け付けます。
bind の後は、不足している leg を、対応するドロップゾーンの隣に表示します。

Replay、Record、Crawl の各タブは、leg が不足している間、実行系の操作を無効のままにします。
無効な操作ごとに、理由とパネルへのリンクを添えます。Evidence タブは変更しません。

設定を完了するには、利用者がパネルを開き直し、不足している成果物をドロップします。この手順には、[BE-0325](../BE-0325-compose-incremental-artifact-upload/BE-0325-compose-incremental-artifact-upload-ja.md) の差分アップロードを使います。

### 4 つの単位をまたぐ例

運用者が、iOS プロジェクトの config を固定します。
リクエストは、config の sha256 だけを渡します。
応答は `200` で、`missing` のリストが 2 つの leg を名指しします。
`{"target": "ios", "leg": "scenarios"}` と `{"target": "ios", "leg": "binary"}` です。
応答のそのほかの項目は、従来の形のままです。

チームの一員が Replay タブで Run を押します。
操作は無効で、target `ios` にシナリオ成果物が必要だと表示します。
run を直接 `POST` しても、同じ文面の `400` が返ります。

後から、作成者がシナリオの zip を push し、CI がバイナリを push します。
各アップロードは `POST /api/artifacts/<kind>` を通り、パネルが 3 つの leg を合成します。
`missing` のリストは空になり、Run の操作が有効になります。
次の run は、合成したツリーに対して始まります。

## 検討した代替案

**起動フラグで切り替える viewer モード**

フラグは、すべての実行系機能を隠します。
サーバーが 2 種類になり、設定を完了するには別のフラグで再起動する必要があります。
採用した設計は、サーバーが持つものから同じ効果を導きます。

**bind は緩く通し、worker の中で run を失敗させる**

エラーが遅く、原因から遠い場所に現れます。
ジョブはキューで待ってから失敗します。
ディスパッチ前のゲートは、失敗をリクエストの場所に留めます。[BE-0268](../BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts-ja.md) が整合しない 3 つ組に対して意図したのも、この形です。

**整合性検査を通すためのダミー成果物**

空のシナリオ zip とスタブのバイナリなら、現在の検査を通ります。
しかし bind 済みのツリーは、実行できないバイナリを持つと主張します。
来歴の記録は、何も指さない sha256 を示します。不在をそのまま記録するほうが誠実です。

**Evidence タブでの run zip のアップロードゾーン**

run の取り込みは、現在も `scripts/upload_run.py` だけが担っています。
ブラウザのドロップゾーンは役に立ちます。
ただし扱うのは証跡の取り込みであり、config の bind ではありません。別の項目が担うべきです。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] config だけを bind する。
- [x] 不足分を報告する。
- [x] 不足 leg に対する run を拒否し、存在しないディレクトリへの override 配置をテストで固定する。
- [x] UI に状態を表示する。
- [x] ドキュメント：`docs/web-ui.md`、`docs/architecture.md`、およびそれぞれの `docs/ja/` ミラー。

ログ：

- [#2720](https://github.com/bajutsu-e2e/bajutsu/pull/2720) — 5 つの単位をすべて実装しました。config だけでも
  バインドできるようになり、`missing_legs` が不足している leg を、compose の応答、`/api/compose/current`、
  `/api/targets` で報告します。`run`、`run-set`、`record`、`crawl`、`triage` は、不足している leg を読む場合に
  キューへ入れる前に `400` で拒否し、Replay、Record、Crawl の操作部は理由を表示します。1 点だけ設計から
  変えました。`/api/compose/current` は admin 限定のため、`/api/targets` にも同じ報告を載せています。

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
  — 取り込んだ run の閲覧用の画面（実行操作なし）。
