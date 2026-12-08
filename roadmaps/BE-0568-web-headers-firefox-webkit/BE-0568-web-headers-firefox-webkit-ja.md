[English](BE-0568-web-headers-firefox-webkit.md) · **日本語**

# BE-0568 — Firefox と WebKit から、送り先を限ったリクエストヘッダーを送る

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0568](BE-0568-web-headers-firefox-webkit-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0568") |
| 実装 PR | [#2841](https://github.com/bajutsu-e2e/bajutsu/pull/2841) |
| トピック | プラットフォーム対応 |
| 関連 | [BE-0076](../BE-0076-web-cross-browser-engines/BE-0076-web-cross-browser-engines-ja.md), [BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction-ja.md), [BE-0529](../BE-0529-web-browser-context-auth-injection/BE-0529-web-browser-context-auth-injection-ja.md), [BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers-ja.md) |
<!-- /BE-METADATA -->

## はじめに

本項目は、Firefox と WebKit でも、送り先を限ったリクエストヘッダーをシナリオから送れるようにします。
現在、`subject.context.headers` が動くのは Chromium だけです。ほかのエンジンで、マージ後のブロックがヘッダーを含むと、起動前にエラーとなります。

本項目はまず、Chromium 以外でリクエストを横取りする 2 つの方法を計測します。そのうえで、送り先の限定を
保てる方法を実装します。保てる方法がなければ、その結果を記録して終えます。

[BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers-ja.md)は、Chrome DevTools Protocol（CDP）でヘッダーを Chromium に実装しました。Firefox と WebKit に
CDP はありません。同項目は、ほかのエンジン向けの候補を 2 つ挙げましたが、どちらも計測していません。

## 動機

ヘッダーを必要とするシナリオは、いまのところ Firefox と WebKit で動きません。作者に残る選択肢は、そのエンジンを実行対象から外すことだけです。
`context: null` と書いても回避にはなりません。この値は Chromium でもヘッダーを落とし、
Cookie と storage state も一緒に落とします。そのため[BE-0076](../BE-0076-web-cross-browser-engines/BE-0076-web-cross-browser-engines-ja.md)のエンジン行列からは、
ヘッダーでログインや変種の選択をするシナリオが抜け落ちます。

Playwright の標準機能だけでは、この差を埋められません。[BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers-ja.md)は、ルートハンドラーを使う 2 つの方法を
3 つのエンジンで計測しました。1 つはリダイレクト先へヘッダーを漏らします。もう 1 つは次のホップで
ヘッダーを失い、イベントストリームも壊します。

本項目を出荷すると、読者は次の 3 点を確認できます。

- `context.headers` を持つシナリオが、`--browser firefox` と `--browser webkit` で起動する。起動前にエラーは出ない
- 限定した送り先へのリクエストにはヘッダーが付き、別のオリジンへのリクエストには付かない。限定した送り先から別のオリジンへのリダイレクトでも、2 つ目のホップにヘッダーは付かない
- そのシナリオを `--browsers chromium,firefox,webkit` で実行すると、行列のセルが 3 つ返る。現在はそのうち 2 つがエンジンエラーになる

計測の結果、送り先の限定を保てる候補がなければ、コードは書かずに終えます。項目は `Rejected` になり、`roadmaps/AGENTS.md` が求める却下の行を置きます。日付つきの進捗には、計測した表を残します。
そのときエンジンの検査は残り、エラーメッセージが表を指します。

## 詳細設計

### 計測する 2 つの候補

どちらの候補にも計測結果がないため、最初の単位で Firefox と WebKit の両方を計測します。

| 候補 | 対象エンジン | 必要なもの |
|---|---|---|
| WebDriver BiDi のリクエスト横取り | Firefox | Playwright の外にあるブラウザへの 2 本目の接続。Playwright 1.60 は BiDi の公開接続口を持たない |
| ヘッダーを足すローカルプロキシ | Firefox と WebKit | 暗号化通信でブラウザが受け入れる証明書と、新しい依存 |

私たちの知る限り、WebKit は BiDi のリクエスト横取りを実装していません。この前提は、計測で確かめてから使います。

### 計測とその関門

最初の単位は、各候補を各エンジン上のローカルサーバーに対して実行します。[BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers-ja.md)が Chromium で記録した
次の性質を、同じ形で記録します。

- 送り先の範囲外へのリダイレクトには、注入したヘッダーが付かない
- 範囲外から範囲内へのリダイレクトには、ヘッダーが付く
- コンテキスト自身の Cookie が、これまでどおり送られる
- イベントストリームが、サーバーの送信どおりにページへ届く
- クロスオリジンのプリフライトが現れない
- モックのないシナリオでは、HTTP キャッシュが有効なまま残る

6 つをすべて満たした候補が、そのエンジンで合格します。この結果が、項目の残りの関門です。合格した候補が
ないエンジンは、対応リストに入りません。エンジンの検査は、そのエンジンを引き続き拒否します。

### 設計のまま残すもの

`headers` グループ、送り先の限定、マージの規則、証跡は、[BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers-ja.md)のままです。マニフェスト、`network.json`、
マスクする名前は、対応するどのエンジンでも同じように働きます。ヘッダー名は[BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction-ja.md)のマスク対象に加わります。

[BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers-ja.md)のエンジン検査は、Chromium 系ブラウザの固定リストを使っています。本項目は、そのリストを計測結果が
示すリストに置き換えます。エラーメッセージは、これまでどおりフィールドとブラウザを名指しします。

### 設計原則との関係

この機能が足すのは、リクエストのヘッダーだけです。実行にLarge Language Model（LLM）は関わりません。
ヘッダーは `targets.<name>` の設定に置き、ランナーはターゲットが変わっても同じです。固定の待機も
加えません。

プロキシは、生の認証情報を含む復号済みの通信を運びます。計測がプロキシを選んだ場合、設計では
プロキシをループバックインタフェースに束縛します。実行ごとに専用の証明書を発行し、その実行の
ブラウザ以外のクライアントを拒否します。

## 検討した代替案

**Playwright 標準のルートハンドラー。** [BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers-ja.md)が 2 つの方法を計測しました。どちらも送り先の限定を保てません。

**コンテキストに `extra_http_headers` を設定する。** 送り先の限定がなく、すべてのヘッダーを漏らします。

**Chromium だけの制限を残す。** 費用はかかりません。ただしエンジン行列は、ヘッダーを要するシナリオを
失い続けます。

**エンジン別の `headers: null` 形式。** Chromium でもヘッダーが落ちます。[BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers-ja.md)が採用を見送りました。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] Firefox と WebKit で 2 つの候補を計測し、可否の結果を記録する
- [x] 合格したエンジンごとの横取りを、既存の `headers` グループの内側に実装する
- [x] 計測結果のリストに従うエンジン検査
- [x] 対応するすべてのエンジンでの証跡
- [x] テスト、実ブラウザのシナリオ、両言語のドキュメント

ログ：

- [#2841](https://github.com/bajutsu-e2e/bajutsu/pull/2841) — 単位 1：Firefox 150 と WebKit 26.4 で、2 つの候補を 6 つの性質について計測しました。ローカルの 2 つのオリジンを相手に、HTTP と HTTPS の両方で測っています。
  - WebDriver BiDi は Firefox で 6 つすべてを満たし、HTTPS の証明書検査も変えません。条件は 2 つあります。Firefox は、Playwright がイベントを配信し続けている間にしか `session.new` に応答しません。また、セッションが購読した時点で存在していたコンテキストは、Playwright のスクリプト用ワールドを失います。そのためドライバは、セッションを開いた後でシナリオのコンテキストを作ります。BiDi のセッションは 1 つしか開けないので、ほかのローカルプロセスが接続を奪うことはできません。
  - WebKit には BiDi がありません。Playwright の WebKit は、このフラグを付けると起動に失敗します。
  - ローカルプロキシは、平文の HTTP なら両エンジンで 6 つすべてを満たしました。HTTPS では、どちらのエンジンも、システム全体の変更なしには run ごとの認証局を信頼しません。そのためプロキシには、コンテキストですべての証明書エラーを無視させる必要があります。これが WebKit を見送る根拠です。
- [#2841](https://github.com/bajutsu-e2e/bajutsu/pull/2841) — 単位 2〜5：CDP 版と同じインターフェースの `BidiHeaderInjector`（`_bidi_headers.py`）を追加し、ドライバがエンジンごとに選ぶようにしました。Firefox を `HEADER_BROWSERS` に加え、エンジン検査は計測した理由を示して WebKit だけを拒否します。証跡の経路は変更不要でした。ドライバは、持っている側のインジェクタから `injected_header_names` を読むためです。記録した接続を使う単体テスト、`web` マーカー付きテストの Firefox 分、その CI ステップ、両言語のドキュメントを追加しました。`web` extra には `websockets` を加えました。
- WebKit は未対応のままです。ヘッダーが要るシナリオは、起動前に失敗します。再開するならプロキシ方式で、run の認証局を信頼するかどうかの判断が要ります。

## 参考

- [BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers-ja.md)：Chromium の設計と、未計測の 2 つの候補
- [BE-0076](../BE-0076-web-cross-browser-engines/BE-0076-web-cross-browser-engines-ja.md)：エンジンの軸
- `bajutsu/common/drivers/playwright/_request_headers.py`
- [WebDriver BiDi の network モジュール](https://w3c.github.io/webdriver-bidi/#module-network)
