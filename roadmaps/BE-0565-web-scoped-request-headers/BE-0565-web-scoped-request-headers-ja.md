[English](BE-0565-web-scoped-request-headers.md) · **日本語**

# BE-0565 — Chromium の Web ブラウザから、送り先を限ったリクエストヘッダーを送る

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0565](BE-0565-web-scoped-request-headers-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0565") |
| 実装 PR | [#2826](https://github.com/bajutsu-e2e/bajutsu/pull/2826) |
| トピック | プラットフォーム対応 |
| 関連 | [BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend-ja.md), [BE-0076](../BE-0076-web-cross-browser-engines/BE-0076-web-cross-browser-engines-ja.md), [BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction-ja.md), [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md), [BE-0529](../BE-0529-web-browser-context-auth-injection/BE-0529-web-browser-context-auth-injection-ja.md) |
<!-- /BE-METADATA -->

## はじめに

本項目は、指定したオリジンへのリクエストに、Web ターゲットやシナリオからヘッダーを追加できるようにします。ヘッダーは`subject.context.headers`に書きます。デフォルトの送り先はアプリ自身のオリジンです。Bajutsu はヘッダーを Chrome DevTools Protocol（CDP）で追加します。CDP は Chromium 系ブラウザの制御用の窓口です。したがって、この機能が動くのは Chromium だけです。

[BE-0529](../BE-0529-web-browser-context-auth-injection/BE-0529-web-browser-context-auth-injection-ja.md)は、このヘッダーを Cookie や storage state と一緒に設計しました。Cookie の側は出荷済みです。ヘッダーの側は技術検証の段階で止まりました。本項目は、[BE-0529](../BE-0529-web-browser-context-auth-injection/BE-0529-web-browser-context-auth-injection-ja.md) のヘッダー設計を置き換えます。

## 動機

アプリはリクエストヘッダーによって挙動を切り替えます。機能フラグ、A/B テストの区分、テナントが例です。モバイル版サイトを返すかどうかの判定もあります。現状のシナリオはこうしたヘッダーを設定できないので、ヘッダーで切り替わる画面へたどり着けません。

ブラウザコンテキスト全体にヘッダーを設定すれば画面には届きますが、値が漏れます。地図タイル、解析タグ、外部の認証プロバイダーのすべてが値を受け取るからです。ヘッダーには送り先の限定（スコープ）が必要です。

[BE-0529](../BE-0529-web-browser-context-auth-injection/BE-0529-web-browser-context-auth-injection-ja.md) は、Playwright の route ハンドラー（リクエストを横取りするコールバック）でスコープを設計しました。ハンドラーの使い方2通りを、Linux 上の Playwright 1.60 で測りました。

| 方法 | Chromium | Firefox | WebKit |
|---|---|---|---|
| ヘッダーを足して続行 | リダイレクト先へ漏れる | 漏れる | 漏れる |
| 1段ずつ取得して返す方法の、リダイレクト | 次の段で消える | 次の段で消える | リダイレクト応答を返せない |
| 同じ方法の、イベントストリーム | イベントが届かない | イベントが届かない | イベントが届かない |

どちらの方法も、どのエンジンでもスコープを守れません。一方、CDP には`Fetch`ドメインがあり、リクエストがブラウザを出る前に一時停止できます。`Fetch`ドメインはリダイレクトの段ごとに停止し、応答のストリーミングも妨げません。Firefox と WebKit には CDP がありません。

本項目を出荷すると、Chromium で次の3点が観察できます。

- シナリオが、リクエストヘッダーで切り替わる画面へ到達する
- アプリから別オリジンへのリダイレクトに、追加したヘッダーが載らない
- `network.json`が、通信ごとに Bajutsu の追加したヘッダー名を列挙する

## 詳細設計

### `headers`グループ

`headers`グループは、`subject.context`の下で`cookies`や`storageState`と並びます。Web ターゲットは`targets.<name>.subject.context`に書きます。シナリオは`preconditions.subject.context`に書きます。

```yaml
context:
  headers:
    values: { X-Feature-Variant: mobile }
    scope: sameOrigin        # sameOrigin（デフォルト） | all | ["https://api.example.test"]
```

| `scope` | ヘッダーが付くリクエスト |
|---|---|
| `sameOrigin` | ターゲットの`subject.url`のオリジン宛て |
| `all` | すべて |
| 一覧 | `sameOrigin`の分と、一覧の各オリジン宛て |

オリジンは、プロトコル、ホスト名、ポートの組です。一覧の要素は、オリジンを表す Uniform Resource Locator（URL）です。パスやクエリを含む要素は、欄の名前を示す読み込みエラーになります。スコープが調べるのはリクエストの宛先であり、送り元のページではありません。

`Cookie`や`Host`のように Fetch 標準が禁じるヘッダー名は、読み込みエラーになります。Cookie は`cookies`に書きます。値には Cookie の値と同じく、`${hooks.*}`、`${secrets.*}`、`${row.*}`のトークンを書けます。

### 2つの階層のマージ

`values`はキー単位でマージし、ヘッダー名は大文字と小文字を区別せずに比べます。同じ名前ならシナリオの値が優先されます。`scope`が支配するのは、同じ階層に書いたヘッダーだけです。引き継いだヘッダーはターゲットのスコープを保ちます。そのためシナリオは、自分で書いていないヘッダーの送り先を広げられません。`preconditions.subject.context: null`は、現状どおり引き継いだブロック全体を捨てます。

### 対応エンジン

`headers`グループが使えるのは、実行するブラウザが`chromium`、`chrome`、`edge`の場合です。`firefox`か`webkit`でヘッダーがマージ後のブロックに残ると、ブラウザの起動前に失敗します。メッセージは欄の名前とブラウザ名を示します。ヘッダーなしで送ってしまうと、後のアサーションで失敗して原因が隠れるからです。

判定には、`--browser`と`--browsers`フラグを反映した、実行時に決まるブラウザを使います。したがって、この設計には制限があります。ヘッダーが必要なシナリオは、Firefox と WebKit では実行できません。`context: null`は、エンジンごとの回避策になりません。Chromium でもヘッダーが消え、Cookie と storage state も捨てられるからです。

### ヘッダーの追加

Web ドライバーは、ページではなくブラウザに CDP の接続を1つ開きます。ページに開いた接続がポップアップと Service Worker を取りこぼすことは実測済みです。ブラウザに開いた接続は両方に届きます。Web Worker、別オリジンのフレーム、後から作るブラウザコンテキストにも届きます。ドライバーは最初のページより前に接続を開き、`relaunch`の後に開き直します。

ドライバーは、スコープ内のオリジンごとに URL パターンを1つ指定して`Fetch`ドメインを有効にします。スコープが`all`ならパターンは`*`です。どのパターンにも合わないリクエストは停止しません。停止したリクエストを、ハンドラーは次の順で処理します。

1. リクエストのオリジンがスコープに合うヘッダーを選ぶ
2. ページが同じ名前のヘッダーを送っていれば取り除く
3. 残りのヘッダーと選んだヘッダーを付けて、リクエストを続行する

Chromium で実測した性質は次のとおりです。

| 性質 | 結果 |
|---|---|
| スコープ外オリジンへのリダイレクト | 次の段に追加ヘッダーは載らない |
| スコープ外からスコープ内へのリダイレクト | 次の段にヘッダーが付く |
| コンテキストが持つ Cookie | ブラウザは引き続き送る |
| イベントストリーム | サーバーが送ったとおりにページへ届く |
| HTTP キャッシュ | mock のないシナリオでは有効なまま |
| Cross-Origin Resource Sharing の preflight | 追加ヘッダーは preflight を起こさない |

最後の行はシナリオの作者に影響します。一覧に挙げたオリジンには、サーバーがヘッダー名を許可していなくてもヘッダーが届きます。送り先を制限するのはスコープだけです。

ハンドラーは、条件に合うリクエストをヘッダーなしで続行しません。開いているページで続行の呼び出しが失敗した場合、ドライバーはリクエストを失敗させます。シナリオは、そのリクエストの宛先を示して失敗します。ページがすでに閉じたことによる失敗は無視します。

### 停止中のリクエストを進める仕組み

Playwright の同期インタフェースがブラウザのイベントを届けるのは、runner が Playwright を呼んでいる間です。そのため停止中のリクエストは、runner が眠っている間は待たされます。2秒の sleep の間ずっと保留されることを実測しました。メール待ちは、メールを送らせるリクエスト自体を止めるおそれがあります。`sleep`ステップは、その間ずっと条件に合うリクエストを止めます。

そこで Web ドライバーは、イベントを届け続ける待機を提供します。run のループは、時計を直接使わず、シナリオのドライバー群を通して各回の待ちを取ります。待ちを短い区間に分け、区間をドライバーに順に割り当てます。そのためターゲットがいくつあっても待つ長さは変わらず、新しい固定待ちは増えません。停止中のリクエストが待つのは、長くても担当ドライバーの次の区間までです。届けるものがないドライバーは、割り当てられた区間を眠って過ごします。Web ドライバーは、コンテキストがヘッダーを持つときにイベントを届ける待機を使います。

制限が1つ残ります。ブラウザに触れない単一のブロッキング呼び出しは、戻るまで条件に合うリクエストを保留します。

### mock

mock は現状どおりに動き、ハンドラーの変更もありません。両者の併用は実測済みです。mock で応答したリクエストはヘッダーのハンドラーに届かず、ブラウザからも出ません。mock 以外のリクエストにはヘッダーが付きます。mock があると HTTP キャッシュが無効になる点は、現状と同じです。

### 証跡とマスク

manifest は、追加したヘッダーの名前とスコープを記録し、値は記録しません。

`network.json`の各通信には、名前の一覧`injectedHeaders`が加わります。追加したヘッダーは、ページ側から見たリクエストには現れません。そこで CDP のハンドラーが追加内容をメソッドと宛先ごとに記録し、ネットワークコレクタがその記録を各通信に結び付けます。宛先が同じリクエストには、必ず同じ名前が付きます。欄がないか空なら追加なしです。mock の通信には何も列挙しません。

ネットワークコレクタは、追加した名前を通信の`requestHeaders`にも載せ、値をマスクします。名前は run のマスク対象ヘッダーにも加えます（[BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction-ja.md)）。ヘッダーの値の元になるコマンドの出力は、`mask: true`を指定した場合と同じくマスクします（[BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md)）。

証跡には制限が1つあります。ネットワークコレクタはページを監視しています。Service Worker やポップアップからのリクエストにはヘッダーが付きますが、通信として記録されません。

### 対象外

- Firefox と WebKit
- WebSocket のハンドシェイク。`Fetch`が停止させないことを実測したので、追加ヘッダーは載らない

ヘッドありの実行と、インストール済みの`chrome`と`edge`は未測定です。最初の作業単位で測ります。測定を通らないブラウザは対応一覧から外します。

### 最上位の原則との関係

`headers`グループは、runner が最初のステップの前に適用する静的なデータです。分岐もLarge Language Model（LLM）の呼び出しもないので、合否はアサーションが決めます。追加する待機は固定の待ち時間を増やしません。ヘッダーの名前と値は設定とシナリオに置くので、ツールは特定のアプリに依存しません。

## 検討した代替案

**route ハンドラーでヘッダーを足して続行する。** 3エンジンすべてで、ヘッダーがどのオリジンへのリダイレクトにも付いていきます。

**route ハンドラーで1段ずつ取得して返す。** Chromium と Firefox では、リダイレクトの次の段がハンドラーに届きません。WebKit はリダイレクト応答を返せません。ストリーミング応答は3エンジンすべてで壊れます。

**コンテキストに`extra_http_headers`を設定する。** 1行で済みますが、スコープがありません。

**CDP の接続をページごとに開く。** ポップアップと Service Worker にヘッダーが付きません。

**すべてのリクエストを停止し、ハンドラーで選別する。** 第三者へのリクエストまで runner の待機中に保留され、得るものがありません。

**リモートデバッグ用ポート経由で、別スレッドが停止を処理する。** 追加の待機は不要になります。しかし、有効な認証情報を持つブラウザに、認証なしの制御用ポートを開くことになります。

**WebDriver BiDi でリクエストを傍受する。** BiDi は独自のリクエスト傍受を持つ新しいブラウザプロトコルで、Firefox が実装しています。Playwright 1.60 が公開する接続の手段は CDP 向けで、BiDi の接続はありません。そのため、Playwright の外に2本目のブラウザ接続が必要になります。この案は測っていません。後続の項目は、プロキシ案を採る前にこの案を測るべきです。

**ヘッダーを足すローカルプロキシを立てる。** プロキシなら3エンジンすべてに対応できます。ただし暗号化された通信の復号が必要で、ブラウザが受け入れる証明書と新しい依存が増えます。この案は測っていません。Firefox や WebKit でのヘッダーが必要になった時点で、別の項目で採れます。

**シナリオがヘッダーだけを外せるようにする。** `headers: null`のような指定を設ければ、Firefox と WebKit で Cookie を残せます。しかし Chromium でもヘッダーが消えるので、エンジンごとの選択にはなりません。制限を受け入れて、この指定は設けません。

## 進捗

> 作業の進行に合わせて更新する。チェックリストは「詳細設計」の MECE な作業分解（1 単位につき 1 項目）に
> 対応し、ログは変更内容と時期（古い順）を PR へのリンクとともに記録する。

- [x] ヘッドありの実行と、インストール済みの`chrome`と`edge`の測定
- [x] `subject.context.headers`のスキーマ、マージ規則、エンジンの判定
- [x] Web ドライバーの CDP 接続とヘッダー追加ハンドラー
- [x] Web ドライバーと run のループの待機
- [x] 証跡：manifest の名前、`injectedHeaders`、マスク
- [x] テスト、実バックエンドのシナリオ、両言語のドキュメント

ログ：

- [#2826](https://github.com/bajutsu-e2e/bajutsu/pull/2826) — 単位 1：Playwright 1.60 で、CDP の`Fetch`ハンドラーを測った。対象は、ヘッドレスの Chromium、Xvfb 上のヘッド付き Chromium、インストール済みの Chrome（Chrome for Testing 158）である。どれも、ヘッダーをアプリのオリジンに限り、別オリジンへのリダイレクトの hop には付けなかった。どれも、`time.sleep`の間は止めたリクエストを待たせ続けた。ビルド環境に Edge のバイナリはない。そのため Edge は、Chromium エンジンであることを根拠に対応リストへ入れ、ドキュメントには未計測と書いた。
- [#2826](https://github.com/bajutsu-e2e/bajutsu/pull/2826) — 単位 2〜5：`subject.context`に`WebHeaders`とそのマージを足した。`WebEnvironment.start`にはエンジンの判定を足し、ブラウザ単位の CDP 接続には`RequestHeaderInjector`を足した。run のループの待機には`PumpingClock`を足した。証跡には、manifest の`requestHeaders`、各 exchange の`injectedHeaders`、マスクする名前とフックの値を足した。
- [#2826](https://github.com/bajutsu-e2e/bajutsu/pull/2826) — 単位 6：ユニットテストと、実 Chromium と 2 つのループバックオリジンを使う`web`マーカー付きのテストを足した。両言語のドキュメントも更新した。実バックエンドの確認は、デモのシナリオではなくこの pytest で行う。デモの静的サーバーが、受け取ったヘッダーを返せないためである。

## 参考

- [BE-0529](../BE-0529-web-browser-context-auth-injection/BE-0529-web-browser-context-auth-injection-ja.md)：Cookie と storage state の側、および最初のヘッダー検証
- `bajutsu/common/drivers/playwright/playwright_driver.py`（`_new_context`、`relaunch`）
- `bajutsu/common/drivers/web_network.py`（`WebNetworkCollector`）
- [Chrome DevTools Protocol の`Fetch`ドメイン](https://chromedevtools.github.io/devtools-protocol/tot/Fetch/)
