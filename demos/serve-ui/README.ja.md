# Playwright backend による serve Web UI の dogfood

[English](README.md)

このデモでは、Bajutsu が**自分自身**の `serve` Web UI をテストします。テスト対象は serve のシングル
ページアプリで、**Playwright** backend（[BE-0041](../../roadmaps/BE-0041-web-playwright-backend/BE-0041-web-playwright-backend-ja.md)）で
駆動します。[demos/web](../web) と同じく **Mac も Simulator も不要**で、`make check` と同じツールチェーンの
Linux 上で動きます。Web UI の決定的なリグレッション網であり、合否は機械的なアサーションだけから決まり、LLM は
関与しません。

## 構成

| パス | 役割 |
|---|---|
| `dogfood.config.yaml` | `targets.webui`（`platform: web` ＋ `subject.url`（起動中の serve）＋ `hooks.beforeRun` / `hooks.afterRun`、`subject.id` なし） |
| `inner.config.yaml` | 内側の serve が読む config。web デモの `web` target に加え、fan-out 専用の Android target `zz-fanout-android` を持つ（BE-0465） |
| `fanout/scenarios/` | `zz-fanout-android` が dispatch する 2 つのプレースホルダーシナリオ。実行はされない |
| `web-scenarios/` | `demos/web/scenarios` のコピー（gitignore 済み）。実行のたびに `make web-scenarios` が作り直す。fan-out はこのディレクトリを zip にするので、`../web/scenarios` のようなパスは運べない |
| `fanout/placeholder.apk` | `zz-fanout-android` が指すアプリの代わりのファイル。dispatch はアプリのファイルが無いと拒否するため、存在する必要がある |
| `scenarios/shell-navigation.yaml` | サイドバー（Evidence / Run / Authoring / Insights / Trash）が表示中の画面を入れ替える |
| `scenarios/appearance.yaml` | 外観メニューが OS 設定に追従し、ライトとダークを切り替えられる |
| `scenarios/sidebar.yaml` | サイドバーが Evidence と Run の構成要素を並べ、それ以外の画面には出ない |
| `scenarios/crawl-form.yaml` | Crawl フォームが bind したターゲットと既定の探索予算を持つ |
| `scenarios/crawl-history.yaml` | evidence ライブラリに並ぶ過去の crawl が画面マップを表示し、未探索のフロンティアが残る crawl には「Continue exploring」を出す。Crawl タブで開くと読み取り専用になる（past-crawl バッジ）。コミット済みの `fixtures/crawl-runs` の run で駆動する |
| `scenarios/design.yaml` | Admin の Design がデザイントークン契約の全グループ（色、状態、文字、余白、形、モーション）を一覧する |
| `scenarios/modals.yaml` | config ブラウザと Settings パネルの開閉。AI provider は明示選択が必要（既定なし。選ぶまで Save は拒否される） |
| `scenarios/config-sources.yaml` | config モーダルが三つのバインド元（`--root` を一覧するファイルブラウザ、Git 指定、バンドルのアップロード）をすべて提示する |
| `scenarios/replay-contract.yaml` | 束ねた config が Replay のピッカーに届く（config → `/api/targets` → `/api/scenarios`） |
| `scenarios/replay-tools.yaml` | 選択中のシナリオに determinism grade が付き（BE-0145）、codegen が Playwright テストとして書き出し（BE-0137）、readiness パネル（BE-0148）が提示される |
| `scenarios/record-form.yaml` | Record の Save はシナリオが存在するまで disabled。goal フィールドは入力を受け取る |
| `scenarios/author-modes.yaml` | Author の Capture / Edit / Enrich モード切り替えが各モードのコントロールを出し分ける |
| `scenarios/author-editor.yaml` | Edit モードの Load が YAML エディタを埋めて grade を付ける。不正な YAML はインラインの problems パネルに出る（BE-0138） |
| `scenarios/evidence.yaml` | Web UI の最初の画面である evidence ライブラリ（BE-0554）。失敗した run の行が失敗したステップを示し、レポートはアクションペインの隣に読み取り専用で開く。Triage はレビューモードでだけ出る。フィルタで一覧を絞り込み、同じシナリオの 2 つの run をステップごとに比較し、共有 URL で run や比較を開く |
| `scenarios/stats.yaml` | Stats ビューが run のダッシュボードを読み込む（BE-0102） |
| `scenarios/coverage.yaml` | Compute がターゲットの coverage マップを描画する（BE-0146） |
| `scenarios/replay-fan-out.yaml` | Replay の fan-out の切り替えで、run-set が使わない欄が隠れる。Android target ではシナリオを run-set パネルへ fan-out し、Stop all が全行を取り消す（BE-0465、BE-0484） |
| `scenarios/platform-ui.yaml` | 各パネルは選択中の target のプラットフォームに応じた操作だけを表示する。web target では iOS 用デバイス UI（simulators / workers / erase）ではなく headed トグルが出る |
| `scenarios/panel-resize.yaml` | タイル区切り一本のドラッグは隣接する二枚だけを再配分し、三枚目に触れない |
| `Makefile` | `web-deps` / `serve-ui` / `e2e` |

## 実行

```bash
make -C demos/serve-ui e2e
```

このコマンドは web backend（`uv sync --extra web` ＋ `playwright install chromium`）を入れ、
`bajutsu serve` を起動します。この serve は `inner.config.yaml` を読み、[web デモ](../web)の target を
再利用するので、Web UI のドロップダウンには実在のアプリとシナリオが並びます。続けて Tier A のシナリオで
Web UI を Playwright backend から駆動し、serve を畳みます。serve は `make serve` を通さず、直接起動
します。dogfood は Web 限定で、XCUITest ランナーも iOS の actuator も関わらないからです。

Web UI を手で触るには、`make -C demos/serve-ui serve-ui` を実行して <http://127.0.0.1:8799/> を開きます。

CI は、serve UI に触れる PR ごとにこのデモをゲートします。[`.github/workflows/web-e2e.yml`](../../.github/workflows/web-e2e.yml)
の `dogfood (serve UI)` ジョブが、Linux 上で `make -C demos/serve-ui e2e` を走らせます（BE-0189）。

## コアとの対応

Web UI のコントロールは `data-testid` 属性を持ちます。iOS の accessibilityIdentifier に相当する Web 側の id で、
ビューごとに名前空間を切っています（`nav.*`、`view.*`、`record.*`、`replay.*`、`crawl.*`、`author.*`、
`stats.*`、`coverage.*`、`settings.*`、`config.*`、`upload.*`）。
シナリオの `{ id: nav.replay }` という selector は、ほかの backend と**同じ** `resolve_unique` / `find_all` の
決定性コアで解決します。

シナリオがアサートするのは、LLM も device もなしに決定性コアが確かめられることだけです。

- どの `<main>` ビューとどのモーダルが存在するか（SPA は `hidden` 属性で切り替えるので、Playwright
  backend はアクティブなものだけを見ます）
- ボタンが enabled か disabled か
- フィールドやピッカーが持つ値

この範囲に絞るので、この dogfood は **Tier 2** にとどまります。AI 駆動の Record と Crawl の run
（モデルと device が要る）は、LLM を run/CI ゲートから締め出すのと同じ規則で、ここでは対象外です。

二つの状態は、意図して間接的にアサートします。レポート系のペイン（Stats、Coverage、run のレポート）は
**shadow root** に描画され、要素クエリはその中を覗けません。そこで該当シナリオは、light DOM の
プレースホルダ（`stats.empty` / `coverage.empty`）がツリーから*消える*ことをアサートします。これは
「描画パスが走った」ことと正確に一致します。また Record の Generate ボタンは Claude への到達可能性
（BE-0101）でゲートされ、これはホスト側の状態なので、シナリオは存在だけをアサートし、enabled かどうかは
アサートしません。

## 機能カバレッジマップ

機能の一覧は [docs/ja/web-ui.md](../../docs/ja/web-ui.md) です。serve Web UI のユーザーに見える挙動は
すべてそこに文書化されており、下の表はその一つひとつを dogfood のシナリオに対応づけます。dogfood が
動かせない機能は理由つきで列挙するので、黙って未カバーのものはありません。どの機能もサーバ側は
`tests/` の決定的な pytest（`make check` のゲート）が覆っており、AI 駆動のフローは**設計上**
（プライムディレクティブ 1）どの決定的ゲートからも除外されます。

| Web UI の機能（docs/ja/web-ui.md） | シナリオ |
|---|---|
| サイドバーが画面を切り替える | `shell-navigation.yaml` |
| 外観メニュー（既定は OS 追従。切り替えて戻す） | `appearance.yaml` |
| サイドバー（Evidence と Run の構成要素を並べ、それ以外の画面には出ない） | `sidebar.yaml` |
| パネルのリサイズが隣接ペアに閉じる | `panel-resize.yaml` |
| config モーダルの開閉 | `modals.yaml` |
| config の 3 ソースの提示（`--root` を一覧するファイルブラウザ、Git 指定、アップロード枠） | `config-sources.yaml` |
| Settings：既定 provider なし、Save 拒否、選ぶまで provider 固有欄は非表示、model / effort の上書きの提示 | `modals.yaml` |
| Record フォーム：YAML ができるまで Save と ▶ Run は無効、goal は入力を受け取る | `record-form.yaml` |
| Readiness（doctor）パネルが Record と Replay にある | `replay-tools.yaml` |
| bind した config が Replay のピッカーを埋める | `replay-contract.yaml` |
| evidence ライブラリ：失敗したステップを示す行、読み取り専用のレポートとアクションペイン、レビューモード、フィルタ、比較、共有 URL | `evidence.yaml` |
| 選択中シナリオの determinism audit バッジ | `replay-tools.yaml` |
| codegen の書き出し（Playwright emit の提示、コードとファイル名、閉じる） | `replay-tools.yaml` |
| プラットフォーム対応のコントロール（web では iOS デバイス UI を隠し headed を出す） | `platform-ui.yaml` |
| Replay の fan-out の切り替え（fan-out が使わない欄の非表示） | `replay-fan-out.yaml` |
| run-set パネル（dispatch したシナリオごとに 1 行、Stop all による各行の取り消し） | `replay-fan-out.yaml` |
| Crawl フォーム：bind したターゲット、既定の予算（1 / 50 / 200）、Start の提示 | `crawl-form.yaml` |
| 過去の crawl：ライブラリが保存済みマップを描画し、Crawl で開くと読み取り専用になり（past-crawl バッジ）、plan ツリーがそのマップを描画する | `crawl-history.yaml` |
| Crawl の続きを探索する：未探索のフロンティアが残る過去の run が continue コントロールを出す | `crawl-history.yaml` |
| Author のモード切替が各モードのコントロールを出し分ける | `author-modes.yaml` |
| Author の Edit：Load が YAML を埋めて grade を付け、不正な YAML はインライン lint が指摘する | `author-editor.yaml` |
| Stats ダッシュボードの描画 | `stats.yaml` |
| Coverage マップの計算と描画 | `coverage.yaml` |

**dogfood が動かさないもの（理由つき）：**

- **AI 駆動のフロー**：Record の Generate、Crawl の Start と、その「続きを探索する」/ 枝刈りブランチの
  **resume**（どちらも crawl を起動します）、Enrich の提案、Claude での Triage。ゲートの合否経路に
  LLM を置かないという設計により、どの決定的な網からも除外します。`crawl-history.yaml` は continue
  コントロールが**提示される**ことをアサートし、クリックはしません。
- **保存済みの run の内側のフロー**：埋め込みレポートの中身、visual の Approve、Triage の開始
  （ルールベースでも）、Coverage の run 合成。レポートは要素クエリが届かない shadow root に描画され、
  Approve や Triage はコミット済みの fixture を書き換えてしまうためです。背後の operation は pytest が
  覆っています。evidence ライブラリと過去の crawl は、ホスト側の状態ではなくコミット済みの
  `fixtures/crawl-runs` の run を読むので、決定的にアサートします。
- **run 実行の往復**：Replay の Run と Record の ▶ Run は入れ子の `bajutsu run`
  （ブラウザテストの中のブラウザ）を起動します。BE-0058 で先送りにしています。
- **ネイティブ `<select>` の選択操作**：座標タップの web backend はネイティブのドロップダウンを
  開けません。「provider を選ぶ／ターゲットを変える」の先にあるもの（API キーの保存、Bedrock の
  欄、provider 固有のフロー）は、選択前の状態だけをアサートします。唯一の例外は
  `replay-fan-out.yaml` で、`selectOption` ステップで Replay の target を設定します。
  Android のジョブを処理できる稼働中の worker がなく、Stop all がすべて取り消すため、その fan-out は実行されません。
- **ブラウザのネイティブ UI**：アップロードのファイル選択、codegen の Copy（クリップボード）と
  Download、トークンログインの `prompt()` ダイアログは、ページの DOM にありません。
- **ホスト依存の状態**：Generate / Start の enabled とゲートのバナー（Claude への到達可能性）、
  doctor のチェック*結果*（ホストのツールを調べます）。存在はアサートし、結果はアサートしません。
- **環境で形が変わるレイアウト**：狭幅のスタック表示（ドライバに viewport の制御がありません）と、
  パネルを移動する ⠿ グリップのドラッグ（多段のポインタ操作。タイルの*計算*は
  `panel-resize.yaml` が守っています）。
- **別 config の bind、キーの保存、サインイン**：ほかのシナリオ全部の足元にある共有のサーバ状態を
  書き換えるため、dogfood はダイアログの開閉だけを行います。書き換え自体は pytest が覆っています。

## スコープ（現状）

web backend は座標でタップするため、ネイティブの `<select>` ドロップダウンを操作できません。これらのシナリオは、
オプションを切り替えるのではなく、ページ読み込み時の**状態**（ドロップダウン操作を要しません）をアサート
します。唯一の例外は `replay-fan-out.yaml` で、`selectOption` ステップでオプションを切り替えます。
残りの `<select>` の駆動と AI の往復は、dogfood のロードマップ項目で今後の課題として追跡します。
