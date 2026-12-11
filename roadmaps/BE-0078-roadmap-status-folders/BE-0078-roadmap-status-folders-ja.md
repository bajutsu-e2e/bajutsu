[English](BE-0078-roadmap-status-folders.md) · **日本語**

# BE-0078 — 状態ごとのロードマップフォルダ（提案 / 保留 / 実装中 / 実装済み）

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0078](BE-0078-roadmap-status-folders-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0078") |
| 実装 PR | [#220](https://github.com/bajutsu-e2e/bajutsu/pull/220) |
| トピック | コントリビューターワークフロー |
<!-- /BE-METADATA -->

## はじめに

ロードマップ項目の `状態` は、すでに **4 つ**の値のいずれかを取ります。`提案`、`提案（保留）`、`可決・実装中`、`実装済み` です。ところがリポジトリは、どの項目も `roadmaps/proposals/` と `roadmaps/implemented/` の **2 つ**のフォルダにしか振り分けません。フォルダの軸は、二段階ぶん粗くなっています。メタデータがすでに記録している 2 つの区別が、項目をディスクに書いた瞬間に失われます。

- *実装中*の項目が、単に*提案された*だけの項目と並んで `proposals/` に置かれます。
- *棚上げされた*（保留の）提案も同じ場所に置かれ、生きた提案と見分けがつきません。

今、`proposals/` の下に、実装中の項目が 9 つ（[BE-0026](../BE-0026-shrink-unsupported-syntax/BE-0026-shrink-unsupported-syntax-ja.md)、[BE-0038](../BE-0038-autonomous-crawl-exploration/BE-0038-autonomous-crawl-exploration-ja.md)、[BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend-ja.md)、[BE-0048](../BE-0048-behavioral-protocol-assertions/BE-0048-behavioral-protocol-assertions-ja.md)、[BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit-ja.md)、[BE-0050](../BE-0050-e2e-coverage-map/BE-0050-e2e-coverage-map-ja.md)、[BE-0052](../BE-0052-device-state-timezone-clipboard-shake/BE-0052-device-state-timezone-clipboard-shake-ja.md)、[BE-0054](../BE-0054-web-backend-completion/BE-0054-web-backend-completion-ja.md)、[BE-0068](../BE-0068-regenerable-reports/BE-0068-regenerable-reports-ja.md)）、保留が 2 つ（[BE-0027](../BE-0027-mock-server-external/BE-0027-mock-server-external-ja.md)、[BE-0040](../BE-0040-ai-assertions/BE-0040-ai-assertions-ja.md)）あります。

本項目は、フォルダ配置を `状態` の忠実な 1 対 1 の写像にします。次の 3 つを行います。

1. 中間の状態を `In progress` / `実装中` に改称します。
2. **各**状態にそれぞれのフォルダを与えます（`proposals/`、`deferred/`、`in-progress/`、`implemented/`）。
3. 索引を同じ順の 4 つの最上位区分に再編します。読み手がたどるページと、ディスク上の配置が正確に一致します。

対象はすべて文書、2 つのスクリプト、書式と索引のテストです。どの経路にも大規模言語モデル（LLM）を持ち込まず、runner、driver、`serve` の挙動も変えません。プライムディレクティブのいずれにも触れません。

## 動機

ロードマップは今、**3 つの独立した軸**をひそかに抱えています。ライフサイクルをどこまで細かく分けるかで、軸どうしが食い違っています。

| 軸 | 値 | 何を決めるか |
|---|---|---|
| `状態` | `提案` · `提案（保留）` · `可決・実装中` · `実装済み` | 唯一の根拠 |
| `トラック` | `可決済み` · `提案` | 索引の最上位の区分 |
| フォルダ | `proposals/` · `implemented/` | 項目のディスク上の置き場とリンクパス |

`状態` は最も細かい軸（4 値）で、リポジトリは唯一の根拠として扱っています。`promote_roadmap_items.py` が、自身の docstring でそう述べています。スクリプトが導くフォルダは、最も粗い軸（2 値）です。`実装済み`*だけ*を `implemented/` に、*それ以外すべて*を `proposals/` に写します。そのため `proposals/` は、同時に 3 つのものを兼ねています。生きた提案、棚上げされた（保留の）提案、PR を進行させている項目です。

日々の摩擦は具体的です。`proposals/` をたどる読み手は、ディスク上でも索引でも、「半分組み上がった」と「未着手」と「棚上げ」を見分けられません。見分けるには、各ファイルの `状態` を開く必要があります。

中間と棚上げの状態は、周辺的な事例ではありません。プロジェクトで最も活発な項目のうち 9 つが実装中で、2 つが保留です。それらを分ける情報は、すでに `状態` にあります。平らに潰しているのは、フォルダ配置だけです。

これは、コントリビューターワークフローの系譜がずっと閉じてきたのと、同じ種類の問題です。不変条件を散文に委ねず、構造そのものに担わせます。

- [BE-0043](../BE-0043-conflict-resistant-file-flow/BE-0043-conflict-resistant-file-flow-ja.md) は、独立した変更が互いに素なファイルに触れるよう、ファイルフローを組み替えました。
- [BE-0074](../BE-0074-be-template-standardization/BE-0074-be-template-standardization-ja.md) は、項目テンプレートと `状態` の語彙を、ゲートテストで固定しました。

本項目は、この系譜を継ぎます。各 `状態` にそれぞれのフォルダを与え、メタデータがすでに記録している区別を、配置に語らせます。

## 詳細設計

### `状態` と 4 つの置き場

`状態` を唯一の根拠のままとします。各値が、ちょうど 1 つのフォルダと 1 つの索引区分に対応します。全単射です。

| 状態（EN / JA） | フォルダ／索引区分 |
|---|---|
| `Proposal` / `提案` | `roadmaps/proposals/` |
| `Proposal (deferred)` / `提案（保留）` | `roadmaps/deferred/` |
| `In progress` / `実装中` | `roadmaps/in-progress/` |
| `Implemented` / `実装済み` | `roadmaps/implemented/` |

`提案` と `提案（保留）` は兄弟です。どちらも提案で、一方は生きており、一方は棚上げされています。そのため、親子ではなく*隣り合う*区分とします。両者を分けると、いま活発に検討中のものと、棚上げされたものとを、読み手が一目で見分けられます。それこそが、`保留` という区別の存在理由です。

### 中間の状態の改称

`Accepted, in progress` を `In progress` に、`可決・実装中` を `実装中` にします。状態の語、フォルダ名、索引の見出しは、揃うべき 3 つの名前です。改称後は、3 つともが「実装中」と読めます。あわせて、いまや不要になった「可決済み」という枠組みも落とします。実装中の項目は、必ず可決済みだからです。

変更が及ぶのは、次の箇所です。

- 9 つの実装中項目の組（`状態` の値、両言語）
- [`tests/test_roadmap_format.py`](../../tests/test_roadmap_format.py) の `STATUS_PAIR`
- [`scripts/build_roadmap_index.py`](../../scripts/build_roadmap_index.py) の `status_display` 写像。索引はすでに中間の状態を「In progress」/「実装中」と表示しているので、変わるのは生のキーです。
- 状態の集合を列挙している散文（[`CLAUDE.md`](../../AGENTS.md)、[`docs/ai-development.md`](../../docs/contributing/README.md)、両言語の README 索引ページ）

### `状態` を唯一の根拠とし、`トラック` を退役させる

フォルダは、すでに `状態` から導かれています。いまだ手で設定する唯一の軸が `トラック` です。4 分の区分になると、`トラック` は `状態` の純粋な言い換えになります。

- `実装済み` ⇒ 実装済み
- `実装中` ⇒ 実装中
- `提案` ⇒ 提案
- `提案（保留）` ⇒ 保留

`状態` をなぞるだけの手入力フィールドは、まさに [BE-0043](../BE-0043-conflict-resistant-file-flow/BE-0043-conflict-resistant-file-flow-ja.md) と [BE-0074](../BE-0074-be-template-standardization/BE-0074-be-template-standardization-ja.md) が取り除こうとしてきた、ズレの温床です。

そこで推奨する設計は、`トラック` フィールドを**退役させ**、索引の区分を `状態` から導くことです。`build_roadmap_index.py` のセクションキーを、`(track, topic)` から `(bucket(status), topic)` に変えます。`bucket` は、上表の写像です。`トラック` は、メタデータの定義と、`test_roadmap_format.py` のフィールド順および必須集合から外します。

各項目ファイルは、メタデータを 1 行失います。`状態` が、項目のフォルダと索引のセクションの両方を決める、唯一のフィールドとして残ります。両者がもはや食い違いえなくなります。`トラック` を残す、変更量の少ない代替案は、「検討した代替案」で比較します。

### 索引の再編

2 つの最上位の見出し（`## Accepted` / `## Proposals`、日本語の `## 可決済み` / `## 提案`）を、4 つにします。進捗の進んだ順に並べ、棚上げの区分を末尾に置きます。

- EN: `## Implemented` · `## In progress` · `## Proposals` · `## Deferred`
- JA: `## 実装済み` · `## 実装中` · `## 提案` · `## 保留`

`トピック` は変えません。各区分の中の、二次的なまとまりのままです。`build_roadmap_index.py` の `SECTIONS` 表は、区分でキーし直します。区分をまたぐトピックは分かれ、各部分が自分の区分の下で、自分の `<!-- GENERATED:* -->` マーカー対を持ちます。

今日、新しい保留区分にまたがるトピックは、2 つあります。

- *Miscellaneous / on hold*：保留のメンバー [BE-0027](../BE-0027-mock-server-external/BE-0027-mock-server-external-ja.md) が保留区分へ移り、生きた [BE-0028](../BE-0028-evidence-rule-overmatch-guard/BE-0028-evidence-rule-overmatch-guard-ja.md) は提案に残ります。
- *Candidates from competitive research (MagicPod / Autify)*：[BE-0040](../BE-0040-ai-assertions/BE-0040-ai-assertions-ja.md) が移り、[BE-0037](../BE-0037-webview-hybrid-support/BE-0037-webview-hybrid-support-ja.md) と [BE-0046](../BE-0046-otp-email-steps/BE-0046-otp-email-steps-ja.md) は残ります。

マーカーの外のトピックごとの散文は、保たれます。「可決済み」の枠組みの段落は、実装済みと実装中の分割に合わせて書き直します。「Miscellaneous / **on hold**」というトピック名は、保留が独立区分になった今、「on hold」を外せます。

### フォルダの移行

移動するのは 11 個の項目ディレクトリ、すなわち 9 つの `実装中` 項目と 2 つの `保留` 項目です（`git mv roadmaps/proposals/<dir> roadmaps/in-progress/<dir>` および `…/deferred/<dir>`）。`実装済み` の項目はすでに `implemented/` にあり、生きた `提案` の項目は `proposals/` に残ります。どちらも動きません。

索引の**表の行**は、自動で再生成されます。`build_roadmap_index.py` が、各リンクのパスを、項目が今いるフォルダから導くからです。索引のリンクは、手で直しません。

生成領域の外にある、移動した項目への**手書きのリンク**は、手で直す必要があります。誰も読み直さないからです。これらはすべて、9 つの実装中項目を指しています。保留の 2 件は、自動再生成される表の外には参照を**持ちません**。

- 各言語の README のセクション前書きのリンク 2 つ（[BE-0038](../BE-0038-autonomous-crawl-exploration/BE-0038-autonomous-crawl-exploration-ja.md) と [BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend-ja.md)）
- `docs/` のおよそ十数か所の参照（および `docs/ja/` の対応箇所）。`cli.md`、`multi-platform.md`、`drivers.md`、`scenarios.md` がいずれも、9 項目のどれかへ `roadmaps/proposals/BE-00xx-…` で指しています。

本リポジトリのゲートには、**リンクチェッカがありません**。古い `proposals/…` パスが残っても、`make check` は失敗せず、読み手に対して 404 になるだけです。実装では、同じ変更でこれらのパスを一掃する必要があります。既知の slug に対するスクリプト置換で足ります。ゲートにロードマップのリンク検査を加えるのも、妥当な随伴策です。[BE-0069](../BE-0069-executable-contributor-guardrails/BE-0069-executable-contributor-guardrails-ja.md)（実行可能なコントリビュータガードレール）の方向に収まります。

### 触れるスクリプトとテスト

- `scripts/promote_roadmap_items.py`：`CATEGORIES` を 4 つに増やし、`expected_category(status)` が 4 分岐の写像を返します。スクリプトの仕事は変わりません（各項目のフォルダを `状態` に合わせて整える）。行き先が 4 つになるだけです。ゲートの対となる `tests/test_promote_roadmap_items.py` も追従します。
- [`scripts/build_roadmap_index.py`](../../scripts/build_roadmap_index.py)：`CATEGORIES` を 4 つに増やし、`status_display` のキーを改称し、`SECTIONS` を区分でキーし直し、`トラック` の解釈を除きます（代替案では転用します）。ゲートの対となる `tests/test_roadmap_index.py` も追従します。
- [`scripts/allocate_roadmap_ids.py`](https://github.com/bajutsu-e2e/bajutsu/blob/501ccdb7fa7bd92cdc32835918ce4c5ab2e1041c/scripts/allocate_roadmap_ids.py)：既存 ID を全フォルダにわたって数えるよう、`CATEGORIES` を 4 つにします。`PLACEHOLDER_CATEGORY` は `proposals` のままです。新規項目は、常にまず生きた提案だからです。
- [`tests/test_roadmap_format.py`](../../tests/test_roadmap_format.py)：`CATEGORIES` を 4 つにし、`STATUS_PAIR` の中間の対を改称し、`トラック` を必須フィールド集合とフィールド順から外します（推奨設計）。

### プライムディレクティブとの整合

変更は、文書、2 つの生成器／検査スクリプト、それらのゲートテストです。どの経路にも LLM を加えません。`run` と CI は決定的なままで、アプリ固有のものはツールに入り込みません。[BE-0043](../BE-0043-conflict-resistant-file-flow/BE-0043-conflict-resistant-file-flow-ja.md) / [BE-0061](../BE-0061-be-id-allocation-hardening/BE-0061-be-id-allocation-hardening-ja.md) / [BE-0074](../BE-0074-be-template-standardization/BE-0074-be-template-standardization-ja.md) と同じ系統の、コントリビューターワークフローのリファクタリングです。

## 検討した代替案

- **2 フォルダのまま、状態の改称と索引の見た目の再編だけ行う。** 却下します。フォルダの粗さ*こそ*が摩擦です。実装中と保留の項目を物理的に `proposals/` に置いたままにすれば、本項目が取り除こうとする、まさにその平坦化が残ります。
- **`in-progress/` フォルダだけ設け、保留は `proposals/` の中に残す**（3 フォルダ）。変更量の小さい、筋の通った案でもあります。保留の項目は、棚上げされた提案なので、提案フォルダを共有してもよいでしょう。それでも本項目は、完全な全単射を採ります。各 `状態` にそれぞれのフォルダを与えれば、読み手はファイルを開かずに、ディスク上でも索引でも「棚上げ中のもの」を直接たどれます。規則も「1 状態 1 フォルダ」で一様に保てます。ある状態だけが、別の状態の置き場を間借りする特例を設けずに済みます。
- **`可決・実装中` のラベルを残す。** 却下します。`in-progress/` という名のフォルダと、「可決・実装中」と読む状態を組み合わせると、本項目が取り除く名前と概念の継ぎ目が、ふたたび入り込みます。`In progress` / `実装中` なら、状態、フォルダ、見出しが同じに読めます。
- **`状態` から区分を導かず、`トラック` を残して 4 つの値に拡張する。** 生成器の変更は小さく、`(track, topic)` でキーしたままにできます。[BE-0074](../BE-0074-be-template-standardization/BE-0074-be-template-standardization-ja.md) が固定したメタデータの形も保てます。ただし推奨しません。4 区分では、`トラック` は `状態` の純粋な重複になります。*フォルダを `状態` から導く*不変条件がすでに避けている、手入力のズレの温床を持ち込みます。しかも、全項目で `トラック` の値を編集する手間は、依然としてかかります。`状態` から導くほうが、終着点として綺麗です。この案は、スキーマ変更が 1 つの PR には大きすぎると判断した場合の、保守的な代替にとどめます。

## 進捗

- [x] 出荷済み。上記の *実装 PR* を参照してください。
- **後日の注記：** 本項目が定める「状態からバケットを導く」設計はそのまま有効です。ただし本項目が
  描く描画先（`README.md` / `README-ja.md` にある `## Implemented` / `## In progress` /
  `## Proposals` / `## Deferred` の 4 見出しと、その `<!-- GENERATED:* -->` マーカー対）は
  [#1257](https://github.com/bajutsu-e2e/bajutsu/pull/1257) でロードマップダッシュボードへ
  置き換わりました。ダッシュボードは、本項目が定めるのと同じ 4 つのバケットへ全項目を分類します。

## 参考

- [`CLAUDE.md`](../../AGENTS.md)：本項目が改める、ロードマップの状態とフォルダの規則です。
- [`roadmaps/README.md`](../README-ja.md)：4 つになる 2 フォルダモデルの、散文による説明です。
- [`docs/ai-development.md`](../../docs/contributing/README.md)：コントリビュータガイドの「状態 → トラック」表と、「ディレクトリを移す」ライフサイクルの散文です。どちらも本項目が更新します。
- [`scripts/build_roadmap_index.py`](../../scripts/build_roadmap_index.py)、`scripts/promote_roadmap_items.py`、[`scripts/allocate_roadmap_ids.py`](https://github.com/bajutsu-e2e/bajutsu/blob/501ccdb7fa7bd92cdc32835918ce4c5ab2e1041c/scripts/allocate_roadmap_ids.py)：2 フォルダ前提をハードコードしている 3 つのスクリプトと、それを守る `tests/test_roadmap_format.py` / `tests/test_roadmap_index.py` / `tests/test_promote_roadmap_items.py` です。
- [BE-0074：BE 項目テンプレートの標準化](../BE-0074-be-template-standardization/BE-0074-be-template-standardization-ja.md)：本項目が改める `状態` の語彙とメタデータの形（`トラック` を含む）を固定した項目です。
- [BE-0043：衝突に強いファイルフロー](../BE-0043-conflict-resistant-file-flow/BE-0043-conflict-resistant-file-flow-ja.md)、[BE-0061：衝突しない BE-ID 採番](../BE-0061-be-id-allocation-hardening/BE-0061-be-id-allocation-hardening-ja.md)：「構造に不変条件を担わせる」やり方を、本項目が継ぐコントリビューターワークフローの兄弟項目です。
- [BE-0069：実行可能なコントリビュータガードレール](../BE-0069-executable-contributor-guardrails/BE-0069-executable-contributor-guardrails-ja.md)：移動後の古い `proposals/…` パスを捕まえる、随意のロードマップリンク検査が収まる先です。
