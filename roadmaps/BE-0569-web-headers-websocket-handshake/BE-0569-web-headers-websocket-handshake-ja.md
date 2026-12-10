[English](BE-0569-web-headers-websocket-handshake.md) · **日本語**

# BE-0569 — WebSocket のハンドシェイクに、送り先を限ったリクエストヘッダーを付ける

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0569](BE-0569-web-headers-websocket-handshake-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **却下** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0569") |
| 実装 PR | [#2840](https://github.com/bajutsu-e2e/bajutsu/pull/2840) |
| トピック | プラットフォーム対応 |
| 関連 | [BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction-ja.md), [BE-0529](../BE-0529-web-browser-context-auth-injection/BE-0529-web-browser-context-auth-injection-ja.md), [BE-0533](../BE-0533-websocket-step/BE-0533-websocket-step-ja.md), [BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers-ja.md) |
<!-- /BE-METADATA -->

## はじめに

> **却下。ページの WebSocket のハンドシェイクに、送り先を限ってヘッダーを足せる Chromium の仕組みがありません。**
> Chromium で 6 つの仕組みを計測しました。`Fetch` ドメインは、ハンドシェイクを一時停止しません。
> Chrome DevTools Protocol（CDP）のコンテキスト全体への追加ヘッダー指定は、すべてのオリジンに届きます。
> Playwright の WebSocket ルーティングには、実際の接続にヘッダーを渡す手段がありません。
> ルーティングの裏で中継する方式は、ハンドシェイクをブラウザではなくランナーから送ります。
> しかも Web Worker のソケットを捉えられません。
> `Deferred` ではなく `Rejected` を選んだのは、待てば手に入るブラウザの機能が存在しないためです。
> 将来 CDP か Playwright がハンドシェイクにヘッダーを足す手段を備えたら、新しい項目として始めます。

本項目は、`subject.context.headers` の送り先を限ったヘッダーを、WebSocket のハンドシェイクにも届けます。
ページが Chromium で開くソケットのハンドシェイクには、現在、注入したヘッダーが付きません。

本項目はまず、ハンドシェイクに送り先を限ったヘッダーを足せる Chromium の仕組みを計測します。
そのうえで、その仕組みを実装します。仕組みが存在しなければ、結果を記録して制限をドキュメントに残します。

## 動機

[BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers-ja.md)は、Chrome DevTools Protocol（CDP）の `Fetch` ドメインでヘッダーを足します。計測の結果、このドメインは
WebSocket のハンドシェイクを一時停止しないとわかりました。そのためハンドシェイクは、
注入したヘッダーを持たないままブラウザを出ます。

変種、テナント、機能フラグをヘッダーで切り替えるアプリでは、挙動が食い違います。ページの HTTP
リクエストにはヘッダーが付きますが、更新用のソケットには付きません。シナリオは正しい画面に着いても、
誤ったデータを受け取ります。失敗は原因から離れたアサーションに現れます。

[BE-0533](../BE-0533-websocket-step/BE-0533-websocket-step-ja.md)の `websocket` ステップは、この場面を扱いません。そのステップはランナーからソケットを開き、
自前のヘッダーを送ります。ページが開くソケットは、別の接続です。

本項目を出荷すると、読者は次の 2 点を確認できます。

- 限定した送り先へのページのソケットでは、ハンドシェイクのリクエストに注入したヘッダーが付く。実行の証跡に、値をマスクした形で現れる
- 範囲外のオリジンへのハンドシェイクには、注入したヘッダーが付かない

計測の結果、送り先の限定を保てる仕組みが見つからなければ、計測した表を残して終えます。
そのときはドキュメントに制限を書くため、作者は通らないアサーションから制限を知らずに済みます。

## 詳細設計

### 計測する候補

最初の単位は、ハンドシェイクのヘッダーを記録するローカルサーバーに対して、各候補を計測します。

| 候補 | 送り先の限定 | 未解決の問い |
|---|---|---|
| Playwright の WebSocket ルーティング | ソケットのアドレスごと | 実サーバーへのハンドシェイクに、追加のヘッダーを渡せるか |
| CDP のコンテキスト全体への追加ヘッダー指定 | なし | すべてのオリジンへ漏れるため、限定する方法があるときだけ候補になる |

範囲内のハンドシェイクにヘッダーを足し、範囲外には足さない候補が、基準を満たします。計測では、さらに
3 つの場合を確かめます。リダイレクトのあとのハンドシェイク、`wss` のアドレス、Web Worker から開いた
ソケットです。

### 関門

基準を満たす候補があれば、実装の単位に進みます。なければ、計測のあとで項目を終えます。表を記録し、
`headers` グループのドキュメントに制限を足します。項目は `Rejected` になります。
Introduction の冒頭には、`roadmaps/AGENTS.md` が求める却下の行を置きます。
日付つきの進捗に、計測結果を残します。

### 計測の結果

2026-12-08 に、Playwright 1.60 とヘッドレスの Chromium（Chrome for Testing 158）で計測しました。
ローカルサーバーが、すべてのハンドシェイクのヘッダーを記録します。サーバーは、限定した送り先のオリジン
（「範囲内」）と、別のオリジン（「範囲外」）と、範囲内のホストの `wss` のアドレスで待ち受けます。ページは
各ソケットを、メインフレームと専用の Web Worker の両方から開きました。表の各欄は、サーバーがヘッダーを
受け取ったかどうかを示します。「漏えい」は、範囲外のアドレスにヘッダーが届いたことを示します。
「削除済み」は、Chromium がそのメソッドを備えないことを示します。

| 候補 | ページ、範囲内 | ページ、範囲外 | `wss`、範囲内 | Worker、範囲内 | Worker、範囲外 |
|---|---|---|---|---|---|
| [BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers-ja.md) の `Fetch` ドメイン | なし | なし | なし | なし | なし |
| `Network.setExtraHTTPHeaders` | あり | 漏えい | あり | あり | 漏えい |
| 同じ指定を `Network.webSocketCreated` で切り替える | なし | 漏えい | なし | あり | 漏えい |
| `Network.setRequestInterception` | 削除済み | 削除済み | 削除済み | 削除済み | 削除済み |
| Playwright の `route_web_socket` と `connect_to_server` | なし | なし | なし | なし | なし |
| `route_web_socket` の裏で中継する方式 | あり | なし | あり | なし | なし |

どの候補も基準を満たしません。理由は次のとおりです。

- **コンテキスト全体への指定**：`Network.setExtraHTTPHeaders` は、値をすべてのオリジンへ送る
- **切り替える指定**：ランナーがイベントを受け取る前に、ハンドシェイクが出ていく。そのため値は狙ったソケットではなく次のソケットへ付き、結果がタイミングで変わる
- **削除済みのメソッド**：Chromium は `Network.setRequestInterception` に「wasn't found」と応答する
- **Playwright のルーティング**：`connect_to_server` は実際の接続をページから開き、ヘッダーを受け取らない。Worker の 2 つのソケットは、ルートに現れなかった
- **中継する方式**：ページのソケットにはモックで応え、実際の接続は Python からヘッダー付きで開いた。ページのソケットでは送り先の限定を保てた。Worker のソケットはルートを通らず、範囲内のハンドシェイクにヘッダーが付かなかった。この欠落だけで関門を満たさない。さらに、ハンドシェイクからブラウザの `Origin`、Cookie、ユーザーエージェントが消えた。この形は、検討した代替案にあるランナーの `websocket` ステップを、ルートの裏に置いたものである

追加で確かめた 3 つの場合からも、候補は生まれません。ブラウザの WebSocket の標準どおり、Chromium は
リダイレクトを返したハンドシェイクのソケットを失敗にしました。ヘッダーを載せる次のハンドシェイクは
存在しません。`wss` のアドレスは、どの行でも `ws` のアドレスと同じ結果でした。Worker のソケットに
ヘッダーが届いたのは、`Network.setExtraHTTPHeaders` を使った 2 つの行だけです。

ハンドシェイクの証跡には、記録する中身がありません。`Network.webSocketWillSendHandshakeRequest` は
ページの CDP セッションで発火し、ページが開いたソケットのハンドシェイクのヘッダーを並べました。しかし、並べるべき注入ヘッダーが
存在しません。

### 設計のまま残すもの

`headers` グループ、送り先の限定、マージの規則は、[BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers-ja.md)のままです。値は[BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction-ja.md)のマスク対象に入ります。

### ハンドシェイクの証跡

ネットワークコレクターは、ページの `requestfinished` イベントから `network.json` の各 exchange を作ります。
Playwright は、WebSocket のハンドシェイクにこのイベントを出しません。`injectedHeaders` の一覧を載せる exchange が存在しません。

そこでドライバーは、ハンドシェイク専用の記録を別に持ちます。
CDP のイベント `Network.webSocketWillSendHandshakeRequest` を読みます。
ソケットのアドレスごとに、注入したヘッダーの名前を並べ、値はマスクします。
この記録は `request` アサーションとモックの照合に現れません。既存のアサーションの意味は変わりません。

この記録には限界があります。Web Worker が開くソケットは、記録が接続する CDP のターゲットに届かないことがあります。
計測でこの場合を確かめ、結果をドキュメントに書きます。

### 設計原則との関係

この変更が足すのは、リクエストのヘッダーだけです。実行にLarge Language Model（LLM）は関わらず、固定の
待機も加えません。ヘッダーは `targets.<name>` の設定に置くため、ランナーはターゲットが変わっても
同じです。

## 検討した代替案

**ハンドシェイクを対象外とする。** 費用はかかりません。ただしページの HTTP リクエストとソケットの間の
差が残ります。

**すべてのハンドシェイクにヘッダーを送る。** コンテキスト全体への指定は、ハンドシェイクにも届きます。
しかし値がすべてのオリジンへ送られます。送り先の限定が防ぐはずの漏えいです。

**ブラウザ起動時の設定。** 起動フラグはすべてのハンドシェイクに届きます。ブラウザには、送り先を限る手段がありません。

**ランナーの `websocket` ステップを使う。** そのステップが扱うのは、ランナーが開くソケットです。
ページが開くソケットは変えられません。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] Chromium で候補を計測し、可否の結果を記録する
- [x] ~~基準を満たす仕組みを、既存の `headers` グループの内側に実装する~~
  - 却下：基準を満たす候補がなかった（計測の結果を参照）
- [x] ~~ハンドシェイクの証跡とマスク~~
  - 却下：注入ヘッダーがないため、ハンドシェイクの記録に並べる中身がない
- [x] ~~テスト、実ブラウザのシナリオ、両言語のドキュメント~~
  - 却下：コードは出荷しない。`headers` グループのドキュメントに、計測した制限を書いた

ログ：

- [#2840](https://github.com/bajutsu-e2e/bajutsu/pull/2840) — 2026-12-08、単位 1：Playwright 1.60 とヘッドレスの Chromium で、6 つの仕組みを計測した。範囲内だけにヘッダーを足せた仕組みはなく、項目は `Rejected` になった。両言語の `headers` グループのドキュメントに、計測した制限を書いた

## 参考

- [BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers-ja.md)：Chromium の設計と、`Fetch` の計測
- [BE-0533](../BE-0533-websocket-step/BE-0533-websocket-step-ja.md)：ランナーの `websocket` ステップ
- `bajutsu/common/drivers/playwright/_request_headers.py`
- [Playwright の `WebSocketRoute` リファレンス](https://playwright.dev/python/docs/api/class-websocketroute)
