[English](BE-0555-serve-web-ui-run-insights-settings.md) · **日本語**

# BE-0555 — Web UI の Run、Insights、Settings の画面を統合する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0555](BE-0555-serve-web-ui-run-insights-settings-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0555") |
| 実装 PR | [#2745](https://github.com/bajutsu-e2e/bajutsu/pull/2745) |
| トピック | オーサリング体験 |
<!-- /BE-METADATA -->

## はじめに

この項目は、`bajutsu serve` の Web UI の上部タブを、11個から5個に減らします。5個とは、Evidence、Run、Author、Insights、Trash です。それ以外はすべて、ヘッダの設定の入口に収めます。Run 画面は、シナリオと、ターゲットが必要とするときはバイナリを受け取って、実行を始めます。Insights 画面は、5つの分析タブを1つにまとめます。Settings 画面は、利用者がめったに触らない設定を集めます。

この項目は、デザインシステムの項目の上に作り、証跡ライブラリの項目の後に続きます。ここにある画面はすべて、共有の部品を使います。Evidence 画面は証跡ライブラリの項目の対象で、この項目には含めません。

## 動機

今のナビゲーションは、Record、Replay、Crawl、Author、Stats、Flaky、Usage、Coverage、Comparison、Trash、Evidence を同列に並べます。そのうち3つ（Record、Replay、Crawl）は、作業を始めて見守る画面です。5つ（Stats、Flaky、Usage、Coverage、Comparison）は、履歴を読んで数値を計算する画面です。さらに、Open config、Settings、テーマエディタがヘッダに並びます。データベースを使う配備の admin には、12個目のタブとして Orgs も並びます。利用者には、毎日使う画面とまれに使う画面の区別がつきません。

シナリオを実行するまでの手間も多すぎます。利用者は、config のダイアログを開いて config をバインドし、そこで成果物を組み合わせます。その後で初めて、Run のフォームでシナリオを選べます。利用者が実際に手にしている入力は、シナリオと、ターゲットが必要とするときのバイナリです。フォームは、この2つを直接求めません。

この項目が実現したかどうかは、3つの観察で確かめられます。

| 観察 | 確かめ方 |
|---|---|
| ナビゲーションが短くなる | ヘッダに、5つのタブと1つの設定の入口だけが並ぶ。 |
| 実行の入口が短くなる | シナリオ（ターゲットが必要とするときはバイナリも）を Run 画面にドロップすれば、config のダイアログを開かずに実行を始められる。 |
| 分析が1か所に集まる | 5つの分析ビューが1つの Insights 画面から開き、`/stats` のような既存の単独ページも同じアドレスで動き続ける。 |

## 詳細設計

### Run

Run 画面には、フォームが1つあります。入力は次のとおりです。

| 入力 | 動作 |
|---|---|
| シナリオのドロップ欄 | `.yaml` ファイル、またはシナリオツリーの `.zip` を、フォームにドロップする。 |
| シナリオの選択 | バインドした config のシナリオの一覧。Author で保存したシナリオ、`--config demos/...` のローカル利用、web ターゲットが動き続ける。 |
| バイナリ | 省略できる。admin が、圧縮した `.app`、`.ipa`、`.apk` をドロップする。editor は、org がすでに保存しているバイナリを指定する。バイナリを使わない web ターゲットでは、この欄を隠す。 |
| ターゲットとデバイス | ターゲット、デバイスまたはシミュレーター、ヘッド付きの指定。現在と同じ。 |
| Workers と fan-out | Workers の数と **Fan out to workers**。現在と同じ。 |

フォームは、前回のバイナリを覚えません。各ファイルの置き場所を決める config は、今までどおり Settings でバインドしたものです。バインドは admin の操作のままなので、事前に config をバインドしておく必要があります。run は、[BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override-ja.md) のジョブ単位のオーバーライドでドロップしたファイルを送ります。editor がすでに使っている経路なので、run が config をバインドし直すことはありません。

fan-out、Device Farm への配置、Workers の数、シミュレーターの選択、ジョブごとのログ表示、**Stop all** は、すべて現在の動作を保ちます。サーバーは、ターゲットのプラットフォームを担当できるワーカーへ、各ジョブを振り分けます。モードの切り替えで、フォームを Run、Record、Crawl の間で切り替えます。3つの開始が1つの画面に集まります。進行と結果はログのペインに出て、終わった run は **Open in Evidence** のリンクから、証跡ライブラリに開きます。

**Compose from artifacts** は、config をバインドする操作なので、Settings の Config に残します。各 run の `manifest.json` は、各入力の sha256 を、今と同じく記録し続けます。

### 実行の権限

ロールは、admin、editor、viewer のままで、この項目はどのロールの制限も変えません。admin と editor が実行でき、viewer はできません。バイナリとシナリオの成果物のアップロードは、admin のままです。[BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override-ja.md) は、別の根拠でジョブ単位のオーバーライドを editor に置いています。オーバーライドは1つのジョブのために選ぶだけで、共有の記録を書きません。アップロードは、org の今後のすべての run が提供するものを向け直します。

Run のフォームは、これらの制限に従います。admin のロールを持つ利用者は、新しいバイナリをフォームにドロップします。editor のロールを持つ利用者は、org がすでに保存しているバイナリを指定し、オーバーライドはその sha256 を受け取ります。シナリオの `.zip` は `POST /api/scenarios/upload` を通り、単独の `.yaml` は `POST /api/scenario` を通ります。どちらも、現在 editor のルートです。

editor にバイナリのアップロードを許すと、ワーカーに任意のコードを実行させられる人が広がります。ワーカーは org で絞られていません。複数 org の配備では、ある org のバイトが、他のテナントと並んで動きます。この変更には、信頼とテナント分離についての独自の論証が必要です。そのため、別の提案がこれを扱います。

### Insights

Insights は、5つの節を持つ1つの画面です。節は、Stats、Flaky、Coverage、Comparison、Usage です。5つのタブを、節の切り替えに置き換えます。Comparison は、バインドした config が複数のターゲットを宣言している場合に限り、今までどおり表示します。どの節の行も、その行の元の run に絞った証跡ライブラリを開きます。

単独のページ `GET /stats`、`/flakiness`、`/usage`、`/coverage` は、リンクを共有するために残します。Insights 画面と各ページは、同じコードから描画します。実装が2つになることはありません。

### Settings

Settings には、次の項目を置きます。

| 項目 | 内容 |
|---|---|
| Config | Git、アップロードしたバンドル、サーバーのファイルブラウザからの Open config。Compose from artifacts。バインドした config の表示。 |
| AI | プロバイダ、モデル、推論の強さ、出力言語。 |
| Secrets | バインドした config が宣言するシークレットの、書き込み専用の欄。 |
| Server | 配備のモード、バックエンド、ディレクトリ、同時実行の上限、実行中の Bajutsu のバージョン。 |
| Orgs | データベースを使う配備で、admin が使う org のメンバー管理。 |
| Theme | テーマの選択と、保存、アップロード、エクスポート、インポートを持つテーマエディタ。 |

どの項目も、現在の動作を保ちます。バージョンの行は、Server の項目にすでにあります。この項目は、バージョン表示を新たに足しません。

### Author と Trash

Author と Trash は、共有の部品へ移り、機能は変えません。Author には、入口を1つ足します。証跡ライブラリから、失敗したステップでシナリオを開けます。

### レイアウト

すべての画面は、既存のタイル分割の上で動きます。ドラッグ、入れ替え、配置の保存は変えません。狭いウィンドウでは、1列の積み重ねを保ちます。

### 基本原則

この項目が変えるのは、画面だけです。どのロールの制限も動かしません。`run` に大規模言語モデル（Large Language Model、LLM）の呼び出しは加わりません。判定には触れず、アプリごとの設定も増やしません。Record と Crawl は、現在と同じく、設定された AI プロバイダを使います。

## 検討した代替案

| 代替案 | 採らない理由 |
|---|---|
| 11個のタブを残し、見た目だけ変える | 毎日使う画面とまれに使う画面の区別が、依然としてつかない。 |
| 単独の Insights ページを廃止する | `/stats` などへの共有リンクが切れる。 |
| 実行のたびに config を求める | 3つの入力を扱うことになり、そのうち2つは利用者自身のファイルである。 |
| viewer にも実行を許す | viewer は読むためのロールで、実行はワーカーでコードを動かす。 |

## 進捗

> 作業の進行に合わせて更新します。チェックリストは、*詳細設計* の MECE な作業分解を写したものです
> （作業の単位ごとに1つの項目）。ログは、何がいつ変わったかを古い順に記録し、PR へリンクします。

- [x] Run 画面：シナリオのドロップ欄とバインドした config のシナリオの選択、省略できるバイナリのドロップ欄（web ターゲットでは隠す）、ターゲットとデバイス、Workers、fan-out。
- [x] Record、Crawl、Run を、モードの切り替えを持つ1つのフォームにし、**Open in Evidence** のリンクを置く。
- [x] ドロップしたファイルを [BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override-ja.md) のオーバーライドで送り、各 run の `manifest.json` が各入力の sha256 を記録し続ける。
- [x] editor が、org がすでに保存しているバイナリを指定できるようにし、バイナリのアップロードは admin のままにする。
- [x] 5つの節を持つ Insights 画面。単独ページとコードを共有する。
- [x] 6つの項目を持つ Settings 画面。
- [x] Author と Trash を共有の部品へ移し、証跡ライブラリからの Author の入口を加える。
- [x] ヘッダを、5つのタブと1つの設定の入口に減らす。
- [x] テスト：各画面とロールの制限の `demos/serve-ui/` シナリオ。
- [x] ドキュメント：`docs/web-ui.md`、`docs/cli.md` と、`docs/ja/` の対訳。

ログ：

- [#2745](https://github.com/bajutsu-e2e/bajutsu/pull/2745) — すべての単位を1つの変更で実装しました。ヘッダは5つのタブと Settings ボタンになりました。Run は、Run、Record、Crawl をモードの切り替えにまとめ、ドロップしたシナリオと、[BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override-ja.md) のオーバーライドで送る省略可能なバイナリを受け取ります。Insights は5つの分析画面を統合し、Settings は6つの項目（と Design の参照）を持ちます。editor が保存済みのバイナリを指定できるよう、`GET /api/artifacts/binaries` を editor の層に加えました。設計の文章と異なる点は次の3つです。

| 設計の文章 | 実装したもの |
|---|---|
| 5つの分析タブを1画面の節にし、行から Evidence を開く。 | Stats、Flaky、Comparison の行は、すでに Evidence を開いており、そのままです。Coverage と Usage は多数の run を集計するので、行ごとの run の集合がありません。 |
| 証跡ライブラリからの Author の入口を加える。 | [BE-0554](../BE-0554-serve-web-ui-evidence-library/BE-0554-serve-web-ui-evidence-library-ja.md) で **Open in Author** として出荷済みです。この変更では動作を保つだけです。 |
| Author と Trash を共有の部品へ移す。 | Trash のボタンは共有のボタン部品にしました。Author は、部品のカタログがまだ覆っていないため、既存のマークアップのままです。 |

## 参考

- [BE-0268](../BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts-ja.md)：この項目が admin の制限を変えない、成果物のアップロード。
- [BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override-ja.md)：ドロップしたファイルを運ぶ、ジョブ単位のオーバーライド。
- [BE-0325](../BE-0325-compose-incremental-artifact-upload/BE-0325-compose-incremental-artifact-upload-ja.md)：成果物の差分アップロード。
- [BE-0263](../BE-0263-serve-author-tiling-layout/BE-0263-serve-author-tiling-layout-ja.md)：すべての画面が保つタイル分割。
- [BE-0195](../BE-0195-ai-usage-cost-dashboard/BE-0195-ai-usage-cost-dashboard-ja.md)：Insights の1節になる利用状況のサマリー。
- [BE-0191](../BE-0191-pluggable-theme-system-serve-ui/BE-0191-pluggable-theme-system-serve-ui-ja.md)：エディタが Settings に移るテーマ機構。
- [`docs/ja/web-ui.md`](../../docs/guides/web-ui.md)：Web インタフェースの現在のタブ。
