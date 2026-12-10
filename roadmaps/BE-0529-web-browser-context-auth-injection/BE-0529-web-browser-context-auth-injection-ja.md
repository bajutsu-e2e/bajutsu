[English](BE-0529-web-browser-context-auth-injection.md) · **日本語**

# BE-0529 — web のブラウザコンテキストに Cookie と storageState とスコープ付きヘッダを注入する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0529](BE-0529-web-browser-context-auth-injection-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0529") |
| 実装 PR | [#2782](https://github.com/bajutsu-e2e/bajutsu/pull/2782)（spike、スキーマ、コンテキストへの配線）、[#2804](https://github.com/bajutsu-e2e/bajutsu/pull/2804)（証跡、デモ、ドキュメント）、[#2818](https://github.com/bajutsu-e2e/bajutsu/pull/2818)（スクラッチディレクトリ、トークンの検査） |
| トピック | プラットフォーム対応 |
| 関連 | [BE-0031](../BE-0031-data-driven-scenarios/BE-0031-data-driven-scenarios-ja.md)、[BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend-ja.md)、[BE-0076](../BE-0076-web-cross-browser-engines/BE-0076-web-cross-browser-engines-ja.md)、[BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction-ja.md)、[BE-0174](../BE-0174-scenario-ref-path-containment/BE-0174-scenario-ref-path-containment-ja.md)、[BE-0228](../BE-0228-web-device-mode-emulation/BE-0228-web-device-mode-emulation-ja.md)、[BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure-ja.md)、[BE-0464](../BE-0464-web-navigate-step/BE-0464-web-navigate-step-ja.md)、[BE-0468](../BE-0468-runson-family-and-any-of/BE-0468-runson-family-and-any-of-ja.md)、[BE-0469](../BE-0469-runson-destination-blocks/BE-0469-runson-destination-blocks-ja.md)、[BE-0470](../BE-0470-subject-group-rename/BE-0470-subject-group-rename-ja.md)、[BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md)、[BE-0501](../BE-0501-scenario-command-hooks/BE-0501-scenario-command-hooks-ja.md) |
<!-- /BE-METADATA -->

## はじめに

この項目は、web ターゲットのシナリオを、ログイン済みの状態で始められるようにします。
`subject.context` ブロックに、Cookie、Playwright の storageState ファイル、追加のリクエストヘッダを書きます。
web backend は、最初のステップが走る前に、このブロックをブラウザコンテキストへ適用します。
ヘッダには scope を付けられ、デフォルトでは、アプリ自身の origin にだけ送ります。

[BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend-ja.md) は、事前に入れた `localStorage` と Cookie を web backend の起動入力として挙げています。
しかし、それを適用するコードはありません。今は、ログイン後の画面へ入るために、UI でログイン画面を操作するしかありません。

## 動機

決定的なテストが、UI でのログインを毎回こなせるとは限りません。
シングルサインオン、外部の ID プロバイダ、多要素認証、CAPTCHA の後ろにあるログインは、ビルドのたびには動かせません。
本番に近い環境への自動ログインを、組織として禁じている場合もあります。
そうしたチームは、スクリプトでテスト用のセッショントークンを別途発行し、Cookie としてブラウザに渡します。

Bajutsu には、そのトークンをブラウザへ渡す手段がありません。
web ドライバの `new_context` に渡すのは、`reduced_motion` とデバイスの記述子（[BE-0228](../BE-0228-web-device-mode-emulation/BE-0228-web-device-mode-emulation-ja.md)）だけです。
`add_cookies`、`storage_state`、`extra_http_headers` を呼ぶコードは、どこにもありません。

ヘッダには、もう 1 つの需要があります。
アプリは、リクエストヘッダで振る舞いを切り替えます。機能フラグ、A/B の割り当て、テナント、モバイル版を出すかどうかの判定などです。
ヘッダを context 全体に付けると、サードパーティへのリクエストにも付いてしまいます。地図タイル、解析タグ、Web Worker の fetch が例です。
別 origin への独自ヘッダは、Cross-Origin Resource Sharing のプリフライトを起こし、リクエストを壊すことがあります。
内部のヘッダが、見せてはならないホストへ漏れることもあります。そこで、ヘッダの scope は、デフォルトでアプリ自身の origin に絞る必要があります。

この項目が出荷されると、3 つの違いを確かめられます。
ログイン手順を持たないシナリオが、認証済みのページから始まり、通ります。
レポートには、注入した Cookie とヘッダの名前が出て、値は出ません。
`network.json` には、注入したヘッダを付けた交換に印が付くので、ページ自身が出したリクエストに scope の外のヘッダが付かなかったことを、実行後に確かめられます。

## 詳細設計

### subject.context ブロック

ブロックは、web ターゲットの `subject` グループへ置きます。`subject` は、テスト対象のページを表すグループです（[BE-0470](../BE-0470-subject-group-rename/BE-0470-subject-group-rename-ja.md)）。
シナリオでは `preconditions.subject.context` に書きます。1 つのフィールドは、[BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure-ja.md) が求めるとおり、どちらの階層でも同じ綴りになります。
`runsOn` には置きません。[BE-0469](../BE-0469-runson-destination-blocks/BE-0469-runson-destination-blocks-ja.md) が、`runsOn` を実行する場所の指定に限っているためです。

```yaml
# targets.web.subject.context、または preconditions.subject.context
context:
  cookies:
    - name: session
      value: "${hooks.session.token}"
      domain: app.example.test          # 既定は subject.url のホスト
      path: /                           # 既定は /
      secure: true
      httpOnly: true
      sameSite: Lax
  storageState: "${hooks.session.statePath}"   # Playwright の storageState の JSON ファイル
  headers:
    values: { X-Feature-Variant: mobile }
    scope: sameOrigin                   # sameOrigin（既定）| all | ["https://api.example.test"]
```

| フィールド | 意味 |
|---|---|
| `cookies` | Playwright の `add_cookies` で追加する Cookie。`name`、`value`、`domain`、`path`、`secure`、`httpOnly`、`sameSite`、`expires` を取ります。 |
| `storageState` | Cookie と origin ごとの `localStorage` を持つ、Playwright の storageState ファイルのパス。 |
| `headers.values` | 条件に合うリクエストへ足すヘッダの名前と値。 |
| `headers.scope` | ヘッダを付ける先。`sameOrigin`、`all`、または厳密な origin の一覧。 |

`cookies` と `storageState` は組み合わせられます。
context はまず状態ファイルから始まり、その上に、列挙した Cookie を重ねます。
`domain` を省いた Cookie は、ターゲットの `subject.url` のホストを使います。
解釈できない `domain` や origin は、フィールド名を示すロードエラーです。
`headers.values` に Fetch 仕様が禁じるヘッダ名（`Cookie` や `Host` など）を書くと、ロードエラーです。「リダイレクトの扱い」のハンドラは、注入する名前を `request.all_headers()` に上書きで重ねます。注入した `Cookie` は、context 自身のセッション Cookie を丸ごと置き換えてしまいます。Cookie は `cookies` に書きます。

### 2 つの階層の統合

ターゲットが土台を決め、シナリオが上書きします。アカウントはシナリオごとに変わるからです。
Cookie は `name`、`domain`、`path` の組で統合し、シナリオの項目が勝ちます。
組の各要素は、比較の前にデフォルト値で補います。`domain` を省いたシナリオの項目も、`subject.url` のホストを明記したターゲットの項目を上書きします。
`headers.values` は、キーごとに統合します。
シナリオが `storageState` を書くと、ターゲットの値を丸ごと置き換えます。
これは、[BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure-ja.md) と [BE-0470](../BE-0470-subject-group-rename/BE-0470-subject-group-rename-ja.md) の `subject.launch.env` の統合規則に従います。

`headers.scope` は、それを書いた階層のヘッダだけに適用します。scope を省いた階層は `sameOrigin` を使います。
引き継いだヘッダは、ターゲットの scope を保ちます。シナリオが書いたヘッダは、シナリオの scope に従います。
そのため、シナリオは、自分で書いていないヘッダの送り先を広げられません。

シナリオは、`preconditions.subject.context: null` で、引き継いだブロックを外せます。
`inheritSetup: false` のシナリオは、ターゲットの `beforeScenario` のエントリを飛ばしますが、ブロックは引き継ぎます。
飛ばしたエントリを指すトークンが統合後も残ると、ロードに失敗します。
そうしたシナリオは、トークンを持つ Cookie、ヘッダ、`storageState` をそれぞれ上書きするか、`null` を書きます。

[BE-0228](../BE-0228-web-device-mode-emulation/BE-0228-web-device-mode-emulation-ja.md) は、デバイスのエミュレーションをターゲット単位に限っています。この項目は、その点で異なります。
エミュレーションは、1 つのターゲットの全シナリオで同じです。認証情報は、そうではありません。

### フックの実行後に値を解決する

値には、`${hooks.<name>.<key>}`、`${secrets.<name>}`、`${row.<column>}` のトークンを使えます。
[BE-0501](../BE-0501-scenario-command-hooks/BE-0501-scenario-command-hooks-ja.md) は、`beforeScenario` のコマンドを、デバイスの貸し出しと起動の前に実行します。
その出力は、ブラウザコンテキストができる前に存在します。
runner は、コマンドの後、`new_context` の前に、ブロックを解決します。
セッショントークンを発行するコマンドの出力を、そのまま Cookie に使えます。
コマンドが書かなかったキーは、起動の前にシナリオを失敗させ、フックとキーの名前を示します。

ローダは、`${hooks.*}` のトークンを、ステップと同じように、見える `beforeRun` と `beforeScenario` のエントリに対して静的に検査します。
見えるエントリを指さないトークンは、ロードエラーです。
この検査は、シナリオごとの統合後のブロックに対して実行します。上書きされたターゲット側のトークンは、対象になりません。

`record`、`crawl`、`repl` は `beforeScenario` を実行しないので、そのエントリを指すターゲット側のトークンは、これらのコマンドでロードエラーです。
そうしたターゲットでは、`record` と `crawl` のどちらも実行できません。これらのコマンドが必要なターゲットは、3 つとも実行する `beforeRun` のエントリを読みます。
`storageState` のパスは、トークンの置換後に、suite のルートを基準に解決します。

解決後のパスを置ける場所は 2 つです。
`${hooks.*}` のトークンを含まないパスは、suite のルートの内側に限ります（[BE-0174](../BE-0174-scenario-ref-path-containment/BE-0174-scenario-ref-path-containment-ja.md)）。
`${hooks.*}` のトークンから解決したパスは、実行単位かシナリオ単位の作業ディレクトリの内側に限ります。包含の検査は、この 2 つを追加のルートとして受け入れます。それ以外の場所に解決したパスは検査で失敗し、エラーはフィールド名を示します。
コマンドが生成する状態ファイルは、作業ディレクトリに置きます。
コマンドは、作業ディレクトリのパスを `BAJUTSU_SCRATCH_DIR` で受け取ります。作業ディレクトリは 2 種類です。

| ディレクトリ | パスを受け取るコマンド | 存続期間 |
|---|---|---|
| 実行単位の作業ディレクトリ | `beforeRun` と `afterRun` | `beforeRun` の前から `afterRun` の後まで |
| シナリオ単位の作業ディレクトリ | `beforeScenario` と `afterScenario` | 1 本のシナリオ |

これで、`beforeRun` のコマンドが 1 回だけログインし、全シナリオが同じ状態ファイルを読めます。
Bajutsu は、どの経路で終了しても、存続期間の終わりに各ディレクトリを削除します。
どちらの作業ディレクトリも、suite のツリーや実行ディレクトリと別の場所にあるので、生きたトークンが Git の作業ツリーや証跡に残りません。
[BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md) の `sandbox` モードでは、コンテナが `beforeRun` より前に起動します。そのため、2 種類の作業ディレクトリは、書き込み可能にしてマウントする 1 つの親ディレクトリの下に置きます。
`BAJUTSU_SCRATCH_DIR` は、コンテナ内のパスに書き換えます。[BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md) が `BAJUTSU_OUTPUT` を書き換えるのと同じ扱いです。
解決した `storageState` のパスは、コンテナ内のその場所を指すことがあります。その場合は、包含の検査とドライバの読み込みより前に、ホスト側のパスへ戻します。
これで、検査はホスト側の作業ディレクトリを見て、ドライバはエントリが書いたファイルを読めます。

[BE-0031](../BE-0031-data-driven-scenarios/BE-0031-data-driven-scenarios-ja.md) は、`data` の行を、ロード時に 1 本ずつのシナリオへ展開します。
展開された各シナリオは、自分のブラウザコンテキストを起動するので、行どうしで状態が混ざることはありません。

`data` の行に、認証情報を載せてはいけません。[BE-0031](../BE-0031-data-driven-scenarios/BE-0031-data-driven-scenarios-ja.md) は、派生したシナリオの名前を `"<name> [row N: col=val, …]"` に変えます。
そのため、行の値は、レポートと JUnit の出力に平文で現れます。値を持つ `dataFile` は、suite のルートの内側にも残ります。
認証情報は、`${hooks.*}` か `${secrets.*}` で渡します。

### コンテキストへの適用

web ドライバは、解決したブロックを、デバイス記述子の隣に保持します。
コンテキストを作る場所では、必ず適用します。スターターの最初のコンテキスト、`_new_context`、`reset_context`、`relaunch` です。
`storage_state` は `new_context` の引数に入れ、`add_cookies` は、コンテキストができた直後に呼びます。
解決した値は、その実行のあいだ、ドライバのメモリにだけ置きます。
[BE-0228](../BE-0228-web-device-mode-emulation/BE-0228-web-device-mode-emulation-ja.md) の不変条件は保たれます。新しいコンテキストは、置き換えたコンテキストと同じ素性を持ちます。

`subject` グループに `context` を持つのは、web ターゲットだけです。ほかのプラットフォームのターゲットに書いた `subject.context` は、未知のフィールドとしてロード時に失敗します。
シナリオの `preconditions.subject.context` は、`preconditions.subject` の既存の規則に従います。
ブロックは、シナリオが駆動する web ターゲットのそれぞれに適用します。
web ターゲットを 1 つも駆動しないシナリオは、デバイスを使う前の事前条件の検査で失敗し、メッセージはフィールド名を示します。

### ヘッダの scope

scope が、どのリクエストに各ヘッダを付けるかを決めます。

| scope | ヘッダを付けるリクエスト |
|---|---|
| `sameOrigin` | ターゲットの `subject.url` の origin と同じ origin へのリクエスト。 |
| `all` | すべてのリクエスト。 |
| 一覧 | `sameOrigin` のリクエストに加えて、列挙した厳密な origin（スキーム、ホスト、ポートの組）へのリクエスト。 |

実装は、context レベルの route ハンドラです。
各リクエストには、scope が合うヘッダを足して送ります（リダイレクトの追い方は次の節で述べます）。それ以外には `route.fallback()` を呼びます。
scope を持たない `set_extra_http_headers` は使いません。
route を有効にするとブラウザの HTTP キャッシュが無効になるので、`headers` を設定したターゲットはキャッシュなしで動きます。manifest は、各ヘッダの scope と並べてこのことを記録します。

web のネットワークコレクタは、シナリオがモックを宣言すると、page レベルのハンドラをすでに登録します。
そのハンドラは `route.continue_()` で終わり、`continue_()` はハンドラの連鎖を止めます。
モックされないリクエストは、context レベルのハンドラに届きません。
そこで、モックのハンドラは、モックされないリクエストに `route.fallback()` を呼ぶよう変えます。
モックされたリクエストはブラウザの外へ出ないので、注入したヘッダを持たず、証跡には従来どおりモック済みと記録します。

### リダイレクトの扱い

素朴な `route.continue_(headers=…)` では、リダイレクトをまたいで scope を守れません。
Playwright は `headers` の指定を、route したリクエストと、そのリクエストが起こすすべてのリダイレクトに適用します。
一方で、route ハンドラが見るのは、リダイレクトの連鎖の最初の宛先だけです。
同じ origin へのリクエストが外部の ID プロバイダへリダイレクトすると、注入したヘッダはすべてそこへ届きます。ハンドラは、その遷移を見ません。

そこで、ハンドラはリダイレクトを自分で追います。
条件に合うリクエストには、次のように `max_redirects=0` を指定して `route.fetch` を呼びます。

```python
route.fetch(
    headers={**request.all_headers(), **{k.lower(): v for k, v in values.items()}},
    max_redirects=0,
)
```

この呼び出しは、元のリクエストの全ヘッダに、注入するヘッダを重ねます。
`request.headers` は `Cookie` ヘッダを含まないため、これを土台にするとセッションが失われます。土台に `request.all_headers()` を使うのは、この理由です。
注入する名前は小文字にそろえるので、ページが送る同名のヘッダを置き換えます。
ハンドラは、受け取った応答を `route.fulfill` で返します。
`3xx` の応答は、そのままブラウザへ返します。
ブラウザは `Location` を新しいリクエストとして追い、そのリクエストは再びハンドラに届いて、自分の origin で判定されます。
どの scope にも合わない遷移は `route.fallback()` に回り、注入したヘッダを持たずに出ていきます。

この設計は、1 つの振る舞いに依存します。ハンドラが fulfill したリダイレクトは、どのエンジンでも route ハンドラに再び届く必要があります。
spike の作業単位は、この振る舞いを Chromium、Firefox、WebKit で測り、実装に進むかどうかの関門になります。
fulfill したリダイレクトがハンドラを通らないエンジンがあれば、この項目はそこで止まります。そのエンジンで `sameOrigin` を主張する前に、設計へ戻ります。

この設計には、もう 1 つの代償があります。
`route.fetch` は Playwright 自身のリクエストコンテキストからリクエストを送り、`route.fulfill` が返す前に応答を最後まで読みます。タイムアウトのデフォルトは 30 秒です。
条件に合うリクエストが 30 秒を超えると、シナリオは失敗し、メッセージはリクエストとタイムアウトを示します。
タイムアウトで `route.fallback()` に回すことはしません。ヘッダなしで送ると、後の assertion で失敗して、原因が隠れるためです。

条件に合うストリーミング応答は、ページへ一度に届くか、タイムアウトでシナリオを失敗させるかのどちらかになります。Server-Sent Events、long poll、chunked の応答、大きなダウンロードが該当します。
spike は、これらの応答も測ります。ブロックが無ければ動くページを壊す場合は、リダイレクトと同じく、この項目は設計へ戻ります。

### 証跡とマスク

manifest には、注入した Cookie の名前、注入したヘッダの名前、各ヘッダの scope を残し、値は残しません。
`network.json` の各交換には、`injectedHeaders` のリストが加わります。ハンドラがそのリクエストへ足したヘッダの名前です。
リストがないか空なら、足していません。そのため、古い証跡も有効なままです。
scope が守られたかは、宛先の origin を含まない scope のヘッダを `injectedHeaders` に持つ交換を探して確かめます。

注入したヘッダはハンドラが送るので、ページ側のリクエストオブジェクトには現れません。
そこで、コレクタは、注入した各ヘッダを、値をマスクして交換の `requestHeaders` に合流させます。
`request` の assertion にはヘッダの条件がないので、注入したヘッダは照合できません。

この確認には限界があります。web のネットワークコレクタは、page だけを監視します。Service Worker やポップアップのページが出すリクエストは交換として記録されないので、印がないことは何の証明にもなりません。Web Worker のリクエストが交換になるかは、spike で測ります。

値を証跡に残さないための規則は 4 つです。

| 規則 | 内容 |
|---|---|
| ヘッダ名のマスク | 注入したヘッダの名前を、その実行のマスク対象に加えます（[BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction-ja.md)）。値は、デフォルトで `network.json` でマスクされます。 |
| Cookie の値のマスク | 既存の `cookie` と `set-cookie` のデフォルトが、各交換に出る Cookie の値をマスクします。 |
| storageState の扱い | storageState ファイルは生きたトークンを含むため、実行ディレクトリへ複写しません。 |
| フックの出力のマスク | `context` の値が読むフックのエントリは、`mask: true` を書いた場合と同じようにマスクします。[BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md) が、各エントリのログと出力ファイルを実行ディレクトリへ複写するためです。 |

### 設計方針との関係

ブロックは、最初のステップの前に適用する固定のデータです。
待機、分岐、Large Language Model（LLM）の呼び出しは、ブロックに含まれません。実行は決定的なままで、判定は assertion が持ちます。
値は、テスト対象のアプリに属し、config とシナリオに置くので、ツールはアプリ非依存のままです。

### この設計が扱わないこと

ブラウザの状態を、ファイルへ保存し戻すことはしません。必要なら、後続の項目で `saveState` ステップを足せます。
`document.cookie` への書き込みや、ページ内でのスクリプト実行も、扱いません。
`headers` を設定しているあいだ、条件に合う応答は、ページへ少しずつは届かず、最後まで読んでからまとめて届きます。理由は「リダイレクトの扱い」に書いたとおりです。

## 検討した代替案

**UI でログインする。** シングルサインオン、多要素認証、CAPTCHA の後ろでは成り立ちません。
成り立つ場合でも、全シナリオに、時間と壊れる箇所を足します。しかも、そのシナリオが試したい部分ではありません。

**http ステップでログインし、その Cookie を渡す。** `http` ステップは、読んだ値を変数に入れます。
しかし、その値をブラウザコンテキストへ移す経路がありません。その経路を作ると、この項目の機能を別の名前で作ることになります。

**スクリプトのステップで `document.cookie` を書く。** スクリプトのステップはありません。
ページ内のスクリプトは、`httpOnly` の Cookie も入れられません。セッション Cookie の多くは、その形です。

**storageState ファイルだけを受け付ける。** コマンドがファイルを書き、config がそのパスを指します。
変更は最小で、この項目は、それを 1 つのフィールドとして残します。ただし、ヘッダを運べず、シナリオごとの上書きもできないので、動機の 2 つの場面が残ります。

**context の `extra_http_headers` でヘッダを付ける。** 呼び出しは 1 行で済みますが、scope がありません。
すべてのヘッダをすべての origin へ送るので、動機に書いた漏洩が起きます。

**scope のデフォルトを `all` にする。** 多くのテストツールのデフォルトと合います。
デフォルトを誤ると、秘密がアプリの origin の外へ出ます。`sameOrigin` をデフォルトにした場合、`all` を望む作者の手間は 1 行です。そのため、デフォルトは安全な側に倒します。

## 進捗

> 作業の進行に合わせて更新してください。チェックリストは「詳細設計」の MECE な作業分解（作業単位ごとに
> 1 つのチェックボックス）に対応し、ログには変更内容と時期を古い順に、PR へのリンクとともに記録します。

- [x] spike（実装に進むかの関門）。Chromium だけで実施した。クラウドセッションでは Firefox と WebKit を取得できず、この 2 つのエンジンは未計測である。
  Chromium では、fulfill したリダイレクトが route ハンドラに再び届かない。そのため、scope 付きヘッダのハンドラは、リダイレクトをまたいで scope を保てない。
  終わらない Server-Sent Events のストリームは、`route.fetch` がタイムアウトまで応答を溜めるので壊れる。
  fetch して fulfill した応答の `Set-Cookie` は、Cookie の保管先に入る。ロングポーリング、チャンク応答、20 MiB の応答は動くが、まとめて届く。
  Web Worker のリクエストは route を通り、ネットワークコレクタにも届く。Service Worker のリクエストは route を通るが、コレクタには届かない。
- [x] スキーマと統合規則：`subject.context`（`cookies` と `storageState`）の定義と、lease の前のトークン置換。
  `${hooks.*}` の静的検査とスクラッチディレクトリは、後続の範囲で追加した。
- [x] コンテキストへの配線：`storage_state` と `add_cookies`、`reset_context` と `relaunch` での再適用。
  直接書いた `storageState` のパスは、スイートのルートの内側に限る。`${hooks.*}` から組み立てたパスは、スクラッチディレクトリの内側に限る。
- [x] ~~リダイレクトを自分で追う scope 付きヘッダのハンドラと、モックのハンドラの `fallback()` への切り替え。~~
  - spike の結果、fulfill したリダイレクトはハンドラを通らず、ストリーミング応答も壊れた。ヘッダの半分は後続のアイテム「Chromium の Web ブラウザから、送り先を限ったリクエストヘッダーを送る」に移し、このアイテムは Cookie とストレージステートを扱う。上の「詳細設計」のうち`headers`に関する部分は、後続のアイテムが置き換える。対象は「ヘッダの scope」と「リダイレクトの扱い」の節、ブロックの`headers`の行である。「2 つの階層の統合」と「証跡とマスク」のヘッダに関する文も含む。いずれも、このアイテムの予定する作業ではない。
- [x] 証跡：manifest の名前とデフォルトのマスク。manifest、HTML レポート、JUnit、CTRF に、注入した Cookie 名とステートファイルの有無を残す。
  `context` の値が読むフックは、`mask: true` と同じ扱いでマスクする。`injectedHeaders` の一覧はヘッダの半分に属するので、含めていない。
- [x] テストと、ログイン手順を持たない実 backend のシナリオ、両言語のドキュメント。

ログは次のとおりです。

- [#2782](https://github.com/bajutsu-e2e/bajutsu/pull/2782) — Chromium で spike を実施した。fulfill したリダイレクトが route ハンドラを通らず、ストリーミング応答も壊れるため、ヘッダの単位は設計に戻す。`subject.context` の Cookie とストレージステートを出荷した。スキーマと統合規則、単一ターゲットと複数ターゲットの両方での lease 前のトークン置換、ドライバーが作るすべてのコンテキストへの適用である。
- [#2804](https://github.com/bajutsu-e2e/bajutsu/pull/2804) — 証跡の単位、`demos/web` の `signed_in.yaml`、ドキュメントを追加した。設計のうち次の 2 つは出荷していない。`${hooks.*}` のトークンから組み立てる `storageState` のパス（作業ディレクトリを含む）と、ブロックの `${hooks.*}` トークンに対する読み込み時の検査である。どちらも [#2805](https://github.com/bajutsu-e2e/bajutsu/issues/2805) で追跡する。
- [#2818](https://github.com/bajutsu-e2e/bajutsu/pull/2818) — `storageState` のパスを `${hooks.*}` のトークンから組み立てられるようにした。コマンドは `BAJUTSU_SCRATCH_DIR` を受け取り、読み込み時には統合後のブロックのトークンを検査する。

## 参考

- `bajutsu/common/drivers/playwright/playwright_driver.py`（`_new_context`）
- `bajutsu/common/drivers/web_network.py`（`WebNetworkCollector._on_route`）
- [Playwright `BrowserContext` リファレンス](https://playwright.dev/python/docs/api/class-browsercontext)
