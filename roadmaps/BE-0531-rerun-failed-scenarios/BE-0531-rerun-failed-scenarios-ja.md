[English](BE-0531-rerun-failed-scenarios.md) · **日本語**

# BE-0531 — 前の run で通らなかったシナリオだけを、利用者の指示で再実行する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0531](BE-0531-rerun-failed-scenarios-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0531") |
| 実装 PR | [#2834](https://github.com/bajutsu-e2e/bajutsu/pull/2834) |
| トピック | Authoring experience |
| 関連 | [BE-0370](../BE-0370-graceful-run-cancel/BE-0370-graceful-run-cancel-ja.md), [BE-0021](../BE-0021-ai-triage/BE-0021-ai-triage-ja.md), [BE-0110](../BE-0110-evidence-store-uri/BE-0110-evidence-store-uri-ja.md), [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit-ja.md), [BE-0102](../BE-0102-run-stats-dashboard/BE-0102-run-stats-dashboard-ja.md) |
<!-- /BE-METADATA -->

## はじめに

`bajutsu run --rerun-failed <runId>` は、前の run の結果から新しい run を始めます。新しい run には、
前の run で通らなかったシナリオと data 行だけを入れます。キャンセルされたシナリオと、
使える端末がなく実行されなかったセルも、通らなかったものとして数えます。

新しい run の `manifest.json` には `rerunOf: <runId>` を残します。読み手は前の run へたどれます。
前の run の証跡は読むだけで、書き換えません。再実行を決めるのも、対象の run を指定するのも利用者です。
自動では何も再試行しません。ロードマップ README の *Not adopting* にある自動リトライとは別のものです。

## 動機

大きな suite の数件は、環境の一時的な問題で落ちることがあります。原因は、デプロイが途中だったことや、
外部サービスが短時間止まっていたことです。環境が戻った後、運用者は落ちた分だけを確かめたくなります。
今の選択肢は2つあり、どちらも手間がかかります。

1つ目は、suite 全体をもう一度回すことです。通ったシナリオの確認に、全体の所要時間を使います。
2つ目は、`manifest.json` を読み、`--scenario`、`--tag`、`--exclude` の指定を手で組み直すことです。

2つ目は、data 行を展開したシナリオで行き詰まります。展開後のシナリオは、行ごとに
`<name> [row N: k=v]` という名前を持ちます。1行だけを選ぶフラグはありません。手で作った一覧は、
シナリオを取りこぼしがちです。1行だけ通らなかったのに、全行を再実行することもあります。

`triage --rerun` は、この用途に使えません。`triage --write` で直した1件を再実行し、その修正を
確かめる機能です。run を読んで、通らなかったものを探しはしません。

この機能が入った後は、結果を直接確かめられます。`--rerun-failed` で始めた run には、指定した run で通らなかった
シナリオと行だけが入ります。manifest の `rerunOf` から、その run へたどれます。コマンドは、
対応付けられないシナリオを名前で一覧に出し、0 以外で終了します。利用者が `--tag` や `--exclude` で
外したものを除き、実行していないシナリオについて再実行が緑を報告することはありません。

## 詳細設計

設計は4つの単位に分かれます。1つ目は前の run を読みます。2つ目は、その項目を今の suite に
対応付けます。3つ目は、新しい run を始めて記録します。4つ目は、再実行の run を flakiness の
統計から外します。

### 前の run の読み取り

`--rerun-failed` は、run id か、evidence store の Uniform Resource Identifier（URI）を受け取ります。
URI の例は `s3://bucket/runs/<runId>` です。この形式は、アップロード用に
[BE-0110](../BE-0110-evidence-store-uri/BE-0110-evidence-store-uri-ja.md) が定めています。
id だけを渡すと、ローカルの `runs/` 以下から探します。探す前に、`valid_run_id` と同じく
パスの1要素であることを検査します。serve のリクエストが id を渡すようになっても、選択ロジックは安全です。store の URI は、書き込まずに読み取ります。

コマンドは前の run の `manifest.json` を読み、verdict が pass でない項目をすべて集めます。
manifest の最上位の `notApplicable` キーにあるセルも、すべて集めます。使える端末がなく、実行されなかった
セルです（[BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure-ja.md)）。
このセルは成功と失敗のどちらにも当たりません。除いて再実行すると、一度も動いていないセルを残したまま緑を
報告しかねません。再実行でも端末が見つからないセルは、`notApplicable` に記録します。
通常の run と違い、再実行はそのセルを通らなかったものとして数えます。

終了前に強制終了した run には、`manifest.json` がありません。コマンドは、欠けているファイル名を示す
エラーでその run を拒否します。そのような run が残すシナリオ単位の `<sid>/result.json` は、代わりに
使いません。`result.json` があるのは、完了したシナリオだけです。開始されなかったシナリオには、ファイルと
集めた名前のどちらもありません。「見つからない」の一覧では捕まえられません。`result.json` から組んだ再実行は、
開始されなかったシナリオを動かさないまま緑を報告しかねません。
[BE-0370](../BE-0370-graceful-run-cancel/BE-0370-graceful-run-cancel-ja.md) は、キャンセルされた
シナリオを理由 `"cancelled"` の失敗として記録します。キャンセルは、別の規則なしに同じ集合へ入ります。

集めるときのキーは、manifest が記録したシナリオ名です。data 行の名前には、接尾辞
`<name> [row N: k=v]` が付きます。serve の run 選択も、この記録名を使っています。
`bajutsu/common/scenario/expand.py` の `declared_name` が、接尾辞を外して宣言名に戻します。

matrix の run では、キーにもう1つ要素が加わります。`--browsers` の run は各シナリオの項目に `engine` を
記録し、device matrix の run はデバイスの座標を記録します。同じ名前でも、ある engine では通り、別の
engine では通らないことがあります。そこでキーは、名前とその座標の組にします。再実行するのは通らなかった
セルだけで、それぞれ元の engine やデバイスで動かします。通ったセルには触れません。
今の runner には、この実行経路がありません。`--browsers` の run は、1つのシナリオ一覧を engine ごとに
一度ずつ実行します。device matrix はセルを `runsOn` の条件から組み立て、セル単位の入力を持ちません。
本項目は、runner に次の2つの入力を加えます。

- `run_matrix_and_report` が engine ごとのシナリオ一覧を受け取る
- `plan_device_matrix` が座標の許可リストを受け取る

すべてのシナリオが通り、manifest に `notApplicable` のセルもない場合は、その旨を表示して終了コード 0 で
終わります。run は作りません。

### 今の suite への対応付け

コマンドは、通常の run と同じ手順で今の suite を展開します。data 行も展開します。展開後の名前が、
集めた名前と一致するシナリオを、集めたセルに限って残します。行は記録名の全体で照合するので、行番号と値の両方の一致を
求めます。data ファイルの変更で行の値が違っていれば、その行は「見つからない」と報告します。
消えた行が新しいどの行になったかを、推測することはありません。

suite の中でシナリオ名が一意であるとは限りません。2つのファイルが同じ名前を宣言することもあります。
集めた名前が今のシナリオの複数と一致したら、コマンドは一致したものをすべて挙げて再実行を拒否します。
曖昧な一致は推測せずに失敗させるという、第2の基本方針に沿った扱いです。

存在しなくなったシナリオや、一致しない行は、出力の「見つからない」の見出しの下に並べます。
manifest の `provenance.scenarioHash` は run 全体で1つなので、どのシナリオが変わったかを示せません。
そこでコマンドは、シナリオ単位のハッシュをその場で計算します。前の run の `scenario.yaml` の snapshot
を読み、対応したシナリオを、待機の診断がすでに使っているシナリオ単位の形でハッシュします。
その形を作るのは `bajutsu/common/runner/pool.py` です。シナリオ1件を
`dump_scenario_file` で書き出し、`run_provenance` に渡します。
今のシナリオも、同じ時点に同じ方法でハッシュします。その時点とは、target の setup と cleanup の
フックを組み込み、条件付きブロックを判定した後です
（[BE-0513](../BE-0513-declarative-hook-conditions/BE-0513-declarative-hook-conditions-ja.md)）。

したがってハッシュがかかるのは、ファイルに書いた定義ではなく、実行した定義です。条件付きブロックの
判定は、環境と、run が解決した経路に左右されます。経路の違いには、`--backend` や端末の違いがあります。
条件が前の run と違えば、編集していないシナリオでもハッシュは変わりえます。前の run の snapshot からは、飛ばしたブロックがすでに
除かれています。全ブロックを残したハッシュは作り直せません。そこで警告は、実行した定義が前の run と
違うことを伝えます。原因の候補は次の3つです。

- シナリオ、または target の setup と cleanup のフックの編集
- シナリオを書き換える実行フラグの違い（`--erase` や TipKit の扱いの指定など）
- 条件の判定結果の違い

警告は再実行を止めません。
修正の確認が、再実行の典型的な理由だからです。

行単位の選択には、新しい内部機能が1つ要ります。`expand_data` の後に、展開後のシナリオ名で絞り込む
フィルタです。既存の `--scenario`、`--tag`、`--exclude` は、展開の前にファイルとタグで選びます。
行は選べません。

`--scenario` を渡すと、target の scenarios ディレクトリの代わりに、そのファイルを展開します。
結果の一覧は、そのファイルの中のシナリオを絞り込みます。`--scenario` がなければ、scenarios
ディレクトリを展開します。このフラグが要る前の run もあります。scenarios ディレクトリを持たない
target の run、ディレクトリ外のファイルの run、`targets` を自分で宣言するシナリオの run です。

名前による絞り込みは、ディレクトリ内の自己宣言シナリオを拒否する検査より前に行います。
集めた集合の外にあるファイルが、再実行を拒否させることはありません。`--tag` と `--exclude` は、
追加の絞り込みとして効きます。この2つで外したセルは、利用者が選んで飛ばしたものなので、「見つからない」の
一覧に入れません。絞り込みの結果、実行するセルも一覧の項目もなければ、選択が空の通常の run と同じように
終了します。実行するセルがなくても一覧が空でなければ、結果が0件の run を作り、証跡に一覧を残します。

対象は `--target` で指定します。前の run の manifest が記録していれば、そこから取ります。
選んだシナリオのすべてが `targets` を自分で宣言する場合は、manifest の値を使いません。コマンドは、
通常の run と同じように primary の target を導きます
（[BE-0428](../BE-0428-multi-target-scenario-execution/BE-0428-multi-target-scenario-execution-ja.md)）。
そのような run が記録した target も、導いた値です。`--target` として渡し直すと、別の組を宣言する
後続のファイルを拒否しかねません。
記録された target と違う `--target` は拒否します。通らなかったアプリとは別のアプリを確かめることに
なるためです。target を記録していない manifest もあります。たとえば、
[BE-0404](../BE-0404-collapse-project-layer/BE-0404-collapse-project-layer-ja.md) がフィールドを加える前の
manifest です。この manifest では照合できないので、選んだシナリオのすべてが `targets` を自分で宣言して
いない限り、再実行を拒否します。

### 新しい run の開始と記録

新しい run は、新しい run id を持つ通常の run です。manifest にはフィールドが2つ増え、`schemaVersion` を上げます。
レポートが一方を描画するためです。1つは `rerunOf: <runId>` です。もう1つは、対応付けられなかったシナリオを並べる `notFound` です。
これらのフィールドがない manifest は従来どおりに読めます。
`manifest_dict` が文書化している `ok` の規則も、合わせて変えます。今は、通った結果と `notApplicable` の
記録を持つ run は `ok: true` です。再実行の run は例外とします。
前の run のディレクトリと store 上のオブジェクトを、書き込み用に開くことは
ありません。

終了コードは、新しい run の verdict に従います。「見つからない」の一覧にあるシナリオは、通らなかった
ものとして数えます。一覧が空でない限り、コマンドは 0 以外で終了します。証跡も終了コードと一致させます。
`notFound` が空でない間、manifest は `ok: false` を報告します。`report.html`、`junit.xml` などの
レポートは、各項目を通らなかったものとして示します。`serve`、`stats`、継続的インテグレーション（CI）の
レポートの読み手にも、同じ verdict が見えます。これは第2の基本方針に沿います。
利用者が求めた確認を飛ばした run は、緑に見えてはなりません。新しい run が `notApplicable` に並べるセルにも、
同じ規則を適用します。ほかのセルがすべて通っても、manifest は `ok: false` を報告し、コマンドは 0 以外で
終了します。verdict は決定的なアサーションの結果の
ままです。この経路にモデル呼び出しは入りません。

### `stats` と `flakiness` での扱い

[`flakiness`](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit-ja.md) は、
`scenarioHash` で run をまとめ、verdict が入れ替わる頻度でシナリオを順位付けします。このハッシュは
run 全体のシナリオ一覧にかかります。一部だけの再実行は独自のグループになり、元の run とは別に数えます。
それでも、再実行が verdict の履歴に混ざる場合が2つあります。同じ部分集合を何度も再実行すると、それらは
1つのグループにまとまります。すべてのシナリオが通らなかった run を再実行すると、元の run と同じグループに
入ります。どちらの場合も、環境が戻った後の意図した再実行が、失敗から成功への入れ替わりに見えます。
利用者が意図して再実行したのに、スコアが上がります。

除外には逆向きの代償があります。一時的な理由で通らず、再実行で通ったシナリオは、本当に不安定な
可能性があります。上の2つの場合、除外すると履歴には前の結果だけが残ります。そのシナリオは、不安定では
なく一貫して通らないものに見えます。本項目は、誤って不安定と読むほうを重い誤りとします。想定する
再実行は環境の復旧後に行うもので、入れ替わりの原因はシナリオではなく環境だからです。オプトインのフラグで
取り戻せるのは、この2つのグループの中の入れ替わりです。一部だけを1回再実行した場合は、ハッシュが元の
run と違います。どちらの設定でも入れ替わりは見えません。

そこで、`flakiness`、`audit --history`、
[stats ダッシュボード](../BE-0102-run-stats-dashboard/BE-0102-run-stats-dashboard-ja.md)は、
`rerunOf` を持つ run をデフォルトでは数えません。数えたい場合は、オプトインのフラグを使います。
前の run は、引き続き数えます。

manifest のフィールドだけでは、すべての画面に届きません。データベースを使う画面は、run record の列を
読みます。そこで `rerunOf` は run record の独立した列にも持たせ、記録の時点で `target` と並べて写します。
列を追加する前の行は通常の run として読み、引き続き数えます。

### 対象外

serve の run 画面に再実行のボタンを置くことは、後の項目に回します。ボタンは同じ選択ロジックを
呼びます。先にコマンドラインで、そのロジックを固める必要があります。

### 作業分解

| 単位 | 内容 |
|---|---|
| 1 | 前の run をローカルか store URI から読み、通らなかったセルと該当端末のなかったセルを集める |
| 2 | 自己宣言の検査より前の名前とセルによるフィルタ（engine ごとの一覧と座標の許可リスト）、「見つからない」の一覧、snapshot のハッシュによる警告 |
| 3 | `--rerun-failed` フラグ、target の検査、`rerunOf` と `notFound` とスキーマ版の更新、終了コードの規則 |
| 4 | run record の列と、`stats`、`flakiness`、`audit --history` での再実行の除外 |
| 5 | `docs/cli.md`、`docs/reporting.md`、`docs/ja/` の対応ページ |

## 検討した代替案

**manifest を読むスクリプトで `--scenario` を組み立てる案。** ファイル単位なら動きます。data 行は、
1行だけを選ぶフラグがないので扱えません。チームごとに同じスクリプトを持つことにもなります。

**run の中での自動リトライ案。** ロードマップ README の *Not adopting* に挙げています。
リトライは不安定さを隠しうるためです。本項目は人が判断し、リンクを残します。元の結果は、
元の run にそのまま残ります。

**再実行の run を数えたうえで印を付ける案。** 入れ替わりは見え、読み手は原因をたどれます。ただし
スコアは印ではなく verdict を読みます。環境が直っただけのシナリオが、不安定として順位に残ります。

**`--tag` で選ぶ案。** タグはシナリオの性質を表します。ある run の結果は表せません。
「火曜に通らなかったもの」は、タグでは言えません。

**行を番号だけで対応付ける案。** data ファイルの順序が変わると、結果が別の行に結び付きます。
記録名の全体で照合すれば、変わった行は「見つからない」と報告されます。こちらのほうが安全です。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 単位1: 前の run を読み、通らなかったセルと該当端末のなかったセルを集める
- [x] 単位2: 名前とセルによるフィルタ、「見つからない」の一覧、snapshot のハッシュによる警告
- [x] 単位3: `--rerun-failed`、target の検査、manifest とレポートの `rerunOf` と `notFound`、終了コードの規則
- [x] 単位4: run record の列と、再実行の run のデフォルト除外
- [x] 単位5: 両言語のドキュメント

ログは次のとおりです。

2026-12-08：5 つの単位をまとめて実装しました（[#2834](https://github.com/bajutsu-e2e/bajutsu/pull/2834)）。`bajutsu run --rerun-failed <run>` は、前の manifest を読み取り専用で読み、通らなかったシナリオ、data 行、マトリックスのセルだけを再実行します。新しい manifest には `rerunOf` と `notFound` を記録します（スキーマ 29）。見つからないセルや対象外のセルがあると、再実行は `ok: false` で終了コード 1 になります。どのレポートにも、CI のサマリーと Webhook にも、この判定が届きます。`flakiness`、`audit --history`、`stats`、serve のパネルは、`--include-reruns` を渡さない限り再実行を除きます。`serve` の run 画面に再実行のボタンはありません。

## 参考

- [BE-0370](../BE-0370-graceful-run-cancel/BE-0370-graceful-run-cancel-ja.md): キャンセルされたシナリオの記録
- [BE-0021](../BE-0021-ai-triage/BE-0021-ai-triage-ja.md): 修正したシナリオ1件を再実行する `triage --rerun`
- [BE-0110](../BE-0110-evidence-store-uri/BE-0110-evidence-store-uri-ja.md): evidence store の URI 形式
- [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit-ja.md): `flakiness`
- [BE-0102](../BE-0102-run-stats-dashboard/BE-0102-run-stats-dashboard-ja.md): stats ダッシュボード
- [BE-0404](../BE-0404-collapse-project-layer/BE-0404-collapse-project-layer-ja.md): 記録される `target`
- [BE-0428](../BE-0428-multi-target-scenario-execution/BE-0428-multi-target-scenario-execution-ja.md): `targets` を自分で宣言するシナリオ
- [BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure-ja.md): `notApplicable` の記録
- [BE-0513](../BE-0513-declarative-hook-conditions/BE-0513-declarative-hook-conditions-ja.md): 条件付きの `setup` と `cleanup`
- [`roadmaps/README.md`](../README.md): 自動リトライについての *Not adopting* の項目
