# 自動承認の仕組みにマージキューを加える

このガイドは、[導入ガイド](auto-approve-setup-ja.md)を済ませたリポジトリに、マージキューを加える手順を示します。キューは任意です。コマンドは導入ガイドの変数を使います。英語版は [Add a merge queue to the automatic approval setup](auto-approve-merge-queue.md) です。

[マージキュー](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue)は、待機中のプルリクエストをまとめてテストしてからマージします。導入ガイドの手順6で述べた隙間を、手作業のブランチ更新なしで塞げます。公開リポジトリか、GitHub Enterprise Cloud の非公開リポジトリが必要です。

キューは、すべての必須チェックをもう一度実行し、1つでも赤いとプルリクエストを外します。次の2種類のジョブは、そのリスクを高めます。

- **不安定なジョブ**：依存関係をダウンロードするビルドなど。サーバーから HTTP 429 の拒否を受けることがある。キューは1分以内にプルリクエストを外し、記録される理由は `failed_checks` になる。
- **希少なランナーのジョブ**：macOS など。約15分たってもランナーを得られないジョブは、取り消されることがある。注釈には `not acquired by Runner of type hosted` と出る。

ジョブを後で再実行しても、プルリクエストはキューに戻りません。必須チェックがこうしたジョブに依存する間は、キューを無効のままにしてください。`merge_group` でこれらのジョブを飛ばしてはいけません。必須チェックが、テストなしで通ってしまうからです。

## キューを加える

1. 必須チェックを報告するすべてのワークフローで、`on:` の下に `merge_group:` の行を加え、変更をマージする。
2. すべてのブランチ（`~ALL`）を対象にする、必須チェックの ruleset を探す。その `exclude` の一覧に `refs/heads/gh-readonly-queue/**/*` を加える。加えないと、GitHub はキューの一時ブランチの作成を拒む。
3. 下の ruleset を作る。タイムアウトはもっとも遅いチェックより長くし、ランナーの待ち時間も数える。
4. [導入ガイドの手順4](auto-approve-setup-ja.md)の各ボットを、この ruleset の `bypass_actors` の一覧にも入れる。承認 App は加えてはいけない。

```bash
gh api -X POST "repos/$R/rulesets" --input - <<'JSON'
{"name": "Use merge queue", "target": "branch", "enforcement": "active",
 "bypass_actors": [],
 "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
 "rules": [{"type": "merge_queue", "parameters": {
   "merge_method": "MERGE", "grouping_strategy": "ALLGREEN",
   "min_entries_to_merge": 1, "min_entries_to_merge_wait_minutes": 5,
   "max_entries_to_build": 5, "max_entries_to_merge": 5,
   "check_response_timeout_minutes": 60}}]}
JSON
```

## 結果を確かめる

1. 対象になるプルリクエストを開き、承認 App の承認と必須チェックを待つ。
2. プルリクエストが、自動でキューに入ることを確かめる。
3. キュー自身の実行が通り、プルリクエストがマージされることを確かめる。

キューを止めるには、この ruleset の enforcement を `disabled` にします。プルリクエストがキューから外されたときは、[問題への対処ガイド](auto-approve-problems.md)を見てください。
