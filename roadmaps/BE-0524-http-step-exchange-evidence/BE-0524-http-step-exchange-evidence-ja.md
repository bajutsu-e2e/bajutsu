[English](BE-0524-http-step-exchange-evidence.md) · **日本語**

# BE-0524 — `http` ステップの送受信を run の証跡に残す

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0524](BE-0524-http-step-exchange-evidence-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0524") |
| 実装 PR | [#2666](https://github.com/bajutsu-e2e/bajutsu/pull/2666) |
| トピック | 検証とカバレッジ |
| 関連 | [BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps-ja.md)、[BE-0048](../BE-0048-behavioral-protocol-assertions/BE-0048-behavioral-protocol-assertions-ja.md)、[BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction-ja.md)、[BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary-ja.md)、[BE-0348](../BE-0348-absolute-timestamp-recording/BE-0348-absolute-timestamp-recording-ja.md)、[BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait-ja.md)、[BE-0444](../BE-0444-multi-target-evidence-per-target-folders/BE-0444-multi-target-evidence-per-target-folders-ja.md)、[BE-0472](../BE-0472-eval-step-value-operations/BE-0472-eval-step-value-operations-ja.md) |
<!-- /BE-METADATA -->

## はじめに

`http` ステップは、Hypertext Transfer Protocol（HTTP）でリクエストを送りますが、その送受信を何も残しません。失敗したステップの理由は `http: expected status 200, got 403` だけで、run のディレクトリには、URL もヘッダも応答本文も残りません。本項目は、`http` ステップごとのリクエストとレスポンスを、シナリオの `network.json` の 1 件として記録します。このファイルには、テスト対象アプリの通信がすでに入っています。記録は、ほかのネットワーク項目と同じマスクを通します。レポートでは、ステップの行から見られます。

## 動機

シナリオは、テストデータの準備、webhook の起動、後続のステップで使う値の取得、API の応答の確認に `http` ステップを使います。このステップが CI で失敗したとき、まず知りたいのは、ランナーが何を送り、何が返ったかです。いまの run は、どちらにも答えられません。

- ステップは、状態コードと本文をメモリに読み、残りを捨てます（`bajutsu/common/orchestrator/actions/handlers/http.py`）。
- `network.json` に入るのは、アプリ自身の通信だけです。シナリオ中にコレクターが観測した通信、または Playwright が報告した通信を指します。ステップの通信は、コレクターを通りません。
- `scenario.yaml` が持つのは `${vars.*}` を補間する前の定義です。実際に送った値は復元できません。
- [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait-ja.md) の `timeout` を使うと、ステップはリクエストを繰り返します。何回送ったかも、最後の応答が何だったかも、run には残りません。

読み手は、呼び出しを手で再現するしかありません。時刻に依存するデータや、CI だけが持つ資格情報が絡むと、再現は難しくなります。証跡の不揃いも残ります。[BE-0048](../BE-0048-behavioral-protocol-assertions/BE-0048-behavioral-protocol-assertions-ja.md) により、アプリが観測できる契約は、run が確かめる対象になりました。同じサービスに対するランナー自身の呼び出しだけが、run に現れない通信です。

本項目の出荷後は、失敗した `http` ステップの行を `report.html` で開くと、状態コード、所要時間、マスク済みの応答本文の先頭が見えます。同じ交換が、`source: "step"` つきで `network.json` にも残ります。URL やヘッダに `${secrets.*}` の値を含むステップを実行しても、その値の平文は run のディレクトリのどこにも残りません。

## 詳細設計

### ステップの交換とは

`http` ステップは、1 回の実行ごとに 1 件の `NetworkExchange`（`bajutsu/common/evidence/network/network_exchange.py`）を、シナリオの `network.json` に残します。モデルには、任意のフィールドが 8 種類加わります。ページの交換はこれらを設定しないので、既存のファイルの形は変わりません。

| フィールド | 意味 |
|---|---|
| `source` | `http` ステップが行った交換は `"step"`。無ければアプリ自身の通信 |
| `stepIndex` | このリクエストが属するステップ結果の `index`（マニフェストの記録どおり） |
| `phase` | `setup` または `cleanup` にある `http` ステップで設定。メインのステップでは無し |
| `attempts` | ステップが送ったリクエストの回数。2 回以上送ったときだけ設定 |
| `error` | 応答が得られなかった理由。`status` が無いときだけ設定 |
| `bodyTruncated`、`responseBodyBytes`、`responseBodySha256` | 保存した本文が省いたもの（本文の規則を参照） |

各フェーズはステップ結果を 0 から数えるので、`stepIndex` だけでは一意になりません。

記録の例を示します。

```json
{
  "source": "step",
  "stepIndex": 3,
  "method": "POST",
  "url": "https://api.example.test/v1/items",
  "status": 201,
  "requestHeaders": { "Authorization": "[REDACTED]", "Content-Type": "application/json" },
  "requestBody": "{\"name\":\"fixture-1\"}",
  "responseHeaders": { "Content-Type": "application/json" },
  "responseBody": "{\"id\":\"…\"}",
  "startedAt": 1764200000.12,
  "durationMs": 412
}
```

`startedAt` は、絶対的な壁時計の時刻です。ステップ自身の開始時刻と同じ基準を使います（[BE-0348](../BE-0348-absolute-timestamp-recording/BE-0348-absolute-timestamp-recording-ja.md)）。記録器は、コレクターの記録と同じ単調時計の時刻を付けます。壁時計の時刻への変換（`received + wall_offset_s - duration`）は、`_write_network` の既存の処理だけが行います。応答が得られなかったリクエストは、`status` を持たず、`error` の文字列を持つ記録になります。レポートのネットワークパネルは、`error` をすでに表示できます。

### 記録は常に行う

ステップは、run がネットワーク証跡を求めたかどうかにかかわらず、交換を記録します。`--network` が制御するのは、アプリの通信の取得です。ステップは、シナリオの作者が明示的に書いたリクエストなので、記録を省いても何も節約できません。どちらかの出所に記録があれば、シナリオの `network.json` を書きます。両方の出所の記録は同じファイルに入り、`startedAt` の順に並びます。

シナリオは複数のターゲットを宣言できます。その場合、run はターゲットのフォルダーごとに `network.json` を 1 つ書き、シナリオ直下にはファイルを書きません。`http` ステップはターゲットに紐づかないので、交換は主ターゲットの `network.json` に入ります。

### 交換をパイプラインへ渡す方法

ステップのハンドラーは、すべて同じシグネチャを共有しており、そのシグネチャは何も返しません。ステップのフェーズも、結果の `index` も受け取りません。そのため、ハンドラーのシグネチャは変えません。

代わりに、ラン・ループが、シナリオごとにステップの交換の記録器を持ちます。ループは、各ステップの結果に `index` を割り当てており、実行中のフェーズも知っています。ループは、`http` ステップを振り分ける前に、フェーズと `index` を記録器に渡します。ハンドラーは、`bajutsu/common/drivers/tracing.py` が同じ問題に使っている `ContextVar` を通して、記録器を見つけます。ワーカーのスレッドはそれぞれの文脈を持つので、`workers > 1` で並行して動く 2 つのシナリオが記録器を共有することはありません。REPL のようにラン・ループを持たない呼び出し側には記録器が無く、何も記録しません。`http` のハンドラーは交換を記録器に加え、記録器が `phase` と `stepIndex` を付けます。シナリオが終わると、パイプラインは記録器を読み、その記録をコレクターの交換と一緒に書き込み側の入口へ渡します。

変更は、ラン・ループ、`http` のハンドラー、パイプラインの中に収まります。ほかのハンドラーは、記録器に触れません。

### 繰り返したリクエスト

`timeout` を指定したステップは、最後のリクエストの 1 件だけを残し、`attempts` に送った回数を入れます。すべての試行を残すと、待機のあいだ、1 秒に約 1 件がファイルに入ります。それ以前の応答は、通常、期待と異なる状態コードという同じ情報しか持ちません。期限が切れたときは、最後の応答か最後のエラーが記録になります。

### 本文

マスクは、本文を短くするどの処理よりも先に行います。本文を途中で切ると、値全体に一致させるマスクをすり抜ける秘密が出かねません。そこで書き込み側は、全文をマスクしてから切ります。バイナリの判定（UTF-8 の復号）は `redact_exchange` の前に行い、テキストの本文は文字列のままマスクに渡します。切り詰めとハッシュは、書き込み側の新しい段として、`redact_exchange` の後に行います。

- **上限**：UTF-8 で符号化した長さが 64 KiB を超える本文は、先頭の 64 KiB のバイト列に、文字の境界で切り詰めます。`bodyTruncated` を `true` にします。`responseBodyBytes` には、切る前のマスク済みの本文を符号化した長さを入れます。この段で測れるのは、その長さだからです。上限は本項目では固定の定数です。設定可能にする作業は、後の項目に回します。
- **ハッシュ**：`responseBodySha256` は、テキストの本文にだけ付きます。マスク後で切り詰め前の文字列のハッシュです。元の本文のハッシュを残すと、エントロピーの低い秘密に対して推測を試せてしまいます。そのため、ハッシュはマスクの後に取ります。
- **バイナリ**：UTF-8 として復号できない本文は、保存せず、ハッシュも付けません。記録が持つのは `responseBodyBytes` だけです。生のバイト列はマスクできないので、そのハッシュは、ハッシュの項が退けた推測の足がかりと同じになります。いまのステップは、置換文字で復号します。`saveBody` はこの寛容な復号を保つので、どのシナリオの変数も変わりません。厳密な復号は記録器だけが行い、記録に何を保存するかだけを決めます。

### マスク

記録は `RunArtifactWriter.write_exchanges` を通します。[BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary-ja.md) が、交換を書く唯一の入口にした、書き込み側の入口です。そのため、設定された `redact.headers` と `redact.fields`、既知の `${secrets.*}` の値（一般的なエンコードを含む）、[BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction-ja.md) の既定の資格情報ヘッダー、資格情報の形のパターンが、これらの記録にも、アプリの通信と同じように効きます。URL は補間後の形で保存するので、クエリ文字列の中の秘密もマスクされます。`redact_exchange` は、自由なテキストとして消すキーに `error` を加えます。ステップの失敗の文面が URL を引用することがあるためです。

ステップが**受け取る**資格情報だけは、これらの規則が届かない秘密です。`POST /oauth/token` の応答に入った不透明なアクセストークンは、設定した名前にも、既知の `${secrets.*}` の値にも、資格情報の形にも一致しません。そこで、リクエストに `${secrets.*}` の値を含んだ `http` ステップは、応答本文をシナリオの `DerivedSecrets`（[BE-0472](../BE-0472-eval-step-value-operations/BE-0472-eval-step-value-operations-ja.md)）に登録します。いまは `saveBody` が何も登録せず、`parseJson` は秘密の入力からしか秘密を伝えないので、`http` ステップで連鎖が途切れています。登録すれば、マスクは、この記録でも、シナリオが書くほかのすべてでも、本文を隠します。

失敗の理由の文面は変えません。応答本文は交換だけに入れます。理由は、交換より多くの書き込み先を通るためです。

### レポート

レポートは、ネットワークパネルで `network.json` をすでに表示しており、ヘッダーと本文も含みます。ステップの交換は、変更なしでそこに現れます。本項目が足すのは、ステップの行からのリンクです。(`phase`、`stepIndex`) の組に対応する交換を持つステップの行は、状態コード、所要時間、マスク済みの応答本文の先頭数行を示し、行を開くと、対応するパネルの記録が開きます。

### `network.json` の読み手

上のネットワークパネルはすべての記録をそのまま表示します。それとは別に、`source: "step"` の扱いを決める箇所は 4 つです。はじめの 3 つはこのファイルを読み、4 つ目はコレクターの生の交換を読みます。

- **エンドポイントのカバレッジ**は、観測したエンドポイントと、スイートが検証するエンドポイントを比べます。ランナーが検証用のサービスに行った呼び出しは、アプリのエンドポイントではありません。そのため、カバレッジはステップの記録を読み飛ばします。
  カバレッジは、このファイルを 2 つの読み手で読みます。`read_exchanges`（`bajutsu/analysis/coverage/`）と、`serve` 用の `read_exchanges_via_store`（`bajutsu/serve/operations/coverage/`）です。
  読み飛ばしは、両方が呼ぶ 1 つの補助関数に置きます。そのため、2 つの見え方が食い違いません。
- **トレースのタイムライン**は、`network.json` のすべての記録を、イベントの一覧に混ぜます。ステップの記録も残し、ステップの通信と分かる印を付けます。
- **レポートの Result 表**は、すべての記録をステップの行に混ぜます。`source: "step"` の記録は読み飛ばします。ステップの行が自身の要約で示すためです。セットアップやクリーンアップの交換は、主なタイムラインに載せません。
- **`request` と `responseSchema` の assertion** は、ファイルではなく、コレクターの生の交換を読みます。ステップの交換を引き続き無視します。そのため、ステップを実行したことで一致件数が変わりません。assertion にステップの交換を `source` で選んで見せる作業は、別の項目とします。

### 最優先原則との関係

| 原則 | 本設計での守り方 |
|---|---|
| 合否の判定にモデルを使わない | モデルを使わない。合否は assertion とステップの結果から決まる |
| 決定性 | 記録は待機を足さず、ステップの結果を変えない |
| アプリ非依存 | ステップもファイル形式も、どの対象でも同じ |

### 作業手順

| # | 作業 | 完了条件 | 前提 |
|---|---|---|---|
| 1 | モデルにフィールドを追加 | ページの交換は従来どおりに直列化され、`error` を持つステップの交換も往復できる | なし |
| 2 | ラン・ループに交換の記録器を追加し、`http` ステップで交換を取得（`attempts` とエラーを含み、記録器だけが本文を厳密な UTF-8 として復号し、テキストは文字列のまま保ち、復号できないときはバイト数だけを記録する。`saveBody` は寛容な復号を保つ） | 記録器が正しい `phase` と `stepIndex` を付け、代役のサーバーで成功、状態コードの不一致、タイムアウト、接続拒否の交換が見える | 1 |
| 3 | ステップの交換を、書き込み側の入口を通してシナリオの `network.json`（複数ターゲットのシナリオでは主ターゲットのファイル）に統合し、記録を常時有効にする。`redact_exchange` の後で、切り詰めとハッシュを行い、`redact_exchange` が `error` をマスクする。秘密を送ったステップの応答本文を `DerivedSecrets` に登録する | `--network` なしの run でもファイルが書かれ、`${secrets.*}` の値もそれと引き換えに受け取ったトークンも平文で現れず、ステップとコレクターの記録が 1 つの `startedAt` の順に並ぶ | 2 |
| 4 | 読み手に `source` を教え、ステップの行の要約を追加 | カバレッジが両方の読み手でステップの記録を読み飛ばし、Result 表も読み飛ばし、失敗したステップの行にマスク済みの本文の先頭が出る | 3 |
| 5 | 日英の文書を更新 | `docs/scenarios.md`、`docs/architecture.md` と日本語版が、記録を説明する | 4 |

## 検討した代替案

| 代替案 | 採用しなかった理由 |
|---|---|
| 本文を変数に保存し、`afterScenario` フックから書き出す | フックには変数が渡らず、`BAJUTSU_RUN_ID` や `BAJUTSU_VERDICT` などの環境変数が少し渡るだけ。書いた内容は、マスクの境界の外に出る |
| 別ファイル `http.json` に書く | 同じ形のデータのために、レポートのパネルとカバレッジの読み手が、それぞれ 2 本目の経路を持つ |
| `--network` を付けたときだけ記録する | ステップは明示的なリクエストで、失敗したステップが最も必要とするのは、その記録 |
| `timeout` 待機のすべての試行を記録する | 待機のあいだ 1 秒に 1 件が入り、重要な記録が埋もれる。最後の応答と回数で、有用な部分は足りる |
| 応答本文を失敗の理由に入れる | 理由は、交換より多くの書き込み先を通る。マスクが責任を持つ場所は、交換 1 か所 |

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] モデルのフィールド
- [x] `http` ステップでの取得
- [x] 書き込み側の入口を通した `network.json` への統合
- [x] 読み手とステップの行の要約
- [x] 日英の文書

ログ：

- [#2666](https://github.com/bajutsu-e2e/bajutsu/pull/2666)、2026-11-30：各 `http` ステップの交換を、書き込み側の入口を通して `network.json` に記録しました。マスクのあとに行う切り詰めとハッシュ、秘密を含む要求の応答本文の登録、カバレッジとレポートの読み手、日英の文書もあわせて追加しました。

## 参考

| 項目 | 本項目との関係 |
|---|---|
| [BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps-ja.md) | `http` ステップの起点 |
| [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait-ja.md) | 繰り返しのリクエストを本項目が要約する `timeout` 待機 |
| [BE-0048](../BE-0048-behavioral-protocol-assertions/BE-0048-behavioral-protocol-assertions-ja.md) | アプリの交換を読むネットワークの assertion |
| [BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction-ja.md) | 資格情報ヘッダーの既定のマスク |
| [BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary-ja.md) | すべての交換が通る書き込み側の入口 |
| [BE-0348](../BE-0348-absolute-timestamp-recording/BE-0348-absolute-timestamp-recording-ja.md) | ステップの交換が共有する絶対時刻 |
| [BE-0444](../BE-0444-multi-target-evidence-per-target-folders/BE-0444-multi-target-evidence-per-target-folders-ja.md) | 複数ターゲットのシナリオが書く、ターゲットごとの証跡フォルダー |
| [BE-0472](../BE-0472-eval-step-value-operations/BE-0472-eval-step-value-operations-ja.md) | 受け取った資格情報を登録する `DerivedSecrets` |
