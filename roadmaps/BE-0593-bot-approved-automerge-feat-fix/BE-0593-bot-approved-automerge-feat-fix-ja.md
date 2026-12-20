[English](BE-0593-bot-approved-automerge-feat-fix.md) · **日本語**

# BE-0593 — feat と fix のプルリクエストを bot の承認で自動マージする

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0593](BE-0593-bot-approved-automerge-feat-fix-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0593%22) |
| 実装 PR | [#3126](https://github.com/bajutsu-e2e/bajutsu/pull/3126), [#3129](https://github.com/bajutsu-e2e/bajutsu/pull/3129) |
| トピック | コントリビューターワークフロー |
| 関連 | [BE-0144](../BE-0144-automerge-stale-approval-race/BE-0144-automerge-stale-approval-race-ja.md), [BE-0230](../BE-0230-hands-free-implement-review-loop/BE-0230-hands-free-implement-review-loop-ja.md) |
<!-- /BE-METADATA -->

## はじめに

`main` へのプルリクエストは、ゲートが green になり、レビューのスレッドがすべて解決した後も、人間の承認を待ちます。機能実装とバグ修正では、この承認は待ち時間を増やすだけで、判定を何も加えません。変更が正しいかどうかは、すでにゲートが判定しているからです。

本提案では、権限を最小に絞った専用の GitHub App が、条件を満たす `feat` と `fix` のプルリクエストを承認します。プルリクエストが green になり、レビューが落ち着いたら、エージェントが GitHub のネイティブな auto-merge を有効にします。こうしてプルリクエストは人間の操作なしにマージされます。変更の範囲は、次の3つの歯止めで抑えます。

- **承認は形式にとどめる。** 承認を出すのは決定的なルールで、モデルではない。判定は必須チェックが担い、マージにはレビューのスレッドがすべて解決していることも必要である。
- **人間が持つパスは人間に残す。** `CODEOWNERS` ファイルとルールセットのコードオーナーレビューによって、ゲート、ワークフロー、エージェントのルールへの変更は人間の承認を必要とする。このルールを強制するのは GitHub であり、こちらのワークフローではない。
- **App の鍵はプルリクエストに漏れない。** 鍵は `main` だけが読める environment に置く。App はどのルールセットもバイパスできないので、仮に鍵が漏れても、`main` へ直接 push したり、必須チェックを飛ばしたりはできない。

## 動機

ルールセット「Needs all resolved」は、`main` へのマージに承認レビュー1件を求め、`require_last_push_approval: true` も設定しています。そのため、push のたびに、push した本人以外による新しい承認が必要になります。ルールセットは、この要件をプルリクエストの種類で切り替えられません。

機能実装とバグ修正の作業は、すでにエージェントが最後まで進めています。`implement-proposal` と `fix-issue` がプルリクエストを開き、`pr-followup` が CI の green とレビューの静穏まで面倒を見ます（[BE-0230](../BE-0230-hands-free-implement-review-loop/BE-0230-hands-free-implement-review-loop-ja.md)）。最後の一歩だけが手作業で残り、人間が Draft を Ready にし、承認し、マージします。

[BE-0230](../BE-0230-hands-free-implement-review-loop/BE-0230-hands-free-implement-review-loop-ja.md) は、マージキューに入る前の最終確認として、この一歩を意図的に残しました。本提案は、`feat` と `fix` のプルリクエストに限って、この判断を覆します。これらの判定はすでにゲートから得られるからです。プロジェクトの第一の原則は、合否を機械で検査できるアサーションだけで決めると定めています。green のプルリクエストを人間が一瞥しても、アサーションは1つも増えません。

この考え方から生じる帰結を1つ、承知のうえで受け入れます。人間の最終確認がなくなると、エージェントの外から下される判定は必須チェックだけになります。フォローアップのループは、AI レビューの指摘に返信し、そのスレッドを自分で解決します。`ai review` のジョブは `merge_group` では動かないので、必須チェックにはできません。そのため、エージェントが対応済みと判断した AI の指摘は、人間が読まないまま `main` へ入りえます。スレッドの解決は機械的な後処理にとどまり、判定はゲートだけが下します。

一方で、承認の要件を単純に外す案も合いません。ドキュメントだけのプルリクエスト、提案、CI の変更には引き続き人間の読み手が必要ですが、ルールセットはそれらにも一律に適用されるからです。

**観察できる成果。** 人間が持つパスに触れない `feat` または `fix` のプルリクエストを考えます。必須チェックが通り、スレッドが解決すると、人間が何もクリックせずにマージされます。履歴には、head コミットへの承認 App の承認が残り、マージはエージェントを動かしたユーザーの名義になります。ワークフローや `AGENTS.md` も編集したプルリクエストは、引き続き steering committee の承認を待ちます。

## 詳細設計

作業は6つの単位に分かれます。単位 1、2、5 はリポジトリの設定を変えるもので、管理者だけが行えます。それ以外はプルリクエストで入れます。

### 単位 1 — 専用の承認 App

管理者が、`bajutsu-approver` などの名前で GitHub App を作り、次のように設定します。

| 設定 | 値 | 理由 |
|---|---|---|
| リポジトリの権限 | Pull requests: write、Metadata: read | レビューの投稿に必要 |
| Contents の権限 | write | push できない App の承認を、GitHub は必要な承認に数えない |
| インストール先 | このリポジトリだけ | 鍵が漏れても他に届かない |
| ルールセットのバイパス | なし | 承認で必須チェックを飛ばさない |

`bajutsu-automation-bot`（Integration 4178537）は流用しません。この App は「Needs all green」と「Needs all resolved」の両ルールセットをバイパスでき、鍵もリポジトリの secret に置かれているからです。

Contents の権限を持つ鍵が漏れると、`main` 以外のブランチへ push されたり、すべてのルールを満たしたプルリクエストをマージされたりするおそれがあります。それでも `main` はルールセットが守ります。App はどのルールセットもバイパスできないからです。ワークフローが使うトークンも、Pull requests の権限だけに絞ります。

App の秘密鍵は、リポジトリの secret ではなく、`auto-approve` という名前の environment に置きます。Client ID は秘密の値ではないので、同じ environment の変数に置きます。この environment のデプロイ対象ブランチは `main` だけに絞ります。同じリポジトリのブランチから出た `pull_request` の実行にはリポジトリの secret が渡るため、プルリクエストに secret を読むワークフローを足されるおそれがあります。その実行の ref は `refs/pull/<N>/merge` なので、environment は鍵を渡しません。`pull_request_target` の実行の ref は `main` なので、environment は鍵を渡します。

### 単位 2 — 人間が持つパスのコードオーナーレビュー

新しい `.github/CODEOWNERS` で、次のパスを `@bajutsu-e2e/steering-committee` に割り当てます。

| パス | 人間が読むべき理由 |
|---|---|
| `.github/`（`CODEOWNERS` を含む） | ワークフロー、承認の仕組みそのもの、PR のルール |
| `.bagu/`、`.apm/`、`.claude/`、`apm.yml`、`apm.lock.yaml`、`**/AGENTS.md` | エージェントのルールと、それを生成する仕組み |
| `Makefile`、`scripts/`、`tools/`、`.githooks/`、`coverage-floors.json`、`maestro-compat-floors.json`、`.gitleaks.toml`、`eslint.config.mjs`、`pyproject.toml` | ゲートの手順とそれを支えるスクリプト、各種の下限、lint とシークレット検査と型検査の設定 |
| `**/CLAUDE.md`、`.mcp.json`、`**/ruff.toml`、`mypy.ini`、`GNUmakefile` など、上記より先にツールが読むファイル | 現在はどれも存在せず、追加すると人間が持つルールを上書きできる |
| `uv.lock` | 依存先の差し替えと通常の更新を、ゲートでは見分けられない |

GitHub は書き込み権限のないコードオーナーを無視しますが、このチームの権限は読み取りだけです。そこで管理者は、まずチームに write ロールを付与し、続いて「Needs all resolved」で `require_code_owner_review: true` を設定します。GitHub App はコードオーナーになれないので、承認 App のレビューでは、これらのパスの要件を満たせません。`Makefile` にも触れる `feat` のプルリクエストは、承認ワークフローの判断にかかわらず人間を待ちます。

`roadmaps/` は `CODEOWNERS` に含めません。実装のプルリクエストは、同じ変更の中で提案の状態と進捗を書き換えます。その編集で自動の経路を止めてはいけないからです。

### 単位 3 — 承認ワークフロー

新しい `.github/workflows/auto-approve.yml` は、`pull_request_target` の次のイベントで動きます。

- `opened` と `reopened`
- `synchronize` と `edited`
- `labeled` と `unlabeled`
- `ready_for_review` と `converted_to_draft`

コードは checkout せず、プルリクエストの情報は API だけで読みます。プルリクエストが、自分を判定するルールを書き換えられないようにするためです。

次の条件をすべて満たすプルリクエストを対象にします。

1. Draft ではなく、ベースが `main` である。
2. head ブランチがフォークではなく、このリポジトリにある。
3. 作成者の関係が `OWNER`、`MEMBER`、`COLLABORATOR` のいずれかである。
4. タイトルが `^(\[BE-\d{4}\] )?(feat|fix)\(` に一致する。慣例的な形式は、PR タイトルの lint がすでに強制している。
5. `no-automerge` ラベルが付いていない。
6. リポジトリ変数 `AUTO_APPROVE_ENABLED` が `true` である。変数を消せば、コミットなしに自動の経路を止められる。
   単位 2 の `require_code_owner_review` が有効になるまで、変数は設定しない。自動の経路が、歯止めより先に動くことはない。

対象のプルリクエストでは、ジョブが `auto-approve` environment の中でインストールトークンを発行します。続いて、判定した head SHA を指定して `APPROVE` のレビューを投稿します。ジョブの実行中に push が入ると、承認は古いコミットのまま残ります。`require_last_push_approval` は、その承認を数えません。新しい head は、次の `synchronize` イベントで承認されます。

対象外のプルリクエストが承認 App の承認をすでに持っていれば、ジョブはその承認を取り消します。たとえば、タイトルを `feat` から `docs` に変えると、古い承認は残らず、取り消されます。

ルールは決定的で、モデルを一切呼ばないので、第一の原則を守ります。

### 単位 4 — エージェントが Ready にし、auto-merge を有効にする

現在は、生成された2つのルールがこの手順を禁じています。

- `.bagu/templates/procedures/followup-loop.md` は、Ready への変更を人間の役目として禁じている。
  - マージの判断とリベースも人間に残すと定めている。スイッチは、この2つの定めを両方とも切り替える。
  - `implement-proposal` と `fix-issue` が取り込む共通の手順である。
  - 「green かつ静穏」の停止条件もここにある。
- `.bagu/templates/agents/github-AGENTS.md` は、Ready にするかを人間が決めると定めている。

どちらのルールにも `.bagu/ext/` の拡張点は届かず、`pr-followup` も拡張点を持ちません。そこで変更は、bagu 本体（`bajutsu-e2e/bagu`）の設定スイッチとして始めます。

```toml
[pr]
auto_merge_types = ["feat", "fix"]   # デフォルトの [] なら現在の動作のまま
```

タイトルの種類が `pr.auto_merge_types` に含まれるプルリクエストでは、フォローアップのループが停止条件に達したとき、人間への報告の代わりに次の2つを行います。

1. Draft を Ready にする（GraphQL の `markPullRequestReadyForReview` ミューテーション。`gh pr ready` が実行する）。
2. マージ方式を指定して auto-merge を有効にする（GraphQL の `enablePullRequestAutoMerge`。`gh pr merge --auto` が実行する）。

ループは2つの手順の間で承認を待ちません。Ready にすると `ready_for_review` イベントが起き、単位 3 がそのイベントで承認します。auto-merge は、ほかの要件と同じく承認を待ちます。生成される `github-AGENTS.md` の実装作業の行も同じスイッチを読むので、書かれたルールとループの動作は一致します。

エージェントはユーザーの名義で操作します。GitHub は、auto-merge を有効にしたアカウントの名義でマージを実行します。そのため、`main` への push で提案 ID の割り当てなどの `push` ワークフローが起動します。`GITHUB_TOKEN` でマージすると、これらは起動しません。一覧にない種類の扱いは、[BE-0230](../BE-0230-hands-free-implement-review-loop/BE-0230-hands-free-implement-review-loop-ja.md) と同じです。停止条件に達したら、人間に報告するだけにとどめます。

この単位は2段階で入ります。

1. bagu のリリースで `pr.auto_merge_types` を追加する。デフォルトは空なので、ほかのプロジェクトの動作は変わらない。
2. このリポジトリで bagu を取り込む。`uv run python .bagu/sync.py upgrade --to <tag>` を実行する。
   次に `.bagu/config.toml` に `auto_merge_types = ["feat", "fix"]` を書く。
   最後に `uv run python .bagu/sync.py sync` を実行する。単位 2 により、このプルリクエストは人間の承認を待つ。ルールの変更として、これが意図した経路である。

### 単位 5 — マージキューを有効にする

**取り下げ。** キューは1日足らず動かしただけで、再び無効にしました。最初は、必須チェックのルールセットがキュー自身のブランチも対象にしていたため、[#3132](https://github.com/bajutsu-e2e/bajutsu/pull/3132) が2回外されました。この原因は、そのブランチを対象から除いて解消しました。解消できない原因は、もう1つあります。必須チェックが1つでも赤になると、キューはプルリクエストを外します。ところが実機系のジョブは、変更と無関係な理由でも赤になります。チェックまで進んだ1回の実行では、Android のビルドがパッケージの配布元に HTTP 429（アクセス過多）で断られ、macOS のジョブもランナーを確保できませんでした。プルリクエストの CI ならジョブの再実行で立て直せますが、キューはその前にプルリクエストを外します。auto-merge にキューは必要なく、要件を満たした時点でマージされます。次の段落で述べるリスクは残り、`main` で動く `ci.yml` が、壊れた後にそれを知らせます。以下は当初の計画です。

必須チェックのルールは `strict_required_status_checks_policy: false` なので、最新の `main` で試さずにマージできます。別々には通る2つのプルリクエストが自動でマージされると、組み合わさって `main` を壊すおそれがあります。そこで管理者が、作成済みで無効になっている「Use merge queue」ルールセットを有効にします。6つの必須チェックを出すワークフローは、すでに `merge_group` で動きます。キューが有効なら、auto-merge を有効にしたプルリクエストは、要件を満たした時点でキューに入ります。

### 単位 6 — ドキュメント

- `docs/contributing/pull-requests.md` に自動の経路を書く。対象となるプルリクエスト、コードオーナーのパス、`no-automerge` ラベル、`AUTO_APPROVE_ENABLED` のスイッチを含める。
- `docs/contributing/gate-and-ci.md` に、承認ワークフローと、マージキューを無効にしていることを載せる。
- [BE-0144](../BE-0144-automerge-stale-approval-race/BE-0144-automerge-stale-approval-race-ja.md) の確認ログは `dismiss_stale_reviews_on_push: true` を記録したが、現在のルールセットは `false` である。push のたびに新しい承認が要るので、`require_last_push_approval` だけで競合は塞がることを `docs/contributing/gate-and-ci.md` に書く。

**用語集。** 単位 3 を出荷したら、`docs/reference/glossary-tooling.md` に新しい用語を1つ加えます。*承認 App*（approver App）は、権限を最小に絞った GitHub App です。条件を満たす `feat` と `fix` のプルリクエストを承認し、ゲートが green なら auto-merge でマージさせます。

## 検討した代替案

| 代替案 | 判断 |
|---|---|
| 承認のルールを外し、必須チェック「merge policy」を足す。`feat` と `fix` は通し、それ以外は人間の承認を求める | 却下。レビューのルールをワークフローで作り直すことになる。`CODEOWNERS` なら、人間が持つパスの強制を GitHub に任せられる |
| `GITHUB_TOKEN` で承認する | 却下。「Allow GitHub Actions to approve pull requests」の設定が必要で、どのワークフローでも承認できてしまう。`GITHUB_TOKEN` によるマージでは `push` ワークフローも起動しない |
| `bajutsu-automation-bot` を流用する | 却下。ルールセットをバイパスでき、鍵もプルリクエストから読めるリポジトリの secret にある |
| バイパス権限を持つ主体で直接マージする | 却下。バイパスは必須チェックを飛ばす。本提案が頼る唯一の判定がそれである |
| [BE-0230](../BE-0230-hands-free-implement-review-loop/BE-0230-hands-free-implement-review-loop-ja.md) の人間による最終確認を残す | 現状維持。`feat` と `fix` については却下。最終確認は待ち時間を増やすだけで、判定を加えない |
| 単位 4 を bagu の外にあるプロジェクト独自のスキルで実現する | 却下。生成されたルールが、そのスキルの手順を禁じたまま残る。矛盾する2つのルールは、どのエージェントも迷わせる |
| `roadmaps/` や依存関係のファイルも `CODEOWNERS` に含める | `roadmaps/` は、すべての実装が編集するので却下。`pyproject.toml` は lint の設定を持つので人間の持ち物に残す。その代わり、新しい依存の追加には人間のレビューが要る |

## 進捗

> 作業の進行に合わせて更新してください。チェックリストは *詳細設計* の MECE な作業分解を反映し（作業単位ごとに1つのチェックボックス）、ログには何がいつ変わったかを（古い順に）PR へのリンクとともに記録します。

- [x] 単位 1 — 承認 App と `auto-approve` environment を作る（管理者）
- [x] 単位 2 — `CODEOWNERS` を追加し、コードオーナーレビューを必須にする（プルリクエスト、その後に管理者）
- [x] 単位 3 — `auto-approve.yml` ワークフローを追加する
- [x] 単位 4 — bagu に `pr.auto_merge_types` を追加し、取り込んで `feat` と `fix` を設定する
- [x] ~~単位 5 — 「Use merge queue」ルールセットを有効にする（管理者）~~
  - 試したうえで取り下げた。変更と無関係な理由でチェックが失敗しても、キューがプルリクエストを外すためである。
- [x] 単位 6 — コントリビューター向けのドキュメントと用語集を更新する

ログ：

- [#3126](https://github.com/bajutsu-e2e/bajutsu/pull/3126) — 単位 3 と単位 6、および単位 2 の `CODEOWNERS` ファイルを実装した。単位 2 は、管理者がチームに write ロールを付与し、コードオーナーレビューを必須にするまで未完了のままとする。当初の設計とは2点が異なる。`CODEOWNERS` には、人間が持つ設定を上書きできるファイルと `uv.lock` も加えた。承認に指定するコミットは、イベントの head ではなく、実行時に判定した head である。
- [#3129](https://github.com/bajutsu-e2e/bajutsu/pull/3129) — 単位 4 を実装した。`pr.auto_merge_types` を備えた bagu は [#3127](https://github.com/bajutsu-e2e/bajutsu/pull/3127) で取り込み済みであり、この PR で値を `feat` と `fix` に設定した。管理者の作業も終わった。App と environment の作成（単位 1）、チームへの write ロールの付与とコードオーナーレビューの必須化（単位 2）、マージキューの有効化（単位 5）である。管理者のアカウントで自動マージを有効にしても、承認がない間はマージされないことを [#3130](https://github.com/bajutsu-e2e/bajutsu/pull/3130) で確かめた。自動承認は、管理者が `AUTO_APPROVE_ENABLED` を設定した時点で動き始める。
- [#3133](https://github.com/bajutsu-e2e/bajutsu/pull/3133) — 初めて実際に動かした結果をもとに、単位 1 を直した。当初の設計では Contents の権限を与えておらず、GitHub は App の承認を必要な承認に数えなかった。App に Contents の write 権限を与えると、[#3132](https://github.com/bajutsu-e2e/bajutsu/pull/3132) に付いていた承認がすぐに数えられた。必要な設定はほかに2つあった。`auto-approve.yml` に `pull_request_target` を許可する Actions ポリシーと、App ID に代わる Client ID である（[#3131](https://github.com/bajutsu-e2e/bajutsu/pull/3131)）。
- [#3134](https://github.com/bajutsu-e2e/bajutsu/pull/3134) — 承認 App が新しい承認を投稿すると、それまでの承認（直近5件まで）を outdated として折りたたむようにした。push のたびに新しい承認が必要で、GitHub は投稿済みのレビューを削除できないためである。あわせて、人の承認が必要な理由（対象外のタイトル、または `CODEOWNERS` が持つパスへの変更）を1つのコメントで示すようにした。このコメントは App がその場で書き換え、理由がなくなると削除する。
- [#3140](https://github.com/bajutsu-e2e/bajutsu/pull/3140) — 単位 5 を取り下げ、マージキューを無効にした。キューは [#3132](https://github.com/bajutsu-e2e/bajutsu/pull/3132) を3回外した。2回は、必須チェックのルールセットがキュー自身のブランチも対象にしていたためである。残りの1回は、Android のビルドがパッケージをダウンロードできなかったためである。
- [#3170](https://github.com/bajutsu-e2e/bajutsu/pull/3170) — 承認 App のタイトル一致の対象に `chore`、`refactor`、`test`、`perf` を加えました。これで `ci` と `docs` だけが引き続き人間の承認を待ちます。`pr.auto_merge_types` も同じ6種類に広げました。App のコメントには、コードオーナーレビューが対象とする `CODEOWNERS` のファイルを最大30件まで列挙するようにしました。
- [#3176](https://github.com/bajutsu-e2e/bajutsu/pull/3176) — 承認 App が、`CODEOWNERS` の対象パスを変更したプルリクエストで矛盾しないようにしました。以前は承認しながら、別のコメントで人間の承認が必要だと述べていました。いまはコードオーナーレビューの要求が開いている間、承認を保留し、すでに出した承認は取り下げます。App のコメントは1つに絞り、どちらの判定かをその1つで述べます。判定が変わったときはコメントを編集せず、削除してから新しく投稿するため、push のたびに同じ文が増えることはありません。
- [#3193](https://github.com/bajutsu-e2e/bajutsu/pull/3193) — 承認 App 自身が、承認する前に GitHub 標準の auto-merge を有効にするようにしました。すでにマージできるプルリクエストに GitHub が auto-merge を許さないため、有効化を承認より先に行います。有効化に失敗しても警告だけにとどめ、承認は妨げません。App が auto-merge を解除するのは、`no-automerge` ラベルで承認を取り下げるときだけです。

## 参考

- GitHub Docs「About code owners」：GitHub App はコードオーナーになれない。
- GitHub Docs「Automatically merging a pull request」：マージは auto-merge を有効にしたアカウントの名義で実行される。
- GitHub Docs「Managing environments for deployment」：デプロイ対象ブランチのルールで、secret を読める ref を絞れる。
- [BE-0144](../BE-0144-automerge-stale-approval-race/BE-0144-automerge-stale-approval-race-ja.md) — 古い承認による競合と、最後の push に対する承認のルール。
- [BE-0230](../BE-0230-hands-free-implement-review-loop/BE-0230-hands-free-implement-review-loop-ja.md) — 本提案が拡張する「green かつ静穏」の停止条件。
