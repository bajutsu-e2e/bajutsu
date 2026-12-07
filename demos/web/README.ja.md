# Playwright backend による Web デモ

[English](README.md)

このデモは、小さな静的 web アプリを Bajutsu の **Playwright** backend（[BE-0041](../../roadmaps/BE-0041-web-playwright-backend/BE-0041-web-playwright-backend-ja.md)）で駆動します。iOS のデモと違い **Mac も Simulator も不要**で、`make check` と同じツールチェーンの Linux 上で動きます。

## 構成

| パス | 役割 |
|---|---|
| `app/index.html` | テスト対象アプリ。onboarding → login → counter、`/api/sync` へ POST する Sync ボタン（ネットワークレーンのリクエスト）、加えてハンドオフデモ用のデバイス検証フロー。素の JS、安定した `data-testid` の id |
| `app/help.html` | `index.html` のどこからもリンクされておらず、アドレスでしか開けないページ。`scenarios/navigate.yaml` が開きます |
| `app/ids.html` | `data-testid` を持たないページ。アクセシブルな名前のないアイコンボタンを含め、要素は素の `id` 属性だけを持ちます。`scenarios-ids/plain_ids.yaml` が操作します（[BE-0543](../../roadmaps/BE-0543-web-id-attribute-selector-config/BE-0543-web-id-attribute-selector-config-ja.md)） |
| `scenarios-ids/plain_ids.yaml` | `ids.html` の要素を `id` だけで指定します。`web-ids` ターゲットでは成功し、`idAttributes` を持たない `web-ids-off` では失敗しなければなりません |
| `app/signin.html` と `app/welcome.html` | 送信で別ページへ遷移するフォームと、遷移先のページ。`scenarios/form_navigation.yaml` が操作します |
| `scenarios/smoke.yaml` | 決定論的なスモークシナリオ（iOS デモと同じ step/expect スキーマ） |
| `scenarios/navigate.yaml` | `navigate` ステップで `help.html` を開き、相対参照で元のページへ戻ります（[BE-0464](../../roadmaps/BE-0464-web-navigate-step/BE-0464-web-navigate-step-ja.md)） |
| `scenarios/form_navigation.yaml` | `signin.html` のフォームに入力して送信し、遷移先のページを検証します。遷移を伴うタップの回帰テストです（[#2432](https://github.com/bajutsu-e2e/bajutsu/issues/2432)） |
| `app/account.html` と `state/signed-in.json` | セッション Cookie と保存済みプロフィールを表示するページと、プロフィールを持つ Playwright のストレージステートファイルです |
| `scenarios/signed_in.yaml` | ログイン手順なしで `subject.context` により `account.html` をサインイン済みで開きます。ブロックがないとサインアウト状態になることも確かめます（[BE-0529](../../roadmaps/BE-0529-web-browser-context-auth-injection/BE-0529-web-browser-context-auth-injection-ja.md)） |
| `scenarios/html_attribute.yaml` | ホーム画面の `docs.link` の `href` を検証します。続いて `panel.load` をタップし、パネルの `data-state` が `loading` から `ready` に落ち着いて `aria-busy` が外れるのを待ちます（[BE-0466](../../roadmaps/BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion-ja.md)） |
| `app/widget.html` | `data-testid` もテキストもアクセシブルネームも持たないカレンダーのセルを並べたページです。チームが手を加えられないウィジェットのマークアップを想定しており、`scenarios/css_selector.yaml` が操作します |
| `scenarios/css_selector.yaml` | `widget.html` のカレンダーの日付を `css` セレクタで選び、`css` を使った `exists` と `count` のアサーションでページを検証します。`css` は最後の手段で、監査が使用数を数えます（[BE-0542](../../roadmaps/BE-0542-web-css-selector-escape-hatch/BE-0542-web-css-selector-escape-hatch-ja.md)） |
| `scenarios/network.yaml` | ネットワークスモーク（[BE-0282](../../roadmaps/BE-0282-real-backend-network-coverage/BE-0282-real-backend-network-coverage-ja.md)）。モックされ、キャプチャされる `POST /api/sync` が秘密情報を運びます。`network` タグを付けてあるので、既定の `e2e`（`--no-network`）はこれを除外します |
| `network/assert_redaction.py` | 永続化された `network.json` が Sync リクエストの秘密情報をマスクしていることを確認します。run の文法ではアサートできない redaction のギャップを塞ぎます |
| `record/goals.txt` | `make -C demos/web record` が記述の起点にする自然言語ゴール |
| `record/record_offline.py` | `record` のオフライン版（API キー不要）。同じループを keyword agent と FakeDriver で回す |
| `record/record_handoff_offline.py` | human-in-the-loop ハンドオフデモのオフライン版（キー不要）。実際の一時停止・再開を、台本化したエージェントと応答者で回す |
| `demo.config.yaml` | `targets.web`（`platform: web` ＋ `subject.url` ＋ `paths.scenarios` ＋ `evidence.redact`、`subject.id` なし）。id 属性のレーン用に `web-ids` と `web-ids-off` のターゲットも持ちます |
| `codegen/smoke.spec.ts` | `scenarios/smoke.yaml` から**生成**してチェックインした Playwright テスト。codegen 実コンパイルゲートのフィクスチャ（[BE-0293](../../roadmaps/BE-0293-codegen-playwright-real-compile/BE-0293-codegen-playwright-real-compile-ja.md)）で、iOS 側の `ComponentsUITests.swift` の web 版です |
| `codegen/package.json`・`codegen/playwright.config.ts` | `@playwright/test` ランナー（Python の `web` extra と同じ Playwright バージョンにピン留め）とその設定。spec に焼き込まれたポートで `app/` を配信します |
| `Makefile` | `web-deps` / `app-serve` / `e2e` / `e2e-network` / `e2e-id-attributes` / `codegen-e2e` / `record` / `record-handoff` / `record-offline` / `record-handoff-offline` |

## 実行

```bash
make -C demos/web e2e
```

このコマンドは、web backend をインストールし（`uv sync --extra web` ＋ `playwright install chromium`）、`app/` を `127.0.0.1:8787` で配信し、スモークシナリオを Playwright backend で実行して、サーバを後始末します。実行は完全に決定論的で、合否はシナリオの機械アサーション（カウンタが `2` を示す）だけから決まり、LLM は関与しません。

`e2e` は、Android のレーンと同じく `BAJUTSU_MIN_WAIT_TIMEOUT` を `E2E_WAIT_FLOOR`（既定は `10` 秒）に設定します。これにより、ステップの `assert` はこの下限の範囲でポーリングします。`scenarios/html_attribute.yaml` にはこのポーリングが必要です。パネルの `data-state` は、タップのあと約 400 ミリ秒のあいだ `loading` のままだからです。アサーションが成功した時点でポーリングは終わるので、この下限は上限としての待ち時間であって、固定の待機ではありません。値は `make -C demos/web e2e E2E_WAIT_FLOOR=<秒数>` で上書きできます。

手で触る（または Web UI を向ける）には、`make -C demos/web app-serve` を実行し <http://127.0.0.1:8787/index.html> を開きます。

## ネットワークスモーク（BE-0282）

上の既定の `e2e` は `--no-network` で実行するので、実ネットワーク経路を一度も動かしません。ネットワークスモークはその逆で、page.route の介入、`requestfinished` のキャプチャ、`mocked` の来歴フラグ、そして実際にキャプチャした証拠の redaction を動かします。

```bash
make -C demos/web e2e-network
```

このコマンドは `app/` を配信し、**Sync account** ボタン（`Authorization` ヘッダと `password` ボディフィールドを運ぶ実際の `POST /api/sync`）をタップして、`network` タグの付いた [`scenarios/network.yaml`](scenarios/network.yaml) を **network を有効にして** 実行します。[`mocks:`](scenarios/network.yaml) のエントリがその POST に `201` で応答します（実サーバがあれば `404` を返すはずです）。そのため、status `201` でキャプチャされた exchange は、ネットワークではなくモックが応答したことの証拠になります。

シナリオの `request` アサーションが、決定論的な介入・キャプチャの確認です。続いて [`network/assert_redaction.py`](network/assert_redaction.py) が永続化された `network.json` を読み、次の条件が一つでも欠ければ失敗します。

- exchange が `mocked` です
- status が `201` です
- 両方の秘密情報がマスクされています
- リクエストの秘密でない `account` フィールドが、値ごと残っています

最後の条件がないと、ボディ全体を置き換えたり、値をすべてマスクしたりする redactor も通ってしまいます。どこにも LLM はありません。合否はそのアサーションとチェックだけで決まります。

このレーンは [BE-0282](../../roadmaps/BE-0282-real-backend-network-coverage/BE-0282-real-backend-network-coverage-ja.md) の web 側です。CI では `network (playwright)` ジョブとして走ります。まずシグナルとして着地させ、CI で安定を確認できたので、現在は必須の `E2E (web)` ゲートに昇格しています（BE-0282）。**Android にも対応物ができました**（[BE-0283](../../roadmaps/BE-0283-android-network-capture/BE-0283-android-network-capture-ja.md)）。`android-e2e.yml` の `network (adb)` が、BajutsuAndroid のアプリ側インターセプタを使って実エミュレータのトラフィックをキャプチャします。インターセプタは `adb reverse` 越しにホスト側コレクタへ報告します。ここでの Playwright のブラウザ内介入とは transport が異なりますが、判定は同じ `request` アサーションが下し、Android 側のジョブもこのジョブと同様にゲートに入っています。

## codegen 実コンパイルゲート（BE-0293）

上の `e2e` は、Bajutsu *自身* の Playwright backend を実行時に駆動するもので、codegen の出力には一切触れません。`bajutsu codegen --emit playwright` はこれとは別の経路で、シナリオを単体の `@playwright/test` ファイルへ変換します。チームが自分たちの Playwright CI で、Bajutsu ランタイムも AI も使わずに実行するためのものです。`tests/test_codegen_playwright.py` は出力ソースを文字列として検査しますが、codegen が本来主張していること、すなわち「生成されたファイルが実際に動く本物のネイティブテストである」という点は確認できません。このゲートがそのギャップを埋めます。

```bash
make -C demos/web codegen-e2e
```

このゲートは、[`scenarios/smoke.yaml`](scenarios/smoke.yaml) から [`codegen/smoke.spec.ts`](codegen/smoke.spec.ts) を再生成し、その出力を実際の `@playwright/test` ランナーで実 Chromium に対して実行します。ランナーは TypeScript をトランスパイルして実行するので、この確認は `tsc --noEmit` の構文チェックではなく、コンパイル*かつ*実行です。最後に、出力が**チェックイン済みのフィクスチャからドリフトしていれば失敗させます**（エミッタとフィクスチャが黙って乖離しないようにします）。必要なのは Node/npm だけで（ランナーは我々の Python backend ではなく行き先のフレームワークです）、Simulator も macOS も要りません。

このゲートは、iOS 側の `codegen (xcuitest)` ゲート（`demos/showcase` の `ui-test`。生成した `ComponentsUITests.swift` を `xcodebuild test` でビルドして実行します）の web 版です。CI では `web-e2e.yml` の `codegen (playwright)` ジョブになります。このジョブは、まず**シグナル**として着地し（マージはブロックせず報告のみ）、`network (playwright)` がそうだったように、安定を確認してから必須の `E2E (web)` ゲートへ昇格する予定です（[BE-0293](../../roadmaps/BE-0293-codegen-playwright-real-compile/BE-0293-codegen-playwright-real-compile-ja.md)）。

## 記録（record）

record（Tier 1）は記述の経路です。AI が自然言語のゴールと現在の画面を読み、`run` があとで AI なしにリプレイする決定論的なシナリオを書き出します。この経路は `make -C demos record` の web 版で、変わるのは backend だけです（Simulator ではなくブラウザ）。

```bash
make -C demos/web record          # 実 Claude が Playwright backend を駆動（ANTHROPIC_API_KEY が必要）
make -C demos/web record GOAL="Get started, then increment the counter three times and confirm it shows 3."
```

このコマンドは `app/` を配信し、[`record/goals.txt`](record/goals.txt) のゴールに向けて実 Claude を走らせ、記述したシナリオを gitignore 対象の `tmp/` ファイルに書き出します。web アプリが安定した `data-testid` の id を公開しているので、Claude は `scenarios/smoke.yaml` と同じ id ベースのきれいなセレクタで記述します。API キーが要るのは web ではこの record 経路だけで、上の決定論的な `run`／`e2e` には要りません。

キーもブラウザも無い場合は、オフライン版が同じ record ループを再現します。実際の `Observation → Proposal` プロトコルと出力シナリオはそのままです。各ステップをインメモリの FakeDriver 上の要素に結びつけるのは決定論的な keyword agent なので、`make check` のツールチェーンで動きます。

```bash
make -C demos/web record-offline                                   # 既定のゴール
uv run python demos/web/record/record_offline.py "get started, increment twice, check the counter shows 2"
```

## human-in-the-loop ハンドオフ（BE-0179）

一部のステップは、AI が供給できない何かで塞がれます。たとえば、out-of-band で届くワンタイムの検証コードです。`record` はそのようなステップで一時停止し、人に引き渡し、応答を受け取り、実際の画面を観測し直して再開します（[BE-0179](../../roadmaps/BE-0179-record-human-handoff/BE-0179-record-human-handoff-ja.md)）。人がループに入るのはオーサリングの最中だけで、記録したシナリオは決定論的な `run` の経路に人を置かずに再生されます。

AI が一時停止したときにブラウザを操作できるよう、このデモは **headed** で実行します。

```bash
make -C demos/web record-handoff   # 実 Claude ＋ headed ブラウザ（ANTHROPIC_API_KEY が必要）
```

AI は **Verify a device** を押し、コード画面に着き、そのコードを知り得ないと判断して（`ask_human` のターン）一時停止します。ブラウザに表示されたコードを入力して **Verify** を押し、ターミナルのプロンプトに `done` と答えて再開してください。ループは検証済み画面を観測し直して完了します。

キーもブラウザも生身の人も無い場合は、オフライン版が同じ一時停止・再開を再現します。実際のハンドオフ契約と record ループはそのままに、台本化したエージェントと応答者で回すので、`make check` のツールチェーンで動きます。

```bash
make -C demos/web record-handoff-offline
```

## コアとの対応

web アプリは `data-testid` 属性を公開します。これは iOS の accessibilityIdentifier の web 版です。シナリオの `{ id: counter.increment }` セレクタは、他のどの backend とも**同じ** `resolve_unique` / `find_all` の決定論コアで解決されます。Playwright driver が変えるのは、セレクタを満たす属性（`data-testid`）と、タップの送り方（確定した frame 中心を座標クリック）だけです。[drivers → Playwright](../../docs/ja/drivers.md#playwrightweb) を参照してください。
