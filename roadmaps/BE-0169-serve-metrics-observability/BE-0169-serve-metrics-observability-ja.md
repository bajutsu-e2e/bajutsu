[English](BE-0169-serve-metrics-observability.md) · **日本語**

# BE-0169 — serve のメトリクスと可観測性エンドポイント

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0169](BE-0169-serve-metrics-observability-ja.md) |
| 提案者 | [@hirosassa](https://github.com/hirosassa) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0169") |
| 実装 PR | [#719](https://github.com/bajutsu-e2e/bajutsu/pull/719) |
| トピック | Web UI のホスティング |
| 関連 | [BE-0016](../BE-0016-web-ui-self-hosting/BE-0016-web-ui-self-hosting-ja.md), [BE-0055](../BE-0055-operational-logging/BE-0055-operational-logging-ja.md) |
| 由来 | [BE-0016](../BE-0016-web-ui-self-hosting/BE-0016-web-ui-self-hosting-ja.md) |
<!-- /BE-METADATA -->

## はじめに

セルフホストの serve バックエンド（[BE-0016](../BE-0016-web-ui-self-hosting/BE-0016-web-ui-self-hosting-ja.md)）は、すでに秘密情報を伏せた**構造化 JSON ログ**を標準出力へ出しています（[BE-0055](../BE-0055-operational-logging/BE-0055-operational-logging-ja.md)）。このログをログ基盤へ送るのは、デプロイ側の役目です。

足りないのは**メトリクス**です。キューの深さ、組織ごとの実行中ジョブ数、実行時間、ワーカーの生存を、運用者が一目で見る手段がありません。この提案は、`/metrics` エンドポイントと、compose スタックへの任意の Prometheus コンテナおよび Grafana コンテナを追加します。この作業は、[BE-0016](../BE-0016-web-ui-self-hosting/BE-0016-web-ui-self-hosting-ja.md) の「単一ノードをプールへ育てる」作業から切り出したものです。

## 動機

Mac プールの運用では、ログだけではうまく見えてこない問いに答えることになります。たとえば、キューが滞留していないか、いまどの組織がプールを消費しているか、実行がいつもより遅くないか、ワーカーが死んでいないか、といった問いです。

構造化ログ（[BE-0055](../BE-0055-operational-logging/BE-0055-operational-logging-ja.md)）はイベントを捉えます。育っていくプールを見守る運用者には、これに加えて**時系列の信号**が必要です。飽和や生存の問題が停止になる前に気付き、プールの規模を見積もるためです。スクレイプ可能なメトリクスエンドポイントとチャート基盤が、その信号を得る標準的な方法です。しかも、[BE-0016](../BE-0016-web-ui-self-hosting/BE-0016-web-ui-self-hosting-ja.md) の可観測性の話で唯一まだ出荷されていない部分です。

## 詳細設計

Python 側の面を持つのはエンドポイントだけなので、ゲートで検証できる契約を持つのもエンドポイントだけです。コンテナはデプロイの関心事であり、手動で検証します。作業分解は次のとおりです。

1. **`/metrics` エンドポイント。** serve バックエンドから Prometheus 形式のメトリクスを公開します。少なくとも、**キューの深さ**（待機中のジョブ。組織別や能力別の数があればそれも）、**組織ごとの実行中ジョブ数**、**実行時間**、**ワーカーの生存**（リースとハートビートの新しさ）を含めます。メトリクスは、制御プレーンがすでに追跡している状態（`jobs` テーブルとリース・ハートビートの記録）から導きます。新しい記録を足さず、既存の状態を読みます。
2. **compose 配線。** `deploy/self-host/` へ、`prometheus` コンテナ（`/metrics` をスクレイプ）と `grafana` コンテナ（メトリクスを可視化）を追加し、初期ダッシュボードも加えます。これらのコンテナは既存の `caddy` プロファイルと同様に任意なので、最小構成のデプロイは変わりません。
3. **エンドポイントの認証。** `/metrics` は、認証なしの公開面ではないので、serve の他の部分と同じ公開ルール（[BE-0051](../BE-0051-serve-hardening-for-hosting/BE-0051-serve-hardening-for-hosting-ja.md)）に従わなければなりません。また、[BE-0055](../BE-0055-operational-logging/BE-0055-operational-logging-ja.md) の秘匿と一貫して、秘密情報を決して漏らしてはなりません。

**検証。** `/metrics` エンドポイントは Python 側の面を持つので、Simulator を使わず単体テストで確かめます。既知の待機中ジョブと実行中ジョブを持つ `ServeState` に対して、描画されたメトリクスが期待どおりのキューの深さと組織別の実行中数を報告することを確認します。出力に秘密情報が現れないことも確認します。Prometheus と Grafana のコンテナは、デプロイ上で手動で検証します。スクレイプが成功し、ダッシュボードが時系列を描くことを確かめます。

**調整メモ。** `/metrics` ルートは `bajutsu/serve/` に触れるため、進行中のほかの serve 作業と同じ調整メモが付きます。その面を編集中の未マージ PR がマージされたあとにルートを入れるか、コンフリクトを避けるよう調整します。

## 検討した代替案

- **構造化ログだけに頼る。** 却下します。ログは時系列ではなくイベントです。キューの深さやワーカーの生存をログのスクレイプから導くのは、脆く、遅れます。第一級のメトリクスエンドポイントが、これらの信号を得るための標準的で摩擦の少ない情報源です。
- **スクレイプ可能なエンドポイントの代わりに、外部のホスト型 APM へメトリクスを送る。** セルフホストの既定としては却下します。セルフホストのスタックが避けようとしている外部依存を復活させるからです。Prometheus 形式の `/metrics` エンドポイントは、セルフホストの Prometheus および Grafana と組み合わせて使えます。運用者が望めば、ホスト型のスクレイパを向けることも可能です。
- **Prometheus と Grafana を、任意プロファイルではなく常時有効として同梱する。** 却下します。すべてのセルフホストが追加のコンテナを望むわけではありません。（`caddy` と同様に）任意にすれば、最小構成のデプロイを軽く保ちつつ、望むときには一式を提供できます。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] キューの深さ、組織ごとの実行中数、実行時間、ワーカーの生存を公開する `/metrics` エンドポイント。
- [x] `/metrics` が serve の公開ルールに従い、秘密情報を漏らさない（単体テスト）。
- [x] `deploy/self-host/` への任意の `prometheus` + `grafana` コンテナと初期ダッシュボード。

- [#719](https://github.com/bajutsu-e2e/bajutsu/pull/719) — `/metrics` エンドポイントを 2 つの serve backend（stdlib ハンドラと FastAPI コントロール
  プレーン）に出荷しました。制御プレーンがすでに追跡している状態から Prometheus 形式のメトリクスを描画します。
  org ごとの実行中 job 数（`state.jobs`）と、データベースを配線したときのキューの深さ、リース済み job 数、
  ワーカーのハートビート鮮度、もっとも古い実行中 run（新設の一括読み取り `Repository.metrics_snapshot`）です。
  エンドポイントは serve の認証ゲート（[BE-0051](../BE-0051-serve-hardening-for-hosting/BE-0051-serve-hardening-for-hosting-ja.md)）の背後にあり、出力はカウント、経過時間、org やワーカーの
  識別子だけで、job の spec やトークンは含まないため、スクレイプが秘密を漏らすことはありません。
  `deploy/self-host/` に任意の `metrics` compose プロファイル（`prometheus` + `grafana`、組み込み済みの
  データソース、初期ダッシュボード）を追加し、セルフホストの README と `docs/self-hosting.md`（および
  `docs/ja/`）に記載しました。

## 参考

`bajutsu/serve/`（`/metrics` が入る先）、`deploy/self-host/`（コンテナが加わる compose スタック）、
[BE-0016](../BE-0016-web-ui-self-hosting/BE-0016-web-ui-self-hosting-ja.md)（この項目の由来である
セルフホストのアンブレラ）、[BE-0055](../BE-0055-operational-logging/BE-0055-operational-logging-ja.md)（この
メトリクス作業が補完する構造化 serve ログ）、
[BE-0051](../BE-0051-serve-hardening-for-hosting/BE-0051-serve-hardening-for-hosting-ja.md)（`/metrics`
が従うべき公開ルール）。
