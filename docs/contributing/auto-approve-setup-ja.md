# 別のリポジトリに自動承認と自動マージを導入する

このガイドは、ボットが条件を満たすプルリクエストを承認し、GitHub の auto-merge が取り込む仕組みを、別の GitHub リポジトリに導入する手順を示します。どちらの部分もない状態から出発し、手順を順に進めます。最後に、人の承認なしでマージされるプルリクエストで確かめます。英語版は [Set up automatic approval and merge in another repository](auto-approve-setup.md) です。

## 導入で得られる仕組み

プルリクエストは、次の3つの部分を通ります。

1. ワークフローが、固定の規則をプルリクエストに当てはめる。モデルは動かさず、コードもチェックアウトしない。
2. GitHub App（以下、承認 App）が、ブランチ規則の求める承認を投稿する。そのプルリクエストの auto-merge も有効にする。
3. auto-merge が、承認と必須チェックと解決済みのスレッドを待ち、条件がそろうとマージする。

変更の良し悪しを決めるのは必須チェックです。弱いチェックのままでは、この仕組みは安全に使えません。次の場合は、引き続き人が扱います。

- 規則の対象外のプルリクエスト（`ci` や `docs` の変更など）
- `CODEOWNERS` がチームに割り当てたパスの変更
- オプトアウトのラベルが付いたプルリクエスト
- 未解決のレビュースレッドや、通っていないチェックがあるもの

承認 App は、承認するプルリクエストごとに、承認の直前に auto-merge を有効にします。有効にできないときは、実行が警告を出し、承認はそのまま残ります。オプトアウトのラベルを理由に承認を取り下げるときは、auto-merge も無効にします。ほかの理由のときは、auto-merge は有効のまま、人の承認を待ちます。それ以外のプルリクエストでは、作成者か作成者のエージェントが auto-merge を有効にします。

承認 App は、プルリクエストに1件のコメントを保ちます。そのコメントは、プルリクエストが対象であること、または人の承認がなお必要な理由を述べます。理由が `CODEOWNERS` のパスであれば、そのファイルの対象になる変更ファイルを一覧にします。GitHub がそのレビューを求めている間、承認 App は承認を見送ります。答えやファイルが変わると、承認 App はコメントを新しいものに置き換え、新しいコメントが最新として表示されます。下書き、別のベース、自動承認のスイッチを切った状態のいずれかに当たるときは、コメントを削除します。承認する場合は、プッシュのたびに本文のない承認を新しく投稿し、以前の承認は outdated として折りたたみます。Bajutsu での結果は、[プルリクエストのページ](pull-requests.md#the-automatic-approval-lane)に書いてあります。

## 前提条件

- Organization がリポジトリを所有し、チームをコードオーナーにできる。
- 自分が Organization のオーナーで、リポジトリの管理者権限を持つ。
- すべてのプルリクエストに対し、GitHub Actions 上でチェックが動く。
- 人が承認すべきパスの担当チームがある。作成者は自分のプルリクエストを承認できないので、通常の作成者ではない人が1人は所属していること。
- プルリクエストのタイトルが、`fix(parser): …` のように種別とスコープで始まる。規則はタイトルを読む。
- その権限でサインイン済みの `gh` コマンドがある。

コマンドは次の変数を使います。先に値を置き換えてください。

```bash
ORG=my-org
R=my-org/my-repo
TEAM=maintainers
SLUG=my-approver-bot
```

## 導入手順

この順に進めてください。確認方法のある手順では、確認してから次へ進みます。ガードがそろう前に何かが承認されないよう、手順11のスイッチは最後に置きます。

### 1. 承認 App を作成する

1. Organization の **Settings**、**Developer settings**、**GitHub Apps** の順に開き、**New GitHub App** を押す。
2. 名前と任意のホームページ URL を入れる。Webhook の **Active** のチェックは外す。
3. 下の表のとおりにリポジトリ権限を設定し、**Only on this account** を選んで App を作る。
4. 秘密鍵を生成し、ダウンロードしたファイルはどのリポジトリにも置かない。
5. App を、このリポジトリ1つだけにインストールする。

| 権限 | レベル | 理由 |
|---|---|---|
| Pull requests | Read and write | 承認を投稿し、取り下げる。auto-merge も有効にする |
| Contents | Read and write | 付けないと承認が数えられない。[ゲートのページ](gate-and-ci.md#approval-settings)に記録がある。auto-merge にも必要 |
| Metadata | Read | GitHub がすべての App に付ける |

結果を確かめます。`SLUG` は App の URL にある名前で、予想した名前と違うことがあります。

```bash
gh api "orgs/$ORG/installations" \
  --jq ".installations[] | select(.app_slug == \"$SLUG\") | .permissions"
```

期待する出力は `{"contents":"write","metadata":"read","pull_requests":"write"}` です。

後から権限を変えると、もう1手順が要ります。Organization のインストールのページで、オーナーが変更を承諾します。Contents 権限があると、鍵が漏れたときに、規則で守られていないブランチへプッシュされるおそれがあります。手順2で鍵を守ります。

### 2. 鍵を `main` だけの environment に置く

プルリクエスト自身のワークフローは、リポジトリの secret を読めます。`main` だけを通す environment なら、その実行を拒みます。

```bash
echo '{"deployment_branch_policy":{"protected_branches":false,"custom_branch_policies":true}}' |
  gh api -X PUT "repos/$R/environments/auto-approve" --input -
gh api -X POST "repos/$R/environments/auto-approve/deployment-branch-policies" \
  -f name=main -f type=branch
gh api -X POST "repos/$R/environments/auto-approve/variables" \
  -f name=APPROVER_CLIENT_ID -f value="$(gh api "apps/$SLUG" --jq .client_id)"
gh secret set APPROVER_PRIVATE_KEY --env auto-approve --repo "$R" < path/to/key.pem
```

終わったら鍵のファイルを削除します。名前を確かめます。

```bash
gh api "repos/$R/environments/auto-approve/deployment-branch-policies" --jq '.branch_policies[].name'
gh api "repos/$R/environments/auto-approve/secrets" --jq '.secrets[].name'
gh api "repos/$R/environments/auto-approve/variables" --jq '.variables[].name'
```

期待する出力は、`main`、`APPROVER_PRIVATE_KEY`、`APPROVER_CLIENT_ID` です。

### 3. 人が承認すべきパスを割り当てる

チームに write 権限を付けます。各メンバーがすでに書き込めても、[GitHub はこの権限を求めます](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners)。

```bash
gh api -X PUT "orgs/$ORG/teams/$TEAM/repos/$R" -f permission=push
```

続いて `.github/CODEOWNERS` をマージします。チェックを弱めうるものをすべて含めてください。

```text
/.github/      @my-org/maintainers
/Makefile      @my-org/maintainers
/scripts/      @my-org/maintainers
```

チェックが実行するスクリプトは、置き場所を問わずすべて所有させます。そうしないと、`fix` が自分を判定するチェックを書き換えられます。lint とカバレッジの設定、ロックファイル、エージェント向けの指示も加えてください。Bajutsu の [`CODEOWNERS`](../../.github/CODEOWNERS) が完全な例です。`main` 上のファイルを確かめます。

```bash
gh api "repos/$R/codeowners/errors" --jq '.errors | length'   # expect 0
```

### 4. `main` へプッシュするボットを洗い出す

手順5と6により、`main` への直接プッシュは拒まれます。そこへプッシュするボットがなければ、この手順は飛ばします。あれば、各ボットの App ID を `gh api "apps/BOT_SLUG" --jq .id` で調べ、ボットごとに次の項目を1つ書きます。

```json
{"actor_id": BOT_APP_ID, "actor_type": "Integration", "bypass_mode": "always"}
```

この項目を、下の2つの ruleset の `bypass_actors` の一覧に入れます。承認 App は、どの ruleset のバイパスリストにも加えてはいけません。

### 5. `main` にレビューを必須にする

```bash
gh api -X POST "repos/$R/rulesets" --input - <<'JSON'
{"name": "Require review", "target": "branch", "enforcement": "active",
 "bypass_actors": [],
 "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
 "rules": [{"type": "pull_request", "parameters": {
   "required_approving_review_count": 1,
   "require_last_push_approval": true,
   "require_code_owner_review": true,
   "required_review_thread_resolution": true,
   "dismiss_stale_reviews_on_push": false}}]}
JSON
```

- `require_last_push_approval` は、最後のプッシュより前の承認でマージされるのを防ぐ。ワークフローは、プッシュのたびに承認をやり直す。ただし、GitHub がコードオーナーのレビューを求めている間は除く。
- `require_code_owner_review` は、`CODEOWNERS` によるマージの阻止を有効にする。App はコードオーナーになれないので、App の承認がこの規則を満たすことはない。

### 6. チェックを必須にする

必須のチェックは、すべてのプルリクエストで結果を報告する必要があります。パスのフィルターでワークフローが飛ばされうるなら、フィルターはジョブの内側に置いてください。最後のジョブは、必ず結果を報告させます。下の名前は、自分のジョブ名に置き換えます。GitHub Actions の `integration_id` は `15368` です。

```bash
gh api -X POST "repos/$R/rulesets" --input - <<'JSON'
{"name": "Require checks", "target": "branch", "enforcement": "active",
 "bypass_actors": [],
 "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
 "rules": [{"type": "required_status_checks", "parameters": {
   "strict_required_status_checks_policy": false,
   "required_status_checks": [{"context": "test", "integration_id": 15368}]}}]}
JSON
```

`strict_required_status_checks_policy` の値は、意図して選びます。

- **`false`**：最新の `main` に対するテストなしで、プルリクエストをマージできる。別々に通った2つのプルリクエストが、合わさって `main` を壊すことがある。`main` へのプッシュでもチェックを動かせば、壊れたことにすぐ気付ける。Bajutsu はこの値を使う。
- **`true`**：この隙間を塞ぐ。ただし、マージのたびに、開いている各ブランチを[最新に更新](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets)する作業が人に生じ、更新後にチェックが再び走る。

[マージキュー](auto-approve-merge-queue-ja.md)なら、その更新なしで隙間を塞げます。このガイドの仕組みが動いてから加えてください。

### 7. auto-merge を許可する

リポジトリが auto-merge を許可していないと、承認 App は auto-merge を有効にできません。承認 App はマージコミットを指定するので、その方式も許可します。`gh api -X PATCH "repos/$R" -F allow_auto_merge=true -F allow_merge_commit=true` を実行します。応答の `allow_auto_merge` と `allow_merge_commit` が、どちらも `true` になります。

### 8. ワークフローのイベントを許可する

ワークフローは `pull_request_target` を使い、`main` のファイルを実行します。公開リポジトリでは、GitHub が[このイベントを既定で拒みます](https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target#default-policy-for-pull_request_target)。この1ファイルだけに許可します。

```bash
gh api -X POST "repos/$R/actions/policies" -H 'X-GitHub-Api-Version: 2026-03-10' --input - <<'JSON'
{"name": "Allow pull_request_target for auto-approve only", "enforcement": "active",
 "conditions": {"workflow_path": {"include": [".github/workflows/auto-approve.yml"], "exclude": []}},
 "rules": [{"type": "restrict_action_events", "parameters": {"allowed_events": ["pull_request_target"]}}]}
JSON
```

### 9. オプトアウトのラベルを作る

```bash
gh api -X POST "repos/$R/labels" -f name=no-automerge -f color=B60205 \
  -f description='Keep this pull request for a human: no automatic approval'
```

### 10. ワークフローを追加する

[`auto-approve.yml`](../../.github/workflows/auto-approve.yml) を、自分のリポジトリの同じパスにコピーし、次の値を変更します。

| 値 | 変更先 |
|---|---|
| `APPROVER_SLUG` | 自分の App の slug。`[bot]` は付けない |
| `test("^…")` のタイトルのパターン | 自分の規則。Bajutsu は `feat`、`fix`、`chore`、`refactor`、`test`、`perf` を承認し、`ci` と `docs` は人に任せる。任意の `BE` 番号の接頭辞は Bajutsu 固有なので外す |
| `unmet` の一覧にある `accept-coverage-drop` の条件 | 削除する。ただし、同じラベルを使うカバレッジのラチェットがゲートにある場合は残す。Bajutsu のゲートは、このラベルがあるときだけ下げたフロアを通すので、人が承認する |
| `.base.ref == "main"`（2か所）と `?ref=main` | デフォルトブランチの名前が違う場合は、その名前 |
| `NOTE_MARKER` | 自分のプロジェクト名を入れたマーカー。App は、これで自分のコメントを見つける |
| `who="a steering-committee"` と、`contents` 読み取りの `.github/CODEOWNERS` | `CODEOWNERS` のパスを所有するチーム。ファイルの置き場所は `.github/`、ルート、`docs/` のいずれか |
| `no-automerge` | 手順9で別の名前を選んだ場合は、そのラベル |
| Bajutsu のプロポーザルを引くコメント | 削除する |

このファイルに、チェックアウトのステップを加えてはいけません。ファイルは鍵に触れる権限で動きます。規則をテストする [`test_auto_approve_workflow.py`](../../tests/ci/test_auto_approve_workflow.py) も、あわせて自分用に直す価値があります。

このワークフローは、チームの承認を得て `main` にマージしてください。ほかのブランチに置いたコピーは効きません。マージ後、ワークフローは各プルリクエストで動きますが、スイッチが切れているので何も承認しません。

### 11. スイッチを入れる

`gh variable set AUTO_APPROVE_ENABLED --body true --repo "$R"` を実行します。

## 結果を確かめる

`CODEOWNERS` のパスに触れない、実際の小さな修正を使います。承認とマージは、手では行いません。管理者の手動マージは承認を飛ばせます。そう終わったテストは、何も証明しません。

1. `fix(parser): reject an empty name` のように、対象になるタイトルでプルリクエストを開き、レビュー可能にする。
2. auto-approve ワークフローの実行を待つ。最新のコミットに、承認 App の承認が付く。
3. GitHub が承認を数えていることを確かめる。`gh pr view NUMBER --json reviewDecision` が `APPROVED` を出力する。
4. auto-merge を確かめる。`gh pr view NUMBER --json autoMergeRequest` が、`null` ではなくリクエストを出力する。
5. チェックを待ち、プルリクエストがマージされることを確かめる。

続いて、拒否の2つの場合を試します。まず、承認済みのプルリクエストに `no-automerge` ラベルを付けます。承認 App は承認を取り下げ、auto-merge を無効にします。次に、対象になるプルリクエストで `CODEOWNERS` のパスを変更します。承認 App は承認を見送り、`reviewDecision` は `REVIEW_REQUIRED` のままです。想定外の結果になったときは、[問題への対処ガイド](auto-approve-problems.md)を見てください。
