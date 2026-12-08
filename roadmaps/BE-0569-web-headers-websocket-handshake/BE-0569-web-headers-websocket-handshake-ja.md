[English](BE-0569-web-headers-websocket-handshake.md) · **日本語**

# BE-0569 — WebSocket のハンドシェイクに、送り先を限ったリクエストヘッダーを付ける

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0569](BE-0569-web-headers-websocket-handshake-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **承認済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0569") |
| トピック | プラットフォーム対応 |
| 関連 | [BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction-ja.md), [BE-0529](../BE-0529-web-browser-context-auth-injection/BE-0529-web-browser-context-auth-injection-ja.md), [BE-0533](../BE-0533-websocket-step/BE-0533-websocket-step-ja.md), [BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers-ja.md) |
<!-- /BE-METADATA -->

## はじめに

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

- [ ] Chromium で候補を計測し、可否の結果を記録する
- [ ] 基準を満たす仕組みを、既存の `headers` グループの内側に実装する
- [ ] ハンドシェイクの証跡とマスク
- [ ] テスト、実ブラウザのシナリオ、両言語のドキュメント

## 参考

- [BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers-ja.md)：Chromium の設計と、`Fetch` の計測
- [BE-0533](../BE-0533-websocket-step/BE-0533-websocket-step-ja.md)：ランナーの `websocket` ステップ
- `bajutsu/common/drivers/playwright/_request_headers.py`
- [Playwright の `WebSocketRoute` リファレンス](https://playwright.dev/python/docs/api/class-websocketroute)
