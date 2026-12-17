[English](BE-XXXX-coverage-floor-base-check.md) · **日本語**

# BE-XXXX — 下げたカバレッジ floor で gate を失敗させる

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-XXXX](BE-XXXX-coverage-floor-base-check-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-XXXX%22) |
| 実装 PR | [#3148](https://github.com/bajutsu-e2e/bajutsu/pull/3148) |
| トピック | CI / build infrastructure |
| 関連 | [BE-0385](../BE-0385-coverage-floor-continuous-ratchet/BE-0385-coverage-floor-continuous-ratchet-ja.md), [BE-0593](../BE-0593-bot-approved-automerge-feat-fix/BE-0593-bot-approved-automerge-feat-fix-ja.md) |
<!-- /BE-METADATA -->

## はじめに

ファイルごとのカバレッジチェックは、測ったカバレッジを、そのブランチ自身の `coverage-floors.json` にある floor と比べます。そのため、ファイルのカバレッジを下げ、同じ変更でその floor も下げたブランチは通ります。現在これを止めているのは、`coverage-floors.json` に対するコードオーナーレビューだけです。

本提案では、gate がスナップショットを分岐点のものと比べ、下げた floor で失敗するようにします。意図的に下げるときはラベルで許可し、そのプルリクエストは人が承認します。floor を gate が守るので、`coverage-floors.json` は `CODEOWNERS` から外します。

## 動機

[BE-0593](../BE-0593-bot-approved-automerge-feat-fix/BE-0593-bot-approved-automerge-feat-fix-ja.md) は、`coverage-floors.json` を steering committee のレビュー対象にしました。floor を下げると、gate が green のままカバレッジが落ちるためです。このレビューはファイルへのすべての変更にかかりますが、ほとんどの変更は定型です。モジュールを追加するプルリクエストは必ず `make coverage-floors-new` を実行し、このコマンドは floor を追加するだけで既存の floor には触れません。こうした `feat` のプルリクエストは自動承認の対象から外れ、人が判断することが何もないまま steering committee を待ちます。

判断が必要な変更は1種類だけで、既存の floor を下げる変更です。この種類は機械で見分けられるので、gate で強制でき、レビューは不要になります。

## 詳細設計

### 単位 1 — スナップショットを base と比べる

`scripts/coverage_floors.py` のチェックモードに `--base <rev>` を加えます。`<rev>` のスナップショットを `git show` で読み、次のどちらかで失敗します。

- `<rev>` にあり、今はより低く設定されたエントリ。
- `fail_under` 未満の新しいエントリ。ただし、同じ変更でそれ以下のエントリを削除した場合は除きます。この例外は、すでに最低値を下回っていたファイルのリネームにあたり、書き込みでは `--allow-below-minimum` で記録できるものです。削除した1つのエントリが許すのは、新しいエントリ1つだけです。

不明なリビジョンではチェックが失敗します。すべての floor を通してしまう空の base にはしません。`<rev>` にスナップショットがない場合は、すべてのエントリを新しいものとして扱います。

`--accept-drop` は、見つけた内容を表示して通します。ブランチ自身のスナップショットを下回る測定値は許可せず、それは既存のチェックが引き続き失敗させます。

`make lint-coverage-floors` は `git merge-base HEAD origin/main` を渡します。`origin/main` がない場合は比較を省略し、その旨を表示します。`ACCEPT_COVERAGE_DROP=1` を付けると `--accept-drop` が加わるので、意図的に floor を下げたブランチも pre-push フックを通せます。

プルリクエストでは、CI が base のコミットを fetch して渡します。チェックアウトはマージ結果なので、比べる相手は base の先端で正しいです。CI は `accept-coverage-drop` ラベルを、イベントのペイロードではなく、ステップの実行時に API から読みます。そのため、`check` ジョブを手動で再実行したときもラベルが反映されます。`main` への push には base がないので、比較は行いません。

CI は `labeled` と `unlabeled` でも実行します。そうしないと、ラベルの下で green になった実行結果がラベルを外したあとも残り、ラベルがなくなった時点で承認 App が下げた floor を承認してしまいます。
ラベルのイベントは、実行中の gate を取り消さず、その後ろに並びます。push は従来どおり前の実行を取り消します。

### 単位 2 — 許可した下げは人が承認する

`auto-approve.yml` は、`accept-coverage-drop` ラベルを満たされていない条件として扱います。承認 App は承認を取り下げ、その理由を注記コメントに書きます。その後、人がその下げを承認します。承認できるのは steering committee に限らず、メンバーなら誰でもかまいません。

### 単位 3 — floor は gate に任せる

`/coverage-floors.json` を `CODEOWNERS` から外します。`scripts/coverage_floors.py`、`Makefile`、`ci.yml`、`auto-approve.yml`、`pyproject.toml` の `fail_under` は引き続き steering committee が持つので、ルールそのものは steering committee なしには変えられません。

1つの穴は残ります。比較はパスで floor を対応づけるので、リネームすると新しいパスの floor は測定値で記録し直されます。その値が `fail_under` 以上なら、古いパスの floor と比べるものはありません。99% のファイルをリネームして 94% と測られると、gate は green のまま5ポイント下がり、この場合をレビューするものはもうありません。新しいパスと削除したパスを値で対応づけると無関係な追加と削除で失敗し、git のリネーム検出はスナップショットに含まれません。そのため本提案では、推測で埋めずにこの穴を記録しておきます。

### 単位 4 — ドキュメント

`docs/contributing/gate-and-ci.md` のカバレッジラチェット、`docs/contributing/pull-requests.md` の自動承認レーン、カバレッジ floor の用語集エントリ、`AGENTS.md`、`implement-proposal` と `propose-and-build` スキルの gate に関する注記に、比較とラベルを記述します。

## 検討した代替案

- **コードオーナーレビューを残す。** 最も安全ですが、新しいモジュールのたびに、誰も読む必要のない変更に steering committee の承認がかかります。
- **下げを許可する手段を設けない。** その場合、下げるには管理者がルールセットを迂回してマージする必要があります。テストしにくいコードの書き直しのように意図的な下げもあるので、gate には認められた経路が必要です。
- **許可した下げを、コードオーナー付きの別ファイルに列挙する。** 承認者を steering committee に保てますが、管理するファイルと形式が1つずつ増えます。ラベルとメンバーの承認という組み合わせは、自動承認レーンが `no-automerge` を扱う方法と同じです。
- **承認 App 自身が floor を比べる。** ラベルの変更で CI を再実行せずに同じ穴を塞げますが、ルールがスクリプトとワークフローの2か所に分かれます。
- **ローカルでも base の先端と比べる。** `main` より遅れたブランチでは、分岐後に `main` が上げた floor が「下げた」ように見えます。分岐点と比べれば、ブランチ自身の変更だけを比べられます。

## 進捗

> 作業の進行に合わせて更新してください。チェックリストは *詳細設計* の MECE な作業分解を反映し（作業単位ごとに1つのチェックボックス）、ログには何がいつ変わったかを（古い順に）PR へのリンクとともに記録します。

- [x] 単位 1 — スナップショットを base と比べる
- [x] 単位 2 — 許可した下げは人が承認する
- [x] 単位 3 — floor は gate に任せる
- [x] 単位 4 — ドキュメント

ログ：

- [#3148](https://github.com/bajutsu-e2e/bajutsu/pull/3148) — 4つの単位をすべて実装しました。`accept-coverage-drop` ラベルは管理者が作成します。

## 参考

- [BE-0385](../BE-0385-coverage-floor-continuous-ratchet/BE-0385-coverage-floor-continuous-ratchet-ja.md) — ファイルごとの floor と、本提案が拡張するチェック。
- [BE-0593](../BE-0593-bot-approved-automerge-feat-fix/BE-0593-bot-approved-automerge-feat-fix-ja.md) — 自動承認レーンと、コードオーナーが持つパス。
