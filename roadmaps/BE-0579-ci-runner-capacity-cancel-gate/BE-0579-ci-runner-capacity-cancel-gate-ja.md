[English](BE-0579-ci-runner-capacity-cancel-gate.md) · **日本語**

# BE-0579 — E2E (iOS) ゲートで、ランナー容量不足によるキャンセルを名指しする

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0579](BE-0579-ci-runner-capacity-cancel-gate-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0579") |
| 実装 PR | [#2923](https://github.com/bajutsu-e2e/bajutsu/pull/2923) |
| トピック | CI / build infrastructure |
<!-- /BE-METADATA -->

## はじめに

`E2E (iOS)` ゲートは、macOS ジョブがキャンセルされると失敗します。ただし、後続の push による置き換え、タイムアウト、ホステッドランナーの容量不足のどれが原因かは区別できません。そこで、容量不足のために GitHub が開始しなかったジョブをゲートに見分けさせ、失敗メッセージにそのジョブ名を示します。ゲートの失敗は変えません。必須チェックは、実行されていないジョブがあるまま成功してはならないからです。

## 動機

GitHub ホステッドランナーの macOS ジョブは、開始前にキャンセルされることがあります。GitHub はジョブに注釈を付け、容量の制約を挙げます。注釈は、再試行してもホステッドランナーがジョブを取得できなかったと述べます。ジョブのステップは1つも走らないため、読めるログはありません。

すると `E2E (iOS)` ゲートは `E2E failed` と報告します。Issue #2889 がその負担を記録しています。あるプルリクエストでは、`codegen (xcuitest)` が3回続けてこの形でキャンセルされ、ワークフローが成功したのは7回目の実行でした。変更に失敗がないことを知るために、貢献者はキャンセルされたジョブを1つずつ開く必要がありました。

現在のゲートは、これらの原因を区別できません。`.github/workflows/ios-e2e.yml` のループは、`failure` と `cancelled` をどちらも同じに扱います。`needs.<job>.result` の値には、それ以上の情報がありません。キャンセルの原因は、新しい push による置き換え、`timeout-minutes` による打ち切り、ランナープールの空き不足のいずれかです。

この変更が出荷されると、原因が容量不足である `E2E (iOS)` の失敗は、自身のログと注釈で容量不足を原因として挙げます。メッセージは、開始されなかったジョブを名指しし、そのジョブの再実行を案内します。読者は、説明のない `E2E failed` ではなく「開始されなかったジョブを再実行する」という案内を、macOS ジョブを開かずに読めます。別の原因でキャンセルされたジョブは、従来どおりの失敗メッセージのままです。

## 詳細設計

### 1. キャンセルされたジョブを分類する

新しいスクリプト `scripts/ci_capacity_cancel.py` は、実行 ID と、`cancelled` を報告したゲートの `needs` ジョブの表示名を受け取ります。表示名とは、`codegen` ではなく `codegen (xcuitest)` のような名前です。Jobs API が報告するのはジョブの `name:` であり、ワークフローのキーではないからです。ゲートのステップは、各 `needs` の ID をワークフローが与える `name:` に対応づけます。Actions API（`GET /repos/{owner}/{repo}/actions/runs/{run_id}/jobs`）で、その実行のジョブを一覧します。渡された各ジョブについては、チェック実行の注釈（`GET /repos/{owner}/{repo}/check-runs/{id}/annotations`）を読みます。

次の2つが成り立つジョブを、容量不足によるキャンセルとみなします。

- 開始されたステップがなく、割り当てられたランナーもない
- 注釈に「not acquired by Runner」のメッセージがある

注釈の読み取りに新規性はありません。`scripts/ci_telemetry.py` と `scripts/ci_queue_report.py` は、すでに注釈でキャンセルされたジョブを分類します。開始されなかったジョブを先に絞り込む条件を持つのは、現状では `ci_queue_report.py` だけです。もう一方は、キャンセルされたすべてのジョブで注釈を読みます。この項目は、その読み取りを `scripts/gh_cli.py` の隣の1つのヘルパーに抽出します。開始されなかったジョブの条件は、呼び出し元ごとに持ちます。タイムアウトの分類は開始されなかったジョブを読み飛ばし、この分類は、そのジョブの注釈だけを読みます。GitHub の文言は、名前付きの定数1つに収まります。

API のエラーや、いずれかの条件を満たさないジョブは、通常のキャンセルとして分類します。

### 2. ゲートで報告する

`.github/workflows/ios-e2e.yml` の `E2E (iOS)` ジョブは、結果が `cancelled` のときにスクリプトを呼びます。容量不足でキャンセルされたジョブごとに、`::error::` の行を1つ出力します。次の行が例です。

```text
::error::codegen (xcuitest) never started: hosted-runner capacity. Re-run the jobs that never started.
```

同じ一覧を `$GITHUB_STEP_SUMMARY` にも追記します。

ゲートは、どの場合も `exit 1` のままです。成功させると、必須チェックがジョブ未実行のまま通ります。[BE-0561](../BE-0561-ci-execution-plan-redesign/BE-0561-ci-execution-plan-redesign-ja.md) の status ジョブの規則は、この誤りを防ぐために存在します。この変更は失敗に原因を加えるだけで、判定は変えません。ゲートのジョブには `actions: read` と `checks: read` の権限が加わります。どちらも実行のメタデータを読むだけです。

### 3. テスト

ユニットテストは、記録したジョブと注釈のペイロードをスクリプトに与えます。ペイロードは、容量不足、タイムアウト、置き換えの3種類のキャンセルを含みます。2つ目のテストは既存のゲートのテストを拡張し、ゲートのステップが `needs:` の全ジョブについてスクリプトを呼ぶことを確かめます。どちらのテストも言語モデルを呼ばないため、ゲートは決定的なままです。

### 4. ドキュメント

`docs/contributing/gate-and-ci.md` に短い項目を加えます。容量不足のメッセージを説明し、開始されなかったジョブの再実行を貢献者に案内します。

## 検討した代替案

- **失敗したジョブを自動で再実行する。** 別の `workflow_run` ワークフローが、容量不足のキャンセルの後に `rerun-failed-jobs` を呼ぶ案である。`actions: write` 権限とループの防止が要る。繰り返しの上限も要る。誰も求めていない再試行に、macOS の実行時間も使う。この項目はまず原因を名指しする。再試行は、分類の仕組みの上に別の項目で足せる。
- **容量不足のキャンセルを中立として扱う。** macOS ジョブが未実行のまま、ゲートが成功する。必須チェックはそうなってはならない。
- **ランナープールを増やす、またはより大きなランナーへ切り替える。** 容量は増えるが、費用も増える。効果は測られていないと [BE-0517](../BE-0517-ios-ci-simulator-service-reduction/BE-0517-ios-ci-simulator-service-reduction-ja.md) が記録している。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 注釈の共通の読み取りをヘルパーに抽出し、既存の2つのスクリプトをそれに移す
- [x] `scripts/ci_capacity_cancel.py` とユニットテストを追加する
- [x] `.github/workflows/ios-e2e.yml` のゲートのステップと権限を配線する
- [x] `tests/test_e2e_gate_needs.py` を拡張する
- [x] `docs/contributing/gate-and-ci.md` にメッセージを記載する

ログ：

- [#2923](https://github.com/bajutsu-e2e/bajutsu/pull/2923): 単位 1〜5 を出荷しました。設計との違いは2点です。ゲートのジョブにはチェックアウトがなかったため、`needs` の結果に `cancelled` があるときだけ `scripts/` をチェックアウトします。また、分類スクリプトの呼び出しには `GH_TOKEN` が必要で、ゲートのテストはこれを空にして、実際の API に触れないようにしています。

## 参考

- Issue #2889: 容量不足でキャンセルされた macOS ジョブが `E2E (iOS)` を失敗させる。
- [BE-0561](../BE-0561-ci-execution-plan-redesign/BE-0561-ci-execution-plan-redesign-ja.md)：この項目が守る status ジョブの規則。
- [BE-0502](../BE-0502-ci-flake-telemetry/BE-0502-ci-flake-telemetry-ja.md)：キャンセルされたジョブを除外する CI テレメトリ。
- [BE-0517](../BE-0517-ios-ci-simulator-service-reduction/BE-0517-ios-ci-simulator-service-reduction-ja.md)：ランナーの大きさに関する代替案。
