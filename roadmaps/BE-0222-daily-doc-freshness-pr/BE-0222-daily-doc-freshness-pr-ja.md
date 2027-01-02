[English](BE-0222-daily-doc-freshness-pr.md) · **日本語**

# BE-0222 — ロードマップとドキュメントを別々に毎日更新し、それぞれがレビュー用 PR を開く定期ワークフロー

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0222](BE-0222-daily-doc-freshness-pr-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0222") |
| 実装 PR | [#882](https://github.com/bajutsu-e2e/bajutsu/pull/882) |
| トピック | コントリビューターワークフロー |
| 関連 | [BE-0203](../BE-0203-claude-code-pr-review/BE-0203-claude-code-pr-review-ja.md) |
<!-- /BE-METADATA -->

## はじめに

この項目は、GitHub Actions のワークフローを **2 本**追加します。どちらも毎日動き、リポジトリのうち人手で
維持している部分を、実際に出荷された内容と照合します。差分（ドリフト）が見つかったときは、それぞれが**自分の**
**ドラフト**プルリクエストを開き、人間がレビューしてマージします。

- BE 項目（`Status` / `Progress` / `Implementing PR`）を最新に保つ **roadmap-refresh** ワークフロー
- 文章のドキュメント（`docs/` と `DESIGN.md`）を挙動と揃える **docs-refresh** ワークフロー

2 本は 1 つの設計を共有します。資格情報の型、契約ファイルの型、ジョブ内ゲート、更新用ドラフト PR です。
実行と出荷は互いに独立しています。

どちらのワークフローも、更新の起草に Claude Code アクションを使います。既存の自動レビューと同じ AI プロバイダ
（[BE-0203](../BE-0203-claude-code-pr-review/BE-0203-claude-code-pr-review-ja.md)）です。マージするのは人間だけです。
LLM は `run`/CI の合否には一切関与しません。生成された各 PR も、ほかの PR と同じく決定論的な `make check` が
検証します。

## 動機

このリポジトリは、文書のうち*機械的に導ける*部分については、すでに正しさを保っています。

- `make roadmap-index` が索引を再生成し、コミット済みの表がずれれば `make test` が落ちます。
- [BE-0096](../BE-0096-docs-roadmap-link-integrity/BE-0096-docs-roadmap-link-integrity-ja.md) は、`docs/`
  からロードマップへのリンク切れをゲートの失敗にします。
- `roadmap-drift-check`
  （[BE-0149](../BE-0149-roadmap-placeholder-format-guardrail/BE-0149-roadmap-placeholder-format-guardrail-ja.md)）
  は、オープン中の PR をテンプレートと再照合します。

しかし、これらのいずれもカバーできない内容があります。最新に保つのに*意味的な判断*を要し、そのために静かに
陳腐化していく内容です。

- **BE 項目の `Status` / `Progress` / `Implementing PR`。** 作業合意では、項目を前進させた PR は同じ変更のなかで
  `Progress` のチェックを付け、`Implementing PR` を埋めることになっています。`Status` は、作業の開始や出荷に
  合わせて切り替えます。しかし実際には、コードだけがマージされて項目が更新されないことがあります。コードが
  マージ済みなのに項目が `Approved` のまま残ったり、`Progress` のチェックリストが実態に遅れたりします。これは
  フォーマット検査ではなく文章と状態の照合なので、何も検知できません。
- **`docs/architecture.md#implementation-status`。** 「すでに何が存在するか」の拠り所とされている節です。
  機能が出荷されたときに、コントリビュータが更新を忘れなければ、という前提でしか正確さを保てません。
- **`DESIGN.md` / `docs/architecture.md` を挙動と揃えること
  （[BE-0113](../BE-0113-design-doc-realignment/BE-0113-design-doc-realignment-ja.md)）。** この規則は、あえて
  CI ゲートではなくレビュー時の規範にとどめています。文章の一段落がコードと合っているかを確かめるには意味的な
  判断が要ります。それをゲートにすれば、LLM を `run`/CI の合否経路に載せてしまいます（プライムディレクティブ 1）。
  そのため規則は注意で担保されており、注意は途切れます。

共通するのは、決定論的なゲートでは、プライムディレクティブ 1 を破らずにこれらの穴を塞げないという点です。穴は、
人間が気づく瞬間と瞬間のあいだに溜まっていきます。

照合の下書きを定期的に作り、マージの判断は人間に委ねるエージェントなら、その一線を越えずに遅延を縮められます。
このエージェントは、自動レビューに対する起草側の対応物です。[BE-0203](../BE-0203-claude-code-pr-review/BE-0203-claude-code-pr-review-ja.md) がマージを止めない AI *レビュアー*を足したのに
対し、この項目はマージしない AI *起草者*を足します。

**なぜ 1 本ではなく 2 本か。** 2 種類のドリフトは性質の異なる作業であり、分けてレビューするのが最適です。

ロードマップの照合は小さく、ほぼ機械的です。`Status` を切り替え、`Progress` にチェックを付け、
`Implementing PR` の行を足し、索引を再生成します。レビュアーは、マージ済みの PR と突き合わせればすぐに確認
できます。

ドキュメントの照合はより重い作業です。2 言語にわたって挙動に合わせて文章を書き直すため、レビュアーは実際に
段落を読む必要があります。

両方を 1 本の PR にまとめると、速く低リスクなロードマップの修正が、遅く慎重なドキュメントのレビューの後ろで
待たされます（逆もまた同じです）。レビュアーが本来分けて判断したい 2 つの差分も混ざります。

分けることで、失敗とノイズも切り離せます。ドキュメントだけがドリフトした日は、ロードマップ側が空の混在 PR
ではなく、ドキュメントに絞った PR が 1 本生まれます。片方の不調がもう片方を止めることもありません。将来は
異なる周期（例：ロードマップは毎日、ドキュメントは毎週）で走らせることも、互いを乱さずにできます。

## 詳細設計

設計は、`.github/workflows/roadmap-refresh.yml` と `.github/workflows/docs-refresh.yml` という 2 本の定期
ワークフローから成ります。どちらも 1 つの**共有された型**の上に構築します。両者が違うのは、*何を*照合するかと、
*どの*ファイルに触れてよいかだけです。AI が起草した変更はすべて、人間がレビューし、ゲートで検証される PR を
通ります。`main` に直接載せることはありません。

**共有された型は、この文書の上だけでなくコード上でも共有し続けます。** 以下の共通部分は設計上の約束です。
しかし独立した 2 本の YAML ファイルは、それぞれが編集されるうちにドリフトしえます。たとえば、2 資格情報ゲートへの
後の微修正が一方にだけ入る場合です。

したがって実装では、共有された型を再利用可能な 1 つの単位へまとめます。単位は、`workflow_call` の再利用
ワークフローか、コンポジットアクションです。共有された型には、休止ゲート、concurrency/timeout、ジョブ内
`make check`、固定ブランチの上書き防止ガード、PR の作成と更新が入ります。両方の薄いワークフローファイルは、
異なるパラメータ（ブランチ、契約ファイルのパス、許可リスト）だけを渡して、この単位を呼び出します。そうすれば、
両方を同一に編集し忘れないよう気をつけるのではなく、構造として歩調が揃います。

### 共有された型（両ワークフロー）

1. **トリガ・concurrency・timeout。** トリガは `schedule`（毎日の cron）と `workflow_dispatch`（オンデマンド）
   です。2 本の cron 時刻を少しずらし、ランナーを取り合わないようにします。各ジョブには 2 つの安全策を付け、
   どちらも `claude-review.yml` の `concurrency:` / `timeout-minutes:` の前例に倣います。`concurrency`
   グループ（`cancel-in-progress: false`）は、手動起動がそのワークフロー自身の夜間実行と競合しないようにし、
   `timeout-minutes` の早期打ち切り上限は、ハングしたプロバイダ呼び出しがランナーを占有し続けるのを防ぎます。

2. **2 つの資格情報、全部揃うか休止か。** 各ジョブは独立した資格情報を 2 つ必要とします。その両方が揃っていない
   限り、緑の no-op でなければなりません。設定が中途半端なリポジトリを決して赤にしないためです。このゲートは、
   2 つの既存の前例を組み合わせたものです。`roadmap-id.yml` が App トークンに用いている単独資格情報の休止ゲートと、
   `claude-review.yml` が AI プロバイダの資格情報に用いているそれです。どちらの前例も 2 つとも必須にはしておらず、
   両方を求めるのは本提案が初めてです。
   - **AI プロバイダ。** `claude-review.yml` とまったく同じ方式で選びます（[BE-0203](../BE-0203-claude-code-pr-review/BE-0203-claude-code-pr-review-ja.md)、
     [BE-0104](../BE-0104-vendor-neutral-ai-backend/BE-0104-vendor-neutral-ai-backend-ja.md)）。Claude Code
     サブスクリプション（`CLAUDE_CODE_OAUTH_TOKEN`）があればそれを使います。なければ OIDC 経由の Amazon Bedrock
     （`AWS_BEDROCK_ROLE_ARN` + `BEDROCK_MODEL_ID`）を使い、どちらもなければ休止します。プロバイダが更新を
     起草します。
   - **自動化 App トークン**（`AUTOMATION_BOT_APP_ID` / `AUTOMATION_BOT_PRIVATE_KEY`、
     `actions/create-github-app-token` 経由）。`roadmap-id.yml` や `roadmap-drift-check.yml` と同じ使い方です。
     デフォルトの `GITHUB_TOKEN` で開いた PR はほかのワークフローを起動しないため、更新 PR 自身の `check` CI が走り
     ません。App のインストールトークンにはその制約がありません。App の身元で PR を開くことこそが、AI の出力に
     決定論的なゲートを実際に走らせる鍵です。

3. **追跡される契約ファイル**（`.github/*-refresh-prompt.md`。`.github/claude-review-prompt.md` に倣ったもの）
   が、アクションの実行する正典の指示を持ちます。各ワークフローが自分の契約ファイルを持ち、それぞれ次の 3 点を
   定めます。1 つ目は、PR を開く前に差分へ適用する**パス許可リスト**です。2 つ目は**保守性の規則**で、ドリフトの
   具体的な証拠（マージ済みの PR、出荷された機能）がある箇所だけを更新案とします。確信が持てなければファイルを
   変えずに残し、推測するのではなく PR 本文に不確かさを記します。3 つ目は、該当する場合のバイリンガルの規則です。
   書き起こす日本語は `japanese-tech-writing` スキルと敬体に従い、英日を同時に更新します。

4. **PR を開く前のジョブ内 `make check`。** エージェントがファイルを編集したあと、ワークフローはジョブ内で
   決定論的なゲートを実行し、AI の出力を人間の変更と同じ基準に保ちます。ゲートが赤でも、PR を開くこと自体は
   止めません。いずれにせよ**ドラフト**で開くからです。結果は PR 本文に載せます。この PR は通常の `check` CI の
   対象にもなり、だからこそ App トークンが必要です。

5. **ワークフローごとに 1 本の、冪等・常にドラフト・人間マージの更新用 PR。** 照合しても差分が出なければ、
   ジョブは PR を開いたり触ったりせずに終了します。静かな週に毎日ノイズを出しません。差分があれば、そのワーク
   フローの固定ブランチに push し、オープン中の PR があればそれを再利用します。毎日新しい PR を開くことは
   しません。PR は `--draft` で開き、人間がレビューします。ready にしてマージするのは人間**だけ**です。どちらの
   ブランチにも自動マージはありません。

   **固定ブランチ上の人間の作業を決して上書きしません。** 日次実行がブランチを書き換えるのは、その時点の tip が
   自動化自身（App/bot の身元）が最後に作ったコミットである場合だけです。前回実行以降に、人間がブランチへ push
   していることがあります（レビュアーの fixup コミットや、レビュー中の編集）。その場合は、上を force-update
   **しません**。ブランチをそのまま残し、スキップしたことをジョブ内の `::warning::` と PR 上の注記で表明します。
   人間の作業は上書きされず、スキップも黙って起きません。

   これは `scripts/check_stale_roadmap_prs.py`（`open_or_update_fix_pr`）のガードに倣ったものです。同スクリプトは、
   ブランチの生きた tip ではなく、修正を計算した正確な SHA を基点にします。古いスナップショットから計算した内容で
   新しいコミットを潰さないためです（177〜180 行のコメントを参照）。新しいブランチを作るのは、固定ブランチが
   まだ存在しないときだけです。

### 何が違うか

| | roadmap-refresh | docs-refresh |
|---|---|---|
| ブランチ / PR | `chore/roadmap-refresh` | `chore/docs-refresh` |
| 契約 | `.github/roadmap-refresh-prompt.md` | `.github/docs-refresh-prompt.md` |
| 照合対象 | マージ済み PR に対する BE 項目の `Status` / `Progress` / `Implementing PR`。索引に影響する項目を変えたときは `make roadmap-index` を実行 | `docs/architecture.md#implementation-status`、`DESIGN.md` / `docs/architecture.md` の文章と挙動（[BE-0113](../BE-0113-design-doc-realignment/BE-0113-design-doc-realignment-ja.md)） |
| パス許可リスト | `roadmaps/**` のみ | `docs/**` と `DESIGN.md` のみ |

どちらのワークフローも、プロダクトコード（`bajutsu/`、`BajutsuKit/`、テスト、設定、デモ）には決して触れません。
許可リストがそれを禁じ、ideation スキルの「起草のみ、実装はしない」という境界に倣います。

docs-refresh の許可リストは、トップレベルの `README*` と `CLAUDE.md` を意図的に**除外**します。これらは挙動を
追う文章ではなく、プロジェクトの契約面です。とりわけ `CLAUDE.md` は、AI 起草者自身が縛られるプライム
ディレクティブを定めています。エージェントが自分の動作契約を自動で書き換える下書きを作るのは、ドラフト PR を
挟んだとしても越えたくない境界です。

そこへの編集は、人間が書くものとして残します。ワークフローの担当は、挙動に対してずれる文章、すなわち `docs/` と
`DESIGN.md` に限ります。`README*` / `CLAUDE.md` の `docs/` → ロードマップリンクの決定論的な修復は、LLM を使わない
別の関心事です。こちらはすでに
[BE-0096](../BE-0096-docs-roadmap-link-integrity/BE-0096-docs-roadmap-link-integrity-ja.md) が担っています。

### プライムディレクティブとの整合

LLM は純粋に*起草*の経路でのみ使います。`record` がシナリオを起草するのとまったく同様に更新を下書きし、その出力は
人間がレビューしてマージしなければならないドラフト PR です。

`run` や `required_status_checks` に、LLM 呼び出しは一切足しません。決定論的な `check` が唯一のマージ裁定者で
あり続け、判断する人間が唯一の裁定者です。各ワークフローのパス許可リストにより、ドライバ、ランナー、テストには
触れないため、決定論やアプリ非依存の中核に影響を与えることはできません。

## 検討した代替案

- **ロードマップとドキュメントを 1 本の PR で更新する統合ワークフロー。** 本提案の当初の形です。分割を選んで
  却下しました（*なぜ 2 本か*を参照）。理由は 3 つあります。速くほぼ機械的なロードマップの修正が、遅く慎重な
  ドキュメントのレビューの後ろで待たされること。レビュアーが本来分けて判断したい 2 つの差分が混ざること。
  2 つの失敗モードと周期が結合することです。共有設計はここ（この項目）の 1 か所にまとまるので、2 本にする
  重複コストは小さく済みます。
- **決定論のみの更新（LLM なし）。** 索引の再生成、リンクの再検査、トラッキング Issue の URL 補正を定期実行する
  案です。*全体の*答えとしては却下します。これらの部分はすでに `make check` / `make roadmap-index` / [BE-0096](../BE-0096-docs-roadmap-link-integrity/BE-0096-docs-roadmap-link-integrity-ja.md) で
  カバーされており、そもそも陳腐化する箇所ではありません。この項目が対象とするのは `Status`/`Progress` の遅れと、
  挙動とずれた文章です。どちらも本質的に意味的なドリフトで、判断なしには照合できません。
- **更新を `main` に直接コミットする。** 却下します。人間をループから外し（プライムディレクティブ 1。ここでは
  人間が裁定者です）、AI が起草した文章のレビューを飛ばすうえ、ドラフト PR にすることこそが眼目だからです。
- **新規ワークフローではなく自動レビュー（[BE-0203](../BE-0203-claude-code-pr-review/BE-0203-claude-code-pr-review-ja.md)）を拡張する。** 形が違います。[BE-0203](../BE-0203-claude-code-pr-review/BE-0203-claude-code-pr-review-ja.md) は既存の PR を
  *レビュー*してコメントするのに対し、この項目のワークフローは定期的に PR をゼロから*起草*します。
  プロバイダ選択のロジックの再利用は適切な共有ですが、ジョブを統合すると、無関係なトリガと範囲を 1 本に
  詰め込みすぎます。
- **オンデマンドのみ（cron なしの `workflow_dispatch`）。** 追加のトリガとしては残しますが、価値は無人の
  毎日の周期（「常に最新」）にあり、オンデマンドのボタンだけではそれを実現できません。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] `roadmap-refresh.yml` —— BE の `Status` / `Progress` / `Implementing PR` を照合する日次ワークフロー。専用の契約・ブランチ・更新用ドラフト PR を持つ
- [x] `docs-refresh.yml` —— `docs/` / `DESIGN.md` の文章と挙動を照合する日次ワークフロー。専用の契約・ブランチ・更新用ドラフト PR を持つ
- [x] 両者に組み込む共有された型: 2 つの資格情報による休止ゲート、concurrency + timeout、PR 本文に反映するジョブ内 `make check`、差分ゼロなら開かない冪等な終了
- [x] 共有された型を、両方の薄いワークフローが呼ぶ再利用可能な `workflow_call`（またはコンポジットアクション）にまとめ、ドリフトしないようにする
- [x] 固定ブランチの上書き防止ガード: 自動化自身の tip の上でのみ force-update し、人間が push していたら声高にスキップ
- [x] ワークフローごとのパス許可リスト（roadmap のみ / docs のみ。`README*` / `CLAUDE.md` は除外）で、プロダクトコードにも契約面にも触れないことを強制

### ログ

- [#882](https://github.com/bajutsu-e2e/bajutsu/pull/882): 1 本の PR でまとめて出荷 —— 再利用ワークフロー `refresh.yml`（共有された型 —— 2 資格情報の休止ゲート、
  concurrency/timeout、App トークンでの checkout、AI 起草ステップ、ジョブ内 `make check`）、薄い呼び出し側
  の `roadmap-refresh.yml` / `docs-refresh.yml`、それぞれの契約
  （`.github/{roadmap,docs}-refresh-prompt.md`）、決定論的な `scripts/refresh_pr.py`（パス許可リストの
  強制、差分ゼロなら開かない冪等な終了、固定ブランチの上書き防止ガード、常にドラフトで人間がマージする PR）
  と `tests/tooling/test_refresh_pr.py`。

## 参考

`.github/workflows/claude-review.yml`（[BE-0203](../BE-0203-claude-code-pr-review/BE-0203-claude-code-pr-review-ja.md) —— AI プロバイダ選択と Claude Code アクションの使い方。
共有された型が再利用するパターン）、`.github/workflows/roadmap-id.yml`（[BE-0089](../BE-0089-merge-time-be-id-allocation/BE-0089-merge-time-be-id-allocation-ja.md)）と
`.github/workflows/roadmap-drift-check.yml`
（[BE-0149](../BE-0149-roadmap-placeholder-format-guardrail/BE-0149-roadmap-placeholder-format-guardrail-ja.md)）
（bot が開いた PR に自身の `check` CI を走らせる自動化 App トークン）、
[BE-0096](../BE-0096-docs-roadmap-link-integrity/BE-0096-docs-roadmap-link-integrity-ja.md)
（本項目が補完する決定論的なリンク整合ガード）、
[BE-0113](../BE-0113-design-doc-realignment/BE-0113-design-doc-realignment-ja.md)
（DESIGN.md / architecture.md を挙動と揃える —— 本項目が自動で促すレビュー時の規範）、
[BE-0104](../BE-0104-vendor-neutral-ai-backend/BE-0104-vendor-neutral-ai-backend-ja.md)
（ベンダー非依存の AI プロバイダ）、`japanese-tech-writing` スキル（日本語出力が従う敬体の規範）。
