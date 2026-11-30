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

この項目は、`http` ステップが Server-Sent Events（SSE）の応答を受けられるようにします。SSE は、サーバーが
接続を開いたままにして、イベントを順に流す `text/event-stream` の本文です。ステップはストリームをイベントに
分け、指定したイベントで読み終え、イベントの列を証跡に残します。新しい `streamEvents` assertion は、どの
イベントが、どの順で、何件届いたかを検査します。検査はすべて、保存した列に対する純粋な関数です。そのため
Tier-2 の run / CI ゲートに載せられ、モデルの呼び出しも増えません。

## 動機

ストリームで返す API が増えています。生成 AI の応答、長い処理の進捗通知、ライブの更新が例です。最終的な
本文だけでは、こうした API が正しく動いたかを判断できません。シナリオが知りたいのは、終わりを示す `done`
が届いたか、`error` が混ざっていないか、イベントが決まった順に来たかです。連番が増え続けたか、ツールの
呼び出し結果が何件あったかも知りたい点です。

今の `http` ステップは、これらに答えられません。応答を 1 回の `read()` で最後まで読むため
（[`http.py`](../../bajutsu/common/orchestrator/actions/handlers/http.py)）、本文をイベントに分けません。
リクエスト全体の上限はありません。30 秒のタイムアウトは、ソケットの読み取り 1 回ごとに効きます。keepalive を
送り続けるストリームは、サーバーが閉じるまで `read()` を開いたままにします。閉じないストリームは、ステップを
止めたままにします。今のシナリオには、SSE を受け取る構文がありません。既存の SSE のコード
（`bajutsu/serve/operations/sse.py`）は、web UI のライブログにだけ使われています。

ページ自身の通信も、この穴を埋めません。web の collector は、Playwright が `requestfinished` を発火した
ときに exchange を記録します（[`web_network.py`](../../bajutsu/common/drivers/web_network.py)）。コードを読む
かぎり、閉じない `EventSource` は exchange を 1 件も作りません。閉じるストリームは、イベントごとの到着時刻を
持たない本文を 1 つ残します。生きたストリームでは確かめていないため、最初の作業単位で測ります。

**出荷後に確かめられること：** チャット API を呼ぶシナリオが、`done` が届き `error` が届かなかったことを
assert します。実行ディレクトリには、受け取ったイベントを秘密情報のマスク済みで収めた `events.json` が残り、
失敗した実行でも、サーバーが送った列を正確に読めます。

Bajutsu の中心は、画面を操作して画面の表示を確かめることです。この項目は
API のテストに一歩寄ります。ただし広がりは小さく収まります。`http` ステップと `email` と `otp` のステップ
（[BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps-ja.md)、
[BE-0046](../BE-0046-otp-email-steps/BE-0046-otp-email-steps-ja.md)）が、すでに UI の傍らでサービスを呼んで
いるからです。この項目は、新しい種類のステップも、UI を使わずにシナリオを動かす手段も加えません。

## 詳細設計

作業は 6 つの単位に分かれます。各単位は 1 つの関心を持ち、互いに重なりません。

### web の collector が持つ内容の測定

ローカルで、閉じないストリームと閉じるストリームのそれぞれに `EventSource` をつなぎます。そして `network.json`
に何が残るかを記録します。確かめるのは、exchange が現れるか、本文がすべてのイベントを持つかです。結果は進捗に
書きます。後続の項目がページの通信に `streamEvents` を使うかどうかは、この結果で決まります。

### `http` の `stream` ブロック

`http` ステップに、省略できる `stream` ブロックを加えます。この項目で使える値は `kind: sse` だけです。キーは
他のプロトコルに余地を残すために置きます。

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

- `until` は、最初に一致したイベントで読み取りを終えます。`event` と `data` のどちらか、または両方を指定でき、
  両方を指定したときは両方が一致する必要があります。どちらも持たない `until` は、読み込み時に失敗します。`until: { event: done }` は、その名前のイベントで止まります。
  `until: { data: "[DONE]" }` は、`data` の全体が指定した文字列に等しいイベントで止まります。すべてのイベントが
  既定の名前 `message` を持ち、`data: [DONE]` で終わるストリームも、これで扱えます。`until` を省略すると、
  サーバーがストリームを閉じるまで読みます。
- `timeout` は必須で、ステップ全体の上限です。上限のない待ちは、決定性の原則に反します。
- `idleTimeout` は、2 回のデータの受信の間隔の上限です。省略すると `timeout` と同じ値になります。
- `maxEvents` と `maxBytes` は、受け取るイベント数と総バイト数の上限です。既定値は 10,000 イベントと 16 MiB
  です。正当にそれ以上を送るストリームでは、シナリオ側で上限を引き上げます。
- `status` は、応答のステータスを 1 回だけ検査します。応答のステータスが `status` と異なる場合、または `status`
  を省略したときに 2xx でない場合は、ステップを失敗させます。content type のメディアタイプが
  `text/event-stream` でない場合も失敗です。照合では大文字小文字とパラメータを無視するので、
  `text/event-stream; charset=utf-8` の応答は通ります。`stream` ブロックを持つステップで 2xx 以外の `status` を指定すると、読み込み時に失敗します。
  拒否される要求は、通常の `http` ステップで検査できます。
- `stream` は、`http.timeout`（[BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait-ja.md) のステータス待ち）と
  `saveBody` を、読み込み時に拒否します。ストリームは繰り返せず、生の本文には 1 つの値として保存する対象が
  ないからです。

#### 解釈と終了の条件

読み取りは、SSE のワイヤ形式に従います。空行がイベントの区切りです。`event`、`data`、`id`、`retry` の各
フィールドを読み、`:` で始まる行はコメントとして捨てます。`data` 行が続くときは、改行でつなぎます。`event`
フィールドのないイベントの名前は `message` です。

読み取りは接続を 1 本だけ開き、再接続しません。したがって `Last-Event-ID` も送りません。再接続はクライアント側の
挙動であり、テストが隠さず観測すべきものだからです。

`until` に一致したイベントも、保存する列に含まれます。そのため `include` と `count` は、そのイベントも見ます。

| 結果 | ステップの扱い |
|---|---|
| `until` のイベントが届く | 成功とし、接続を閉じる |
| `until` を指定せず、サーバーがストリームを閉じる | 成功とする |
| `until` が届く前に、サーバーがストリームを閉じる | 「`done` の前にストリームが終わった」として失敗 |
| `idleTimeout` 秒のあいだ 1 バイトも届かない | 失敗とする |
| `timeout` を使い切る | 失敗とする |
| 応答のステータスかメディアタイプが一致しない | イベントを読む前に失敗する |
| イベント数か総バイト数が `maxEvents` か `maxBytes` を超える | 失敗とする |
| 実行がキャンセルされる | 通常のキャンセルを送出する（[BE-0370](../BE-0370-graceful-run-cancel/BE-0370-graceful-run-cancel-ja.md)） |

読み取りはソケットを短い間隔に区切って読みます。そのため、キャンセルと時計の確認は、外部サービスを待つ他の
待ちと同じく、約 1 秒に 1 回行います。`maxEvents` と `maxBytes` の上限を守らせ、上限を超えるとステップを失敗
させます。黙って切り捨てると、テストが数えたいイベントそのものを隠してしまうからです。

### `events.json` の証跡

`saveEvents: <name>` は、解釈したイベントの列を `<name>` の名前で保存します。実行は、保存した列をすべて 1 つの
`events.json` に、名前をキーとして書きます。各エントリには、位置、イベント名、`id`、`data`、リクエスト開始
からの経過ミリ秒を持たせます。経過時間は人が読む証跡です。この項目の assertion はこの値を読みません。
遅延の検査を入れると、判定が時間に左右されるからです。

ファイルは `network.json` と同じマスクを通すので、イベントの `data` にある秘密情報は、ディスクに届く前に
隠れます。マスクはファイルだけに掛かります。`streamEvents` と `saveEventData` は、メモリ上のマスク前の列を読みます。
`network.json` と `event` assertion がすでに使っている分け方と同じです。そのため、マスクされた値が誤った失敗や
`[REDACTED]` の変数になることはありません。失敗の原因が特定のイベントにある場合（現れてはならない名前が現れた、順が違った、値が増えなかった、`data` が JSON でないかキーがない）は、メッセージがそのイベントの位置を示します。読む人は、`events.json` の対応するエントリを探せます。2 つのステップが書きうる名前は、両方のステップが静的に見える場合、読み込み時に失敗させます。`forEach` の中の
`http` ステップのように、実行時に同じ名前へ 2 回目を書く場合は、先の列を上書きせず、ステップを失敗させます。
上書きすると、証跡が黙って消えるからです。名前には `${...}` を埋め込めるので、ループの中のステップは、2 回目の
書き込みで失敗せず、反復ごとに別の名前で 1 つずつ列を保存できます。読み込み時の検査は、`${...}` を含まない名前だけを比べます。
埋め込みのある名前は、実行時にだけ検査します。

### `streamEvents` assertion

新しい assertion は、保存した列を名前で読みます。名前を `streamEvents` にするのは、`event` assertion
（[BE-0048](../BE-0048-behavioral-protocol-assertions/BE-0048-behavioral-protocol-assertions-ja.md)）がすでに
「アプリが送った分析イベント」を意味しており、似た名前は混同を招くからです。

```yaml
- assert:
    - streamEvents: { from: chat, include: [done], exclude: [error], order: [start, done] }
    - streamEvents: { from: chat, name: result, count: { atLeast: 1 } }
    - streamEvents: { from: chat, name: delta, monotonic: seq }
```

- `include` と `exclude` は、現れるべきイベント名と、現れてはならないイベント名を並べます。
- `order` は、この相対順で現れるべき名前を並べます。間に他のイベントが挟まってもかまいません。
- `name` と `count` は、既存の個数の比較（`equals`、`atLeast`、`atMost`）をそのまま使います。
- `monotonic` は、検査対象のイベント（`name` を指定した場合は、その名前のイベントだけ）の `data` にある JSON を
  読み、指定したキーの数値が厳密に増え続けることを求めます。キーは `parseJson`
  （[BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step-ja.md)）と同じパスの文法です。検査対象のイベントの
  `data` が JSON でない場合と、キーがない場合は、assertion が失敗します。検査対象のイベントが 1 つもない列でも失敗するので、`name` の
  綴りを間違えて何にも一致しないまま通ることはありません。`name` で絞れば、JSON でない終了の印に別のイベント名が付いたストリームでも通ります。
  すべてのイベントが `message` のストリームでは、`until` に一致したイベントも保存されます。そのため、`message` に
  対する `monotonic` は、そのイベントで失敗します。

どのステップも保存していない `from` の名前は、assertion を失敗させます。空の列としては扱いません。`from` だけを持ち、`include`、`exclude`、`order`、`count`、`monotonic` のいずれも持たない assertion は、読み込み時に失敗します。
`event` assertion が少なくとも 1 つの条件を求める規則と同じです。`count` も `monotonic` も持たない `name` も、読み込み時に失敗します。

assertion はメモリ上の保存した列だけを読むので、同じ列からは常に同じ判定が出ます。

### 後のステップでのイベントの data

`saveEventData: { event: done, which: last, var: finalData }` は、一致する最初または最後のイベントの `data` を
`vars.finalData` に保存します。後続の `parseJson` ステップ
（[BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step-ja.md)）が、そこから個々の値を取り出します。
この経路は、`${...}` の中でイベントを参照する式の文法を足しません。該当するイベントがなければ、ステップは
失敗します。

### ドキュメントとデモ

シナリオのドキュメントを英語と日本語で更新し、ローカルの SSE サーバーを使うデモを加えます。

テストは、標準ライブラリで作ったローカルの SSE サーバーに対して動かすので、外部のネットワークを必要と
しません。結果の表の各行と、`streamEvents` の各演算子を網羅します。さらにミューテーションの確認で、修正を
戻すと各テストが失敗することを確かめます。

### 対象外

- WebSocket への対応です。別の項目で扱い、`stream.kind` のキーを共有して、2 つの形をそろえます。
- 再接続と、`retry` フィールドがタイミングに与える効果です。
- ページ自身の `EventSource` の通信を `network.json` に取り込むことです。最初の単位で、collector がすでに
  どこまで持っているかを測ります。「十分」と分かれば、後続の項目で、その通信にも `streamEvents` を使えます。
- ストリームを受ける `http` ステップの codegen です。今のすべての `http` ステップと同じく、エラーにはせず、
  codegen の汎用の `// TODO: unsupported step` コメントのままにします。`http` にラベルつきの TODO を出す
  変更は別に扱います。

## 検討した代替案

- **UI 経由で、画面に出た文字を検査する。** 画面に出るのはストリームの結果であり、ストリームそのものでは
  ありません。ページが握りつぶす `error` イベントや、ページが隠すイベントの順は、見えないままです。
- **フックで外部のスクリプトを動かす。** 送受信と検査がシナリオと証跡の外に出て、マスクも効かなくなります。
- **ページの通信を `network.json` だけで検査する。** collector がストリームを十分に持っていれば、ページ自身が
  行う通信には使えます。持っているかは最初の単位で測ります。ただし、準備のリクエストのように、シナリオ自身が
  行う呼び出しには使えません。この項目を置き換えず、補い合う関係です。
- **別の `sse` ステップを作る。** `http` のメソッド、URL、ヘッダー、本文、ステータスの各フィールドを複製
  します。`stream` ブロックなら、リクエストのモデルが 1 つで済みます。
- **`event` を拡張してストリームのイベントも扱う。** 2 つは、出どころも意味も、照合するデータも違います。
  名前を共有すると、両者の区別があいまいになります。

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

- [BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps-ja.md)：この項目が拡張する `http` ステップです。
- [BE-0046](../BE-0046-otp-email-steps/BE-0046-otp-email-steps-ja.md)：サービスを呼ぶステップの先例である、`email` と `otp` のステップです。
- [BE-0048](../BE-0048-behavioral-protocol-assertions/BE-0048-behavioral-protocol-assertions-ja.md)：取得した通信に対する `event` assertion です。
- [BE-0027](../BE-0027-mock-server-external/BE-0027-mock-server-external-ja.md)：WebSocket を対象の例に挙げる、保留中の外部モックサーバーです。
- [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait-ja.md)：`stream` が拒否する、ステップ単位の `timeout` です。
- [BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step-ja.md)：保存したイベントの data から値を取り出す `parseJson` ステップです。
- [BE-0370](../BE-0370-graceful-run-cancel/BE-0370-graceful-run-cancel-ja.md)：読み取りが実行のキャンセルに従う仕組みです。
- [BE-0297](../BE-0297-codegen-xcuitest-dsl-coverage/BE-0297-codegen-xcuitest-dsl-coverage-ja.md)：codegen が出力できない構文を扱う方法です。
- [`web_network.py`](../../bajutsu/common/drivers/web_network.py)：web のネットワーク collector です。
