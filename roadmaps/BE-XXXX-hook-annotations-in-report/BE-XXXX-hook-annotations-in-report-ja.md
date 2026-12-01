[English](BE-XXXX-hook-annotations-in-report.md) · **日本語**

# BE-XXXX — 外部ツールの所見を、合否に影響しない注釈として run に添付する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-XXXX](BE-XXXX-hook-annotations-in-report-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **承認済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| トピック | Verification & coverage |
| 関連 | [BE-0040](../BE-0040-ai-assertions/BE-0040-ai-assertions-ja.md), [BE-0099](../BE-0099-webhook-run-notifications/BE-0099-webhook-run-notifications-ja.md), [BE-0196](../BE-0196-ai-usage-cost-ledger/BE-0196-ai-usage-cost-ledger-ja.md), [BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary-ja.md), [BE-0392](../BE-0392-scenario-before-after-hooks/BE-0392-scenario-before-after-hooks-ja.md), [BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure-ja.md), [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md), [BE-0492](../BE-0492-worker-command-execution-policy/BE-0492-worker-command-execution-policy-ja.md), [BE-0501](../BE-0501-scenario-command-hooks/BE-0501-scenario-command-hooks-ja.md) |
<!-- /BE-METADATA -->

## はじめに

run の合否は、決定的な assertion だけで決まります。一方で、チームは合否の外でもレビューします。アクセシビリティの検査ツール、スクリーンショットの知覚的な差分の確認、人によるレビュー、レイアウトが崩れていないかを判断する生成 AI などです。

本項目では、`afterScenario` または `afterRun` のフックが、こうした所見を注釈ファイルとして書き出せるようにします。Bajutsu はファイルを検証してマスクし、run のディレクトリに保存します。そのうえで、`report.html` と `serve` に「合否には影響しない」と明示した欄として表示します。

注釈は、manifest の `ok`、終了コード、JUnit と Common Test Report Format (CTRF) の結果を一切変えません。Bajutsu 自身はモデルを呼ばず、合否を決めるときに注釈を読みません。フックが書いたファイルを解析するだけなので、prime directive 1（AI は判定しない）は構造として守られます。

## 動機

決定的な assertion では書きにくい品質があります。文章が自然に読めるか、フッターが本文に重なっていないか、アクセシビリティの検査ツールが何を指摘するか、といったものです。チームはこうした品質を、Bajutsu が実行しないツールでレビューしています。

現状では、これらの所見は run とは別の場所に置かれます。読み手は、所見の対象となる run、シナリオ、スクリーンショットを、探さなければ知ることができません。

フックは `BAJUTSU_RUN_DIR` を通して run のディレクトリを知っているので、証跡の隣にファイルを置くことはできます。しかし Bajutsu はそのファイルを読まず、どのレポートにも表示しません。

所見を合否に入れることはできません。[BE-0040](../BE-0040-ai-assertions/BE-0040-ai-assertions-ja.md) が Deferred のままなのは、モデルが合否を決めると結果が再現できなくなるからです。本項目は逆の道を採ります。Bajutsu は所見を表示するだけで、判定はしません。

**出荷後に確かめられること。** フックが、スクリーンショットへのリンクを付けた `concern` の注釈を書きます。すると、`report.html` のそのシナリオの欄に、スクリーンショットと並んで注釈が表示されます。run の合否は、注釈を書かなかった run と同じままです。同じとは、manifest の `ok` と各シナリオの status、終了コード、JUnit と CTRF の各テストの status を指します。所要時間のフィールドと run id は正規化して比べます。

## 詳細設計

設計は 5 つの単位から成ります。各単位は 1 つの関心事だけを担い、互いに重なりません。

### 1. 経路：フックが書き込む場所

`afterScenario` と `afterRun` の各エントリに、新しい環境変数 `BAJUTSU_ANNOTATIONS_DIR` を渡します。`BAJUTSU_OUTPUT` が空の新しいファイルを指すのと同じように、空の新しいディレクトリを指します。フックはそこに、上限の個数まで `<名前>.json` を書けます。

スコープはフェーズが決めます。`afterScenario` のエントリが書いたファイルはそのシナリオに属し、`afterRun` のエントリが書いたファイルは run に属します。ファイルの内容から別のスコープを名乗ることはできません。

ディレクトリは `sandbox` の下でも使えます。[BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md) は、`sandbox` で `BAJUTSU_RUN_DIR` を未設定にし、raw の `out/` 領域を書き込み可能でマウントします。注釈のディレクトリはこの `out/` 領域の下に作ります。Bajutsu は `BAJUTSU_ANNOTATIONS_DIR` を、コンテナ内でのパスに書き換えます。`BAJUTSU_OUTPUT` のファイルと同じく、Bajutsu はこのディレクトリをコンテナのユーザーに引き渡します（`grant_container_access`）。そのため、ワーカーが root のときに `nobody` で動くコンテナからも書き込めます。

**`sandbox` で証跡を読めるかは、ワーカーが決めます。** [BE-0492](../BE-0492-worker-command-execution-policy/BE-0492-worker-command-execution-policy-ja.md) の `sandbox` モードは、信頼しない config のコマンドをホストから隔離します。一方、run の証跡には、Bajutsu がマスクせずに書き出すスクリーンショット、動画、アーカイブが含まれます。コンテナは外向きの通信もできます。そのため、run のディレクトリを読めるコマンドは、証跡を外部へ送れます。この理由から、config の側ではマウントを有効にできません。`worker.yaml` に、config の提供元（`uploaded`、`remote`、`operator`）を並べる任意の一覧 `sandboxEvidence` を追加します。デフォルトは空です。

一覧にある提供元には、run のディレクトリを読み取り専用でマウントします。マウントするのはターゲットのコンテナを起動するときで、コンテナは run の終わりまで使います。Bajutsu は先に、run のディレクトリを所有者のみの権限で作成します（`prepare_run_dir`）。bind mount の元が存在しないと、Docker が root の所有で作成してしまうからです。`BAJUTSU_RUN_DIR` をコンテナ内のパスに設定するのは、`afterScenario` と `afterRun` のエントリだけです。読み取り専用なので、コンテナから証跡を書き換えることはできません。ただし、コンテナが実行するすべてのエントリは、フェーズを問わずマウントを読めます。この変数は after フェーズのエントリに場所を伝えるもので、アクセスを制限するものではありません。

次の 2 つの場合はマウントしません。

- ジョブの提供元が一覧にない場合
- ワーカーが root で動く場合（`nobody` のコンテナは、所有者のみが読める run のディレクトリを読めません）

どちらの場合も、Bajutsu は `BAJUTSU_RUN_DIR` と `BAJUTSU_SCENARIO_DIR` を渡さずに警告を出します。フックは注釈を書けますが、証跡は読めません。

**シナリオの証跡ディレクトリ。** `afterScenario` のエントリには `BAJUTSU_SCENARIO_DIR` も渡します。run のディレクトリ内にあるそのシナリオのディレクトリで、`sandbox` の下ではコンテナ内のパスです。

`beforeRun` と `beforeScenario` のエントリには、この変数を渡しません。レビューすべき証跡がまだないからです。

フックが run の artifact の書き込み口を持たない run（`repl`）では、注釈を保存する場所がないので `BAJUTSU_ANNOTATIONS_DIR` を渡しません。3 の取り込みは、この書き込み口だけを通して書き出します。

### 2. スキーマ

1 つのファイルは 1 つの JSON オブジェクトです。Bajutsu はスキーマで検証し、それ以上のことは求めません。

```json
{
  "source": "layout-review",
  "items": [
    {
      "id": "layout_intact",
      "status": "concern",
      "note": "フッターが本文に重なっています。",
      "evidence": ["after.png"]
    }
  ]
}
```

| フィールド | 規則 |
|---|---|
| `source` | ツールまたはレビュアーを表す短い文字列。ラベルとして表示し、`note` と同じく、テキストでも属性でもエスケープします。 |
| `items[].id` | 短い識別子。ファイル内で一意で、表示時には同じようにエスケープします。 |
| `items[].status` | `ok`、`concern`、`info`、`error` のいずれか。`error` は、アプリではなくレビューするツールが失敗したことを示します。 |
| `items[].note` | プレーンテキスト。表示時にエスケープし、マークアップとしては描画しません。 |
| `items[].evidence` | run のディレクトリ内のパス（省略可）。基点は、`afterScenario` のエントリではシナリオのディレクトリ、`afterRun` のエントリでは run のディレクトリです。run のディレクトリの外に解決されるパスや、通常ファイルを指さないパスは、警告を出して除外します。描画するパスの文字列も、同じようにエスケープします。 |

状態の語に `pass` と `fail` を使わないのは意図的です。合否の隣に `fail` があると、合否として読まれます。本項目が防ぎたいのは、この誤読です。ファイルの大きさ、エントリごとのファイル数、項目数、note の長さには上限を設けます。Bajutsu はファイルを名前の順に読み、ファイル数の上限を超えたファイルは、ほかの拒否と同じく読み飛ばしたファイルとして記録します。

### 3. 取り込みと保存

エントリが終わると、Bajutsu はディレクトリを読み、ファイルを 1 つずつ検証します。ファイルは、[BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md) が raw のログを開くのと同じ方法で開きます。シンボリックリンクを含め、通常ファイル以外は拒否します。`<名前>` は安全な単一のパスセグメントだけを受け付け、サブディレクトリは無視します。`skipped.json` は予約名なので拒否します。拒否したファイルは、スキップしたファイルとして記録します。

書き出すのは、解析して検証したオブジェクトです。ファイルの生のテキストは書きません。書き出しには、[BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary-ja.md) が定める artifact の書き込み口の、構造化 JSON 書き込み（`write_json`）を使います。書き込み口は、note に含まれる束縛済みの秘密値をマスクします。その後、raw 領域からそのエントリの注釈ディレクトリを削除します。

書き出し先は、run のディレクトリ内の次のどちらかです。

- run 単位のエントリ：`annotations/run/<owner>/<entry>/`
- シナリオ単位のエントリ：`annotations/[<pass>/]scenario/<NN-slug>/<owner>/<entry>/`

| 要素 | 意味 |
|---|---|
| `<pass>` | matrix の run の 1 回分。`--browsers` では engine、`runsOn` の matrix（[BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure-ja.md)）では `run-NN`。付くのはシナリオ単位のエントリだけで、matrix でない run では省きます。 |
| `<NN-slug>` | シナリオの証跡 id。 |
| `<owner>` | エントリのターゲット。シナリオ自身の一覧（[BE-0501](../BE-0501-scenario-command-hooks/BE-0501-scenario-command-hooks-ja.md)）では、固定の名前 `_scenario`。 |
| `<entry>` | エントリの名前（コンポーネントのエントリでは `<alias>.<name>`）。名前がなければ、一覧内の位置。 |

現状では、フックのコンテキストに pass が渡るのは `--browsers` の場合だけです。本項目では、`runsOn` の matrix でも `run-NN` を渡します。これにより、エントリ、owner、pass のどれが違っても、上書きは起きません。

検証に失敗したファイルは、run を失敗させません。Bajutsu はそのファイルを読み飛ばして警告を出します。ファイル名と理由は、受け付けた注釈の隣にある、そのエントリ自身の `skipped.json` に残します。これにより、レポートは何を除外したかを示せます。フックの記録は `manifest.json` に入るので、この一覧はフックの記録には入れません。

取り込みはファイルだけで決まる関数です。オフラインの `bajutsu report <run>` による再描画も、保存済みの `annotations/` を読んで同じ欄を表示します。`afterRun` はレポートの組み立てより前に走るので、最初の描画から run 単位の注釈が含まれます。

### 4. 表示

`report.html` と `serve` の run 画面に、「外部の注釈（合否には影響しません）」という欄を設けます。欄はシナリオ単位と run 単位に置きます。

欄の配色は中立にし、合否の緑や赤は使いません。どの注釈も、合格・不合格の集計に数えず、合否の行にも出しません。各項目には、`source`、状態、note、証跡へのリンクを表示します。リンクは run の中の証跡を開きます。`concern` は `info` と見分けられますが、合否からは視覚的に一段離します。

### 5. 合否からの隔離

合否を計算するコードは、注釈のディレクトリを読みません。終了コード、manifest の `ok`、JUnit と CTRF の出力についても同じです。テストでこれを強制します。同じシナリオを、注釈なし、`ok` の注釈、`concern` の注釈、壊れたファイルの 4 通りで実行します。そして、合否が 4 回で同じであることを検証します。同じとは、manifest の `ok` と各シナリオの status、終了コード、JUnit と CTRF の各テストの status を指します。所要時間のフィールドと run id は正規化して比べます。

フック自身の終了コードは、[BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md) が定める意味のままです。レビューするツールが所見を見つけて非 0 で終了すると、シナリオが失敗します（`afterRun` では run が終了コード 2 で終わります）。そのため、フックのスクリプトは所見を注釈ファイルで報告し、非 0 の終了は、ツールを実行できなかったときのために取っておきます。ツールが実行されたものの結論を出せなかったときは、`error` の項目にします。`error` は合否に影響しません。ドキュメントに例を載せます。

### 対象外

**`usage` を AI の利用量の台帳へ流すこと。** 初期のたたき台では `usage` オブジェクトを持たせ、[BE-0196](../BE-0196-ai-usage-cost-ledger/BE-0196-ai-usage-cost-ledger-ja.md) の台帳にフックのトークン消費を記録できるようにしていました。台帳が記録するのは、Bajutsu 自身が測った呼び出しです。フックが申告した数値は Bajutsu が観測していないので、記録すると台帳が観測していない数値を保証することになります。要望があれば、別の項目で明示したラベル付きの記録元を足せます。

**シナリオのステップや `record` から注釈を書くこと。** 注釈を書くのは 2 つのフックフェーズだけです。

**注釈を関門として使うこと。** 所見でマージを止めたいチームは、その所見に対する決定的な assertion を書きます。


## 検討した代替案

**AI assertion（[BE-0040](../BE-0040-ai-assertions/BE-0040-ai-assertions-ja.md)）。** モデルが合否を決めることになり、prime directive 1 に反します。assertion で書きにくい品質を扱うという目的は共通ですが、本項目は Bajutsu にモデルを置かず、注釈が合否に影響することもありません。

**何もしない。** 合否の外のレビューの所見は、run の証跡から離れた別のツールに散らばったままです。

**証跡のマウントを config の側で有効にする。** `hooks.sandbox` のフィールドにすれば、レビューするツールの隣で指定できます。しかし `sandbox` は config を信頼しないための仕組みなので、悪意のある config は自分でそのフィールドを設定します。

**`notify`（[BE-0099](../BE-0099-webhook-run-notifications/BE-0099-webhook-run-notifications-ja.md)）で外へ送る。** Webhook は要約を別の場所へ送ります。所見が run のスクリーンショットから離れるので、読み手は両方を並べて見られません。

**状態の語に `pass` と `fail` を使う。** 検査ツールの出力とは合います。しかし、run の画面に出る `fail` は run の合否として読まれます。中立な 4 つの語に直すには、フックのスクリプトで小さな対応付けをするだけで済み、この誤読を無くせます。

**注釈を `manifest.json` に入れる。** manifest は合否を持ちます。別のディレクトリに分ければ、合否のファイルに外部ツールの書いた内容が混ざりません。


## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [ ] 経路：`afterScenario` と `afterRun` の `BAJUTSU_ANNOTATIONS_DIR`、`afterScenario` の `BAJUTSU_SCENARIO_DIR`。
- [ ] `sandbox`：ディレクトリの引き渡しと、`sandboxEvidence` にある提供元だけの読み取り専用マウント（root では省略）。
- [ ] スキーマ、検証、上限。読み飛ばしたファイルは、エントリごとの `skipped.json` に残す。
- [ ] 書き込み口を通した `annotations/` への取り込み、`runsOn` の matrix で渡す `run-NN`、オフライン再描画。
- [ ] レポートと `serve` の欄、および中立な配色。
- [ ] 合否からの隔離テストと、終了コードの例を含むドキュメント（`docs/` と `docs/ja/`）。

## 参考

- [DESIGN §2 / §3.1](../../DESIGN.md)
- [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md)：フックのフェーズ、環境変数、本項目が再利用する raw からマスク済みへのコピー。
- [BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary-ja.md)：note をマスクする artifact の書き込み口。
