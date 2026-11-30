[English](BE-XXXX-http-sse-stream-events.md) · **日本語**

# BE-XXXX — http ステップで Server-Sent Events の応答を受け、届いたイベントを検査する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-XXXX](BE-XXXX-http-sse-stream-events-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **承認済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| トピック | 検証とカバレッジ |
<!-- /BE-METADATA -->

## はじめに

この項目は、`http` ステップが Server Sent Events（SSE）の応答を受けられるようにします。SSE の応答は、サーバーが接続を開いたままイベントを順に流す `text/event-stream` の本文です。ステップはストリームをイベントに分け、指定したイベントで読み終えます。読み取ったイベントの列は証跡に残します。

新しい `streamEvents` assertion は、どのイベントが、どの順で、何件届いたかを検査します。検査はすべて、保存した列に対する純粋な関数です。そのため Tier-2 の run / CI ゲートに載せられ、モデルの呼び出しも増えません。

## 動機

ストリームで返す Application Programming Interface（API）が増えています。生成 AI の応答、長い処理の進捗通知、ライブの更新が例です。最終的な本文だけでは、こうした API が仕様どおりに動いたかを判断できません。シナリオが知りたい点は次の表のとおりです。

| 知りたい点 | 内容 |
|---|---|
| 終わり方 | 終了を示す `done` が届き、`error` が混ざらなかったか |
| 順序 | イベントが決まった順に来たか |
| 連番 | 連番が増え続けたか |
| 件数 | ツールの呼び出し結果が何件あったか |

今の `http` ステップは、これらの問いに答えられません。応答を 1 回の `read()` で最後まで読む実装だからです（[`http.py`](../../bajutsu/common/orchestrator/actions/handlers/http.py)）。本文をイベントには分けません。

リクエスト全体の上限もありません。30 秒のタイムアウトは、ソケットの読み取り 1 回ごとに効きます。keepalive を送り続けるストリームは、サーバーが閉じるまで `read()` を開いたままにします。閉じないストリームは、ステップを止めたままにします。

今のシナリオには、SSE を受け取る構文がありません。既存の SSE のコード（`bajutsu/serve/operations/sse.py`）は、web UI のライブログ専用です。

ページ自身の通信も、この穴を埋めません。web の collector は、Playwright が `requestfinished` を発火した時点で exchange を記録します（[`web_network.py`](../../bajutsu/common/drivers/web_network.py)）。コードを読むかぎり、閉じない `EventSource` は exchange を 1 件も作りません。閉じるストリームは、イベントごとの到着時刻を持たない本文を 1 つ残します。実際に動くストリームでは確かめていないので、最初の作業単位で測ります。

**実装後に確かめられること：** チャット API を呼ぶシナリオは、`done` の到着と `error` の不在を assert できます。実行ディレクトリには、受け取ったイベントを収めた `events.json` が残ります。秘密情報はマスク済みです。失敗した実行でも、サーバーが送った列を正確に読めます。

Bajutsu の中心は、画面を操作して画面の表示を確かめることです。この項目は API のテストに一歩寄ります。ただし広がりは小さく収まります。`http`、`email`、`otp` の各ステップが、すでに UI の傍らでサービスを呼んでいるからです（[BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps-ja.md)、[BE-0046](../BE-0046-otp-email-steps/BE-0046-otp-email-steps-ja.md)）。この項目は、新しい種類のステップを加えません。UI を使わずにシナリオを動かす手段も加えません。

## 詳細設計

作業は 6 つの単位に分かれます。各単位は 1 つの関心を持ち、互いに重なりません。

### web の collector が持つ内容の測定

ローカルの 2 種類のストリーム（閉じないものと閉じるもの）に、それぞれ `EventSource` をつなぎます。そして `network.json` に何が残るかを記録します。確かめる点は、exchange が現れるかと、本文がすべてのイベントを持つかです。

結果は進捗に書きます。後続の項目がページの通信に `streamEvents` を使うかどうかは、この結果で決まります。

### `http` の `stream` ブロック

`http` ステップに、省略できる `stream` ブロックを加えます。この項目で使える値は `kind: sse` だけです。キーは、他のプロトコルに余地を残すために置きます。

```yaml
- http:
    method: POST
    url: https://api.example.test/v1/stream
    headers: { Content-Type: application/json, Accept: text/event-stream }
    body: '{"message":"hello"}'
    stream:
      kind: sse
      until: { event: done }
      idleTimeout: 90
      timeout: 600
    saveEvents: chat
```

| キーまたは規則 | 振る舞い |
|---|---|
| `until` | 最初に一致したイベントで読み取りを終えます。`event` と `data` のどちらか、または両方を指定できます。両方を指定したときは、両方の一致が必要です。どちらも持たない `until` は、読み込み時に失敗します。`until` を省略すると、サーバーがストリームを閉じるまで読みます。 |
| `until: { event: done }` | その名前のイベントで止まります。 |
| `until: { data: "[DONE]" }` | `data` の全体が指定した文字列に等しいイベントで止まります。すべてのイベントがデフォルトの名前 `message` を持ち、`data: [DONE]` で終わるストリームも扱えます。 |
| `timeout` | 必須の指定で、ステップ全体の上限です。上限のない待ちは、決定性の原則に反します。 |
| `idleTimeout` | 2 回のデータ受信の間隔の上限です。省略すると `timeout` と同じ値になります。 |
| `maxEvents`、`maxBytes` | 受け取るイベント数と総バイト数の上限です。デフォルト値は 10,000 イベントと 16 MiB です。正当にそれ以上を送るストリームでは、シナリオ側で上限を引き上げます。 |
| `status` | 応答のステータスを 1 回だけ検査します。指定した値と異なるステータスの応答は、ステップを失敗させます。キーを省略した場合は、2xx 以外の応答が失敗です。`stream` ブロックを持つステップで 2xx 以外の値を指定すると、読み込み時に失敗します。拒否される要求は、通常の `http` ステップで検査できるからです。 |
| メディアタイプ | content type のメディアタイプが `text/event-stream` でない応答は失敗です。照合では大文字小文字とパラメータを無視するので、`text/event-stream; charset=utf-8` の応答は通ります。 |
| `http.timeout`、`saveBody` | `stream` は、どちらも読み込み時に拒否します。`http.timeout` は [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait-ja.md) のステータス待ちです。ストリームは繰り返せず、生の本文には 1 つの値として保存する対象がありません。 |

#### 解釈と終了の条件

読み取りは、SSE のワイヤ形式に次の表のとおり従います。

| 要素 | 扱い |
|---|---|
| 空行 | イベントの区切り |
| `event`、`data`、`id`、`retry` | 読み取るフィールド |
| `:` で始まる行 | コメントとして破棄 |
| 連続する `data` 行 | 改行で連結 |
| `event` フィールドのないイベント | 名前は `message` |

読み取りは接続を 1 本だけ開き、再接続しません。したがって `Last-Event-ID` も送りません。再接続はクライアント側の挙動であり、テストが隠さず観測すべき対象だからです。

`until` に一致したイベントも保存する列に含まれ、列はどのイベントが一致したかを記録します。`include`、`exclude`、`order`、`count` は、一致したイベントも見ます。`monotonic` は、そのイベントを飛ばします。

| 結果 | ステップの扱い |
|---|---|
| `until` のイベントが届く | 成功。接続を閉じます |
| `until` を指定せず、サーバーがストリームを閉じる | 成功 |
| `until` が届く前に、サーバーがストリームを閉じる | 「`done` の前にストリームが終わった」として失敗 |
| `idleTimeout` 秒のあいだ 1 バイトも届かない | 失敗 |
| `timeout` を使い切る | 失敗 |
| 応答のステータスかメディアタイプが一致しない | イベントを読む前に失敗 |
| イベント数か総バイト数が `maxEvents` か `maxBytes` を超える | 失敗 |
| 実行がキャンセルされる | 通常のキャンセルを送出（[BE-0370](../BE-0370-graceful-run-cancel/BE-0370-graceful-run-cancel-ja.md)） |

読み取りはソケットを短い間隔に区切って読みます。そのため、キャンセルと時計の確認は、外部サービスを待つ他の処理と同じく、約 1 秒に 1 回です。

`maxEvents` と `maxBytes` の上限を超えると、ステップは失敗します。黙って切り捨てると、テストが数えたいイベントそのものを隠してしまうからです。

### `events.json` の証跡

`saveEvents: <name>` は、解釈したイベントの列を、実行中のシナリオの中で `<name>` の名前で保存します。ランナーは、シナリオが保存した列をすべて、`network.json` と同じ場所の `<sid>/events.json` に、名前をキーとして書きます。クラッシュ後にシナリオを再試行するときは、保存した列のない状態から始めます。各エントリは次の項目を持ちます。

- 位置（列の中の順番）
- イベント名
- `id`
- `data`
- リクエスト開始からの経過ミリ秒

経過時間は人が読む証跡です。この項目の assertion は経過時間を読みません。遅延の検査を入れると、判定が時間に左右されるからです。

ファイルは `network.json` と同じマスクを通ります。そのため、イベントの `data` にある秘密情報は、ディスクへの書き込み前に隠れます。マスクはファイルだけに掛かります。

`streamEvents` と `saveEventData` は、メモリ上のマスク前の列を読みます。`network.json` と `event` assertion が、すでに同じ分け方をしています。そのため、マスクされた値が誤った失敗や `[REDACTED]` の変数になることはありません。

失敗の原因が特定のイベントにあるのは、次の場合です。

| 原因 | 例 |
|---|---|
| 除外した名前 | 現れてはならない名前が現れた |
| 順序 | イベントの順が違った |
| 値 | 値が増えなかった |
| `data` の形 | JSON でないか、キーがない |

失敗のメッセージは、原因となったイベントの位置を示します。読む人は、`events.json` の対応するエントリを探せます。

保存する名前の重複は、次の表のとおり扱います。

| 状況 | 扱い |
|---|---|
| 静的に見える 2 つのステップが、同じ名前を書きうる | 読み込み時に失敗させます。この検査が比べるのは、`${...}` を含まない名前だけです。1 つの `if` ステップの `then` と `else` に分かれた組は、対象外です。1 回の実行が通る分岐は、片方だけだからです。 |
| `forEach` の中の `http` ステップのように、実行時に同じ名前へ 2 回目を書く | 先の列を上書きせず、ステップを失敗させます。上書きすると、証跡が黙って消えるからです。 |
| 名前に `${...}` を埋め込む | ループの中のステップは、反復ごとに別の名前で 1 つずつ列を保存できます。埋め込みのある名前は、実行時にだけ検査します。 |

### `streamEvents` assertion

新しい assertion は、保存した列を名前で読みます。名前を `streamEvents` にする理由は、`event` assertion（[BE-0048](../BE-0048-behavioral-protocol-assertions/BE-0048-behavioral-protocol-assertions-ja.md)）がすでに「アプリが送った分析イベント」を意味しているからです。似た名前は混同を招きます。

```yaml
- assert:
    - streamEvents: { from: chat, include: [done], exclude: [error], order: [start, done] }
    - streamEvents: { from: chat, name: result, count: { atLeast: 1 } }
    - streamEvents: { from: chat, name: delta, monotonic: seq }
```

| キー | 検査の内容 |
|---|---|
| `include`、`exclude` | 現れるべきイベント名と、現れてはならないイベント名を並べます。 |
| `order` | この相対順で現れるべき名前を並べます。間に他のイベントが挟まってもかまいません。並べた名前が 1 つでも現れなければ失敗します。 |
| `count` | 既存の個数の比較（`equals`、`atLeast`、`atMost`）をそのまま使います。`name` がなければ保存した全イベントを数え、`name` があればその名前のイベントだけを数えます。 |
| `monotonic` | 検査対象のイベントの `data` にある JSON を読み、指定したキーの数値が厳密に増え続けることを求めます。 |

`monotonic` の検査対象は、`name` を指定しない場合はすべてのイベント、指定した場合はその名前のイベントだけです。どちらの場合も、`until` に一致したイベントは飛ばします。キーは `parseJson`（[BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step-ja.md)）と同じパスの文法です。次の場合、assertion は失敗します。

| 場合 | 理由 |
|---|---|
| 検査対象のイベントの `data` が JSON でない | 数値を読めないため |
| 検査対象のイベントにキーがない | 数値を読めないため |
| 検査対象のイベントのキーの値が数値でない | 大小を比較できないため |
| 検査対象のイベントが 1 つもない | `name` の綴りを間違えて何にも一致しないまま通る事態を防ぐため |

`until` に一致したイベントは、`[DONE]` のような JSON でない終了の印を持つことがよくあります。そのイベントを飛ばすので、すべてのイベントが `message` のストリームでも、連番を検査できます。飛ばすのは、この 1 件だけです。ほかの検査対象のイベントの `data` が JSON でなければ、assertion は失敗します。

`name` で絞る指定は、`until` が一致しない終了の印に役立ちます。別のイベント名が付いた印は、検査対象になりません。

どのステップも保存していない `from` の名前は、空の列として扱わず、assertion を失敗させます。

条件を 1 つも持たない指定は、読み込み時に失敗させます。対象は次の 2 つです。

| 対象 | 条件 |
|---|---|
| `from` だけの assertion | `include`、`exclude`、`order`、`count`、`monotonic` のいずれも持たない |
| `name` だけの指定 | `count` も `monotonic` も持たない |

`event` assertion が少なくとも 1 つの条件を求める規則と同じ考え方です。

assertion はメモリ上の保存した列だけを読むので、同じ列からは常に同じ判定が出ます。

### 後のステップでのイベントの data

`saveEventData` キーは、一致するイベント 1 件の `data` を変数に保存します。たとえば `saveEventData: { event: done, which: last, var: finalData }` と書くと、値は `vars.finalData` に入ります。`which` キーは、最初と最後のどちらの一致を取るかを選びます。後続の `parseJson` ステップ（[BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step-ja.md)）が、保存した値から個々の値を取り出します。この経路は、`${...}` の中でイベントを参照する式の文法を足しません。該当するイベントがなければ、ステップは失敗します。

### ドキュメントとデモ

シナリオのドキュメントを英語と日本語で更新し、ローカルの SSE サーバーを使うデモを加えます。

テストは、標準ライブラリで作ったローカルの SSE サーバーに対して動かすので、外部のネットワークを必要としません。結果の表の各行と、`streamEvents` の各演算子を網羅します。さらにミューテーションの確認で、修正を戻すと各テストが失敗することを確かめます。

### 対象外

**WebSocket への対応：** 別の項目で扱います。`stream.kind` のキーを共有して、2 つの形をそろえます。

**再接続と、`retry` フィールドがタイミングに与える効果：** この項目では扱いません。

**ページ自身の `EventSource` の通信を `network.json` に取り込むこと：** 最初の単位で、collector がすでにどこまで持っているかを測ります。「十分」と分かれば、後続の項目で、その通信にも `streamEvents` を使えます。

**ストリームを受ける `http` ステップの codegen：** 今のすべての `http` ステップと同じく、エラーにはしません。codegen の汎用の `// TODO: unsupported step` コメントのままにします。`http` にラベルつきのコメントを出す変更は別に扱います。

## 検討した代替案

| 代替案 | 採らない理由 |
|---|---|
| UI 経由で、画面に出た文字を検査する | 画面に出るのはストリームの結果であり、ストリームそのものではありません。ページが握りつぶす `error` イベントや、ページが隠すイベントの順は、見えないままです。 |
| フックで外部のスクリプトを動かす | 送受信と検査がシナリオと証跡の外に出て、マスクも効かなくなります。 |
| ページの通信を `network.json` だけで検査する | collector がストリームを十分に持っていれば、ページ自身の通信には使えます。十分かは最初の単位で測ります。ただし、準備のリクエストのようなシナリオ自身の呼び出しには使えません。この項目を置き換えず、補い合う関係です。 |
| 別の `sse` ステップを作る | `http` のメソッド、Uniform Resource Locator（URL）、ヘッダー、本文、ステータスの各フィールドを複製します。`stream` ブロックなら、リクエストのモデルが 1 つで済みます。 |
| `event` を拡張してストリームのイベントも扱う | 2 つは、出どころも意味も照合するデータも違います。名前を共有すると、両者の区別があいまいになります。 |

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [ ] 閉じないイベントストリームと閉じるイベントストリームについて、web の collector が持つ内容を測り、結果をここに記録する。
- [ ] `stream` ブロックと読み込み時の検査、上限つきの SSE の読み取りを加える。
- [ ] `saveEvents` と名前の重複の検査を加え、マスクを通して `events.json` を書く。
- [ ] `streamEvents` assertion を加える。
- [ ] `saveEventData` を加える。
- [ ] シナリオのドキュメントを英語と日本語で更新し、ローカルの SSE サーバーを使うデモを加える。

## 参考

| 項目 | この項目との関係 |
|---|---|
| [BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps-ja.md) | この項目が拡張する `http` ステップ |
| [BE-0046](../BE-0046-otp-email-steps/BE-0046-otp-email-steps-ja.md) | サービスを呼ぶステップの先例である `email` と `otp` のステップ |
| [BE-0048](../BE-0048-behavioral-protocol-assertions/BE-0048-behavioral-protocol-assertions-ja.md) | 取得した通信に対する `event` assertion |
| [BE-0027](../BE-0027-mock-server-external/BE-0027-mock-server-external-ja.md) | WebSocket を対象の例に挙げる、保留中の外部モックサーバー |
| [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait-ja.md) | `stream` が拒否する、ステップ単位の `timeout` |
| [BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step-ja.md) | 保存したイベントの data から値を取り出す `parseJson` ステップ |
| [BE-0370](../BE-0370-graceful-run-cancel/BE-0370-graceful-run-cancel-ja.md) | 読み取りが実行のキャンセルに従う仕組み |
| [BE-0297](../BE-0297-codegen-xcuitest-dsl-coverage/BE-0297-codegen-xcuitest-dsl-coverage-ja.md) | codegen が出力できない構文を扱う方法 |
| [`web_network.py`](../../bajutsu/common/drivers/web_network.py) | web のネットワーク collector |
