[English](BE-XXXX-tiered-ios-e2e-gate.md) · **日本語**

# BE-XXXX — Tier the iOS E2E gate by what a pull request changed

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-XXXX](BE-XXXX-tiered-ios-e2e-gate-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-XXXX%22) |
| 実装 PR | [#3298](https://github.com/bajutsu-e2e/bajutsu/pull/3298) |
| トピック | CI / build infrastructure |
<!-- /BE-METADATA -->


## はじめに

iOS の E2E（エンドツーエンド）ゲートは、iOS レーンに関係するプルリクエストすべてで macOS ジョブを
6 個実行しています。本項目は、変更内容に応じてジョブを段階分けし、後回しにしたジョブをマージ後の実行へ
移し、どの iOS ジョブも実行しないパスではレーンを起動しないようにします。

## 動機

継続的インテグレーション（CI）のボトルネックは、ホスト型 macOS の同時実行数です。直近にマージされた
80 件のプルリクエストのうち 48 件が iOS レーンを起動し、そのうち 42 件は iOS 固有のファイルに触れて
いませんでした。6 ジョブの合計は約 74 macOS 分ですが、`build` と `run (xcuitest)` は約 22 分です。
1 件のプルリクエストには約 3 回のプッシュがあり（直近のゲート実行 400 件、134 ブランチ）、その都度
74 分を払っていました。

## 詳細設計

判定はこれまでどおり [`scripts/e2e_changes.py`](../../scripts/e2e_changes.py) に置き、決定的でテスト
可能な形に保ちます。

1. **単位 1：ゲートを段階分けします。** `changes` ジョブは `tier` を出力します。
   - `full` は 6 ジョブすべてを実行します。iOS 固有の範囲に届く変更が対象です。レーン自身のファイル
     （BajutsuKit、Swift パッケージのマニフェスト、XCUITest のドライバーと環境、showcase、ワークフローと
     composite action、実機用ハーネスのモジュール）に加え、`codegen/xcuitest.py`、`simctl` パッケージ、
     iOS 共通の環境モジュール、適合性と障害注入のハーネス、判定スクリプト自身が含まれます。
   - `core` は `build` と `run (xcuitest)` を実行します。共有コードを通じてのみ関係する変更が対象で、
     `pyproject.toml` と `uv.lock` も含みます。実行時の依存が壊れれば `run` が壊れ、開発用グループは
     マージ後に動く pytest ハーネスにしか届かないためです。
   - `merge_group` は `main` に入る前の最後の実行なので、常に `full` です。マージキューは無効のため、
     現時点で追加の費用はありません。
2. **単位 2：後回しのジョブをマージ後に実行します。** `main` へのプッシュは `post-merge` となり、`run`
   以外のゲートジョブを実行します。差分は直近に成功したマージ後の実行から取るので、待機中に GitHub が
   取り下げた実行や失敗した実行の変更も引き続き対象になります。専用の concurrency グループを持ち、
   開始後は取り消されません。
3. **単位 3：失敗を報告します。** `report-failures` ジョブが、シグナル用ワークフローと同じスクリプトで
   Issue を 1 件作成または更新し、すべてのジョブが成功すると閉じます。
4. **単位 4：必須チェックの正しさを保ちます。** `E2E (iOS)` の判定は `tier` を読み、ジョブ自身の `if:`
   が偽だった場合にだけスキップを合格とします。
5. **単位 5：起動条件を絞ります。** シナリオ作成スキルの同梱物、Playwright と UI Automator の生成器、
   `record` パッケージは、どの iOS ジョブも実行しません。同梱物はどのレーンも起動せず、各生成器は自分の
   レーンだけを、`record` は web と Android のレーンを起動します。根拠はテストで固定します。iOS の
   codegen レシピは `--emit` を渡さず、`record` を import するモジュールは列挙されています。コマンドライン
   インターフェースはこれらを今も import しますが、その点は高速ゲートが検査します。

### トレードオフ

共有コードが原因の `codegen`、`bundled-runner`、`conformance`、`fault-injection` の失敗は、マージ後に
現れるようになります。[BE-0305](../BE-0305-driver-resilience-fault-injection/BE-0305-driver-resilience-fault-injection-ja.md) は障害注入を意図して必須チェックにし、適合性テストはドライバー
の契約を守っています。共有コードの変更では、どちらも誰かが対応すべきシグナルになります。XCUITest の
通信路そのものの変更は `full` なので、引き続きマージ前に止まります。また、マージ後の実行には約 58
macOS 分かかるため、プッシュが 1 回だけの共有コードのプルリクエストは、合計では以前より高くつきます。
プッシュが 3 回なら約 222 分から約 124 分に減り、複数のマージが 1 件の待機中の実行にまとまればさらに
減ります。マージ後のジョブが失敗し続ける間は差分の起点が進まないため、ドキュメントだけのマージを含め、
以降のマージのたびにこの実行の費用がかかります。

## 検討した代替案

- **後回しのジョブを夜間のシグナル実行に任せる**（[BE-0561](../BE-0561-ci-execution-plan-redesign/BE-0561-ci-execution-plan-redesign-ja.md)）。費用は下がりますが、1 日分の
  マージが 1 件の失敗にまとまってしまいます。
- **コミットごとに concurrency グループを分ける。** マージのたびに実行が走り、本項目が節約しようとする
  macOS の枠を使います。
- **マージ後の実行の差分を直前のコミットから取る。** 待機中に取り下げられた実行の変更が、検査されないまま
  になります。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 単位 1：ゲートを段階分けする。
- [x] 単位 2：後回しのジョブをマージ後に実行する。
- [x] 単位 3：マージ後の失敗を報告する。
- [x] 単位 4：必須チェックの正しさを保つ。
- [x] 単位 5：起動条件を絞る。

ログ：

- 2026-12-22：5 単位すべてを [#3298](https://github.com/bajutsu-e2e/bajutsu/pull/3298) で実装しました。

## 参考

- [`scripts/e2e_changes.py`](../../scripts/e2e_changes.py)
- [`.github/workflows/ios-e2e.yml`](../../.github/workflows/ios-e2e.yml)
- [`scripts/ci_signal_issue.py`](../../scripts/ci_signal_issue.py)
- [BE-0449](../BE-0449-server-runs-no-jobs/BE-0449-server-runs-no-jobs-ja.md)：`bajutsu run` を単発ジョブのラッパー経由にした項目
