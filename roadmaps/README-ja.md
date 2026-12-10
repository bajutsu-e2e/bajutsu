[English](README.md) · **日本語**

# Bajutsu roadmap / backlog

> [!IMPORTANT]
> **オープンな項目の担当者管理は、このファイルではなく GitHub Issues で行っています。** `状態` が
> `承認済み` または `実装中` の項目には、それぞれ対応する GitHub Issue があります。その Issue の
> **Assignee（担当者）** が、誰が担当しているのか、あるいは誰も担当していないのかについての唯一の
> 拠り所です。このリポジトリのどの欄も担当者を追跡していません。[`roadmap-tracking` ラベルの付いた Issue 一覧](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+is%3Aopen+label%3Aroadmap-tracking)
> から確認できます。`no:assignee` で未着手のバックログを、`assignee:<user>` で担当者ごとの分担を
> 絞り込めます。詳しくは
> [BE-0109](BE-0109-roadmap-tracking-issues/BE-0109-roadmap-tracking-issues-ja.md)
> を参照してください。

> 今後実装したい機能を管理するドキュメントです。各項目は 1 ファイル（1 項目 = 1 BE ID）です。
> まとまっていない思いつきはまず [未整理アイデア](#未整理アイデア) に追加し、内容が固まったら
> 採番済みの項目へ昇格させます。
>
> **各項目の状態**は、このページではなく
> [ロードマップダッシュボード](https://bajutsu-e2e.github.io/bajutsu/api/roadmap.html)で管理します。
> 項目は承認済みから実装済みへ進むか、保留または却下で終わります。実装中は、一部だけが着地した項目を
> 示します。ダッシュボードでは、
> トピックごとに整理され進捗バーも付いた一覧を、絞り込みや検索で調べられます。このページが扱うのは、
> ロードマップ項目とは何か、どう追加するかです。誰がどこまで進んでいるかの一覧は扱いません。
>
> **現状**を、項目ごとの一覧ではなく文章でまとめたものは
> [architecture.md#実装状況](../docs/internals/architecture.md) にあります。設計の背景（なぜ）は
> [`DESIGN.md`](../docs/concepts.md) にあります。**全体の戦略的な方向性**は [vision.md](../docs/concepts.md)
> にあります。

## ロードマップ項目の追加：BE ID

すべてのロードマップ項目は `roadmaps/` の下に置きます。完全な手順の唯一の拠り所は
[`docs/ai-development.md`](../docs/contributing/README.md) です。手順には、
ディレクトリ構成、ID の採番、両言語ファイル、書式が含まれます。

項目を作成したあとは、`状態` フィールドだけが、
[ダッシュボード](https://bajutsu-e2e.github.io/bajutsu/api/roadmap.html)上の表示先を決めます。
このページ側で編集が必要な箇所はありません。

---

<a id="取り込まない既に充足--スコープ外"></a>

## 取り込まない（すでに充足 / スコープ外）

| アイデア | 取り込まない理由 |
|---|---|
| **変更履歴とバージョン管理** | シナリオは YAML ファイルとして Git で管理するため、すでに充足しています。 |
| **デフォルトとしてのクラウド端末ファームや実機での実行** | 決定的コアはローカル優先で、継続的インテグレーション（CI）に載せやすい backend を対象とします。対象は Simulator、ヘッドレスブラウザ、エミュレータであり、実機やクラウド端末ではありません（[DESIGN §1](../docs/concepts.md)）。ホスト型のデバイスクラウド実行はデフォルトではありません。ただし一律のスコープ外でもなく、デバイスクラウドのトピックでオプトインの提案として管理しています。マルチプラットフォームも同様に *プラットフォーム対応* の項目にあります。 |
| **ステップごとのスクリーンショット、エラー時の UI ツリー、端末ログ** | 証跡サブシステムが、`capturePolicy` と `result:error` の安全網ですでに充足しています。 |
| **自然言語からのテスト生成（Autopilot 相当）** | 既存の `record` コマンドと *オーサリング体験* の項目に重複します。 |
| **スケジューリング、Slack / TestRail 連携** | CI と通知レイヤの領域です。優先度は低く、必要なら別途対応します。 |
| **失敗したテストの自動リトライ** | 決定性ファースト（固定 sleep を排除し、条件待機だけを使う）と緊張関係にあります。リトライは flaky を隠す可能性があります。取り込むとしても quarantine 用途に限り、慎重な検討が必要です。 |

---

## 未整理アイデア

> まとまっていない思いつきはここへ追加してください。後で採番済みの BE 項目に昇格させます。

**project の過去の config バインディングを選べるようにする**：project は今のところ、有効な1つの config
ソースへのバインディングだけを保持します。このバインディングは
[BE-0225](BE-0225-config-project-hub/BE-0225-config-project-hub-ja.md) が定めています。バインディングは
すでに、永続的で content-addressed なストレージを経由しています。このストレージは
[BE-0243](BE-0243-upload-bundle-durable-storage/BE-0243-upload-bundle-durable-storage-ja.md) と
[BE-0268](BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts-ja.md) が作りました。
ストレージは、履歴一覧と、以前のエントリへバインドし直す操作の土台になり得ます。ただし、その一覧と
ロールバック UI はまだありません。

**リモート端末で Android の常駐サーバーのツリー応答を圧縮する**：常駐サーバーへの1回の読み取りは、
ビュー階層全体を非圧縮の XML で返します。
[BE-0407](BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md)
の Android 向けステップレイテンシ報告は、1回のダンプを 50 KB から 200 KB と見積もっています。この数値は
見積もりであり、測定値ではありません。状態を変えるステップは、ツリーを少なくとも3回読みます。ローカルの
エミュレータでは、XML のバイト列はループバックインタフェースを通るため、コストはわずかです。一方、
デバイスクラウドのリースでは、同じバイト列がネットワーク回線を通ります。Bajutsu は、そのようなリースに
`adb connect` で接続します
（[BE-0236](BE-0236-device-cloud-provider-abstraction/BE-0236-device-cloud-provider-abstraction-ja.md)）。
設計案の1つでは、ドライバーが読み取りのたびに `Accept-Encoding: gzip` を送ります。サーバーは、一定の
サイズを超える `GET /source` の本文を圧縮します。確認済みの `POST /act` の応答が運ぶツリー（[BE-0407](BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md) のユニット 19）も、
同じ規則で圧縮します。展開後の XML は非圧縮の応答とバイト単位で一致するため、
決定性は損なわれません。リモートのリースは、まだ誰も測定していません。ステップの `after.png` の
スクリーンキャプチャも、同じ回線を通ります。リモートのリースでツリー転送がクリティカルパスに乗っていると
ベンチマークが示したら、このアイデアを採番済みの項目へ昇格させます。そのステップレイテンシの
ベンチマークは、[BE-0538](BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark-ja.md) が提案しています。
