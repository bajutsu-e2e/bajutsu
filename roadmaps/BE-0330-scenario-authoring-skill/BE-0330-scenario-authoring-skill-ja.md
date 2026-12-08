[English](BE-0330-scenario-authoring-skill.md) · **日本語**

# BE-0330 — ソースコードからシナリオを起草し自己検証まで行う Claude Code スキルを配布する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0330](BE-0330-scenario-authoring-skill-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0330") |
| 実装 PR | [#2833](https://github.com/bajutsu-e2e/bajutsu/pull/2833) |
| トピック | オーサリング体験 |
<!-- /BE-METADATA -->

## はじめに

本項目では、Claude Code 向けのスキルを配布します。Claude Code は、Anthropic のコーディングエージェントの Command Line Interface（CLI）です。このスキルは、`bajutsu` の配布物に同梱するパッケージとして提供します。

スキルは、対象自身のソースコードを読み取ります。読み取った内容から、`bajutsu.config.yaml` のエントリと、対象の最初のシナリオファイルを起草します。起草した内容は、`run` がすでに備えているデバイス不要のツール群で検証します。開発者は、Simulator やブラウザ、エミュレータを起動する前に、この検証を終えられます。

パッケージには、スキル専用の短い手順書を同梱します。手順書のそばには、文法と用語をすでに定義している 5 つの文書を、一字一句そのまま複製して置きます。5 つのうち 3 つは scenarios.md、dsl-grammar.md、configuration.md です。残る 2 つは selectors.md と glossary.md です。手順書は、5 つの文書に書かれているルールを書き直しません。手順書の役割は、オーサリングの流れを組み立てることです。

新設する `bajutsu skill install` コマンドは、パッケージをコピーします。コピー元は、インストール済みの `bajutsu` です。コピー先は、対象プロジェクトの `.claude/skills/` です。インストールしたコピーは、そのプロジェクトがすでに依存している `bajutsu` のバージョンと、常に一致します。

## 動機

[新しいターゲットのオンボーディング](../../docs/reference/config.md)は、現在 5 段階の手作業です。まず、対象の識別子規約を適用します。次に、`targets.<name>` の config エントリを 1 つ追加します。必要なら、`setup:` のプレリュードを切り出します。`bajutsu doctor` で検証します。最後に、新しい識別子を参照するシナリオを配置します。

シナリオ文法の参照資料を一度も開いたことのない開発者は、5 つの文書を同時に頭に置かなければなりません。

- [`configuration.md`](../../docs/reference/config.md) は、config の形を扱います。
- [`scenarios.md`](../../docs/reference/scenario/README.md) と [`dsl-grammar.md`](../../docs/reference/scenario/README.md) は、ステップ構文を扱います。
- [`selectors.md`](../../docs/reference/scenario/selectors.md) は、どのセレクタ種別が安定しているかを扱います。
- [`glossary.md`](../../docs/reference/glossary.md) は、他の 4 つの文書が前提とする用語を扱います。

開発者は、対象のソースコードも読まなければなりません。動かす価値のある識別子を、すべて見つけ出すためです。

[`record`](../BE-0012-action-capture-record/BE-0012-action-capture-record-ja.md) は、この負担をすでに減らしています。ただし、稼働中の対象を操作できる開発者に対してだけです。Claude は、稼働中の対象を探索します。そして、画面で観測した内容からシナリオを書きます。

コーディングエージェントには、この「ライブなツリーに接地する」という性質は不要です。Claude Code は、対象プロジェクト自身のリポジトリの中にすでに存在しています。そのため、`accessibilityIdentifier` や `data-testid`、`resource-id` の値を、ソースコードから直接読み取れます。Simulator やブラウザ、エミュレータを起動する必要はありません。

配布する手順書には、2 つのルールを含めます。2 つのルールが、ソースコードへのアクセスを安全なオーサリングへと変えます。ルールがなければ、ソースコードへのアクセスだけでは、「AI が合否を決める」という発想に近づいてしまいます。本ロードマップは、この発想をすでに退けています（[ロードマップ → 取り込まない](../README-ja.md#取り込まない既に充足--スコープ外)）。

第一に、手順書は、起草する各ステップを識別子に接地させることを要求します。その識別子は、スキルが対象のソースコードの中で実際に見つけたものでなければなりません。ゴールが必要とする要素に、まだ識別子が付いていない場合があります。その場合、スキルは不足そのものを報告します。不安定なセレクタを発明して、不足を覆い隠すことはありません。

第二に、手順書は、完成したドラフトを 4 つの読み取り専用ツールに通すことを要求します。`run` は、4 つのツールをすでに備えています。4 つとは、`lint`、`audit`、`trace --explain`、`doctor --scenario --environment-only` です。4 つのツールは、いずれもモデルを呼びません。いずれも、合否を決めません。スキルの判定は、「文法として整っている」までにとどまります。「合格している」までは進みません。

唯一の権威ある確認は、今までと変わりません。開発者自身が、稼働中の対象に対して `bajutsu doctor --target <name>` を実行します。あるいは、最初の `bajutsu run` を実行します。オンボーディングは、もともとこの手順を求めています。本項目はこの境界をどこにも動かさないので、プライムディレクティブ 1 は保たれます。

## 詳細設計

> **注記（2026-12-08）：** 4 つ目の検査は `doctor --scenario --capabilities-only` として実装しました。
> `--environment-only` は起動済みの端末がないと終了 1 になるため、ソースコードだけから書いた
> ドラフトは通過できません。

### 1. パッケージの構成が文法の唯一の正本を守る

パッケージのソースは、本リポジトリの `bajutsu/scenario_author_skill/` に置きます。パッケージには、2 種類のファイルを持たせます。

- `SKILL.md`：手順書です。以下の作業手順、バックエンドごとの識別子の見つけ方、自己検証のループを記述します。手順書は、意図的に短く保ちます。参照文書のルールを書き直さず、参照文書へ道筋をつけるだけの役割にとどめます。
- `references/`：次の 5 つの文書を、一字一句そのまま複製したものです。
  - `docs/scenarios.md`
  - `docs/dsl-grammar.md`
  - `docs/configuration.md`
  - `docs/selectors.md`
  - `docs/glossary.md`

既存のバイリンガル文書チェックと同じ仕組みのテストを、新たに用意します。このテストは、`references/` 以下のいずれかのファイルが `docs/` の対応ファイルから 1 バイトでも乖離すると、`make check` を失敗させます。文法の唯一の正本は、`docs/` に置いたままとします。同梱するコピーは、同期されたミラーにとどめます。保守担当者が単独で書き換えて、正本からずれることはありません。

シナリオの JavaScript Object Notation（JSON）Schema は、そもそも複製しません。代わりに手順書は、スキル自身に `bajutsu schema` を実行させます。対象プロジェクトには、`bajutsu` がすでにインストールされています。そのため、正本の形は常にインストール済みのバージョンそのものです。古びるコピーは存在しません。

### 2. `bajutsu skill install` が対象プロジェクトへパッケージを展開する

`bajutsu skill install [--dest .claude/skills/bajutsu-scenario-author] [--force]` は、新しいコマンドです。Claude は不要です。インストール済みの `bajutsu` から、パッケージを対象プロジェクトへコピーします。

動詞には `export` ではなく `install` を選びます。`bajutsu` にはすでに `export` コマンド（[BE-0060](../BE-0060-run-report-zip-export/BE-0060-run-report-zip-export-ja.md)）があり、完了した run を zip へアーカイブします。その `export` は、結果を `bajutsu` の外へ持ち出す向きです。新しいコマンドの役割は逆向きで、同梱したパッケージをプロジェクトの中へ持ち込みます。`install` はこの向きを言い表す語であり、`export` を無関係な 2 つ目の意味から解放します。

パッケージは、通常のパッケージデータとして同梱します（[`pyproject.toml`](../../pyproject.toml)）。force-include の仕組みは不要です。この仕組みは、`bajutsu/_xcuitest_runner/**` という別件のためだけに存在します。このディレクトリは生成物を置く場所なので、リポジトリの `.gitignore` が除外しています。force-include がなければ、hatchling はこのディレクトリを取りこぼします。

展開先がすでに存在する場合、コマンドは終了コード非ゼロで終わります。ただし、例外が 1 つあります。以前のインストール自身が生成した展開先です。`--force` を付けると、この確認を上書きします。`bajutsu` をアップグレードした後は、そのまま再実行するだけで済みます。パッケージは、新しくインストールされたバージョンへ常に更新されます。

### 3. 手順書は推測ではなく必ずソースコードにドラフトを接地させる

手順書は、スキルを次の 4 つの手順に沿って進めます。

1. **バックエンドを特定します。** バックエンドは、web、iOS、Android のいずれかです。手順書は、対象プロジェクト自身の形から判断します。ブラウザフレームワークを含む `package.json` は web の目印です。`.xcodeproj` は iOS の目印です。Gradle モジュールは Android の目印です。
2. **既存の安定した識別子を、ソースコードの中から見つけます。** 手順書は、バックエンドごとの目印を読み取ります。web では `data-testid` 属性を探します。iOS では `accessibilityIdentifier` の設定を探します。Android では `resource-id` / `testTag` を探します。対応関係の正本は、[`selectors.md`](../../docs/reference/scenario/selectors.md)の `id` の行です。スキルは、対象のソースツリーを直接読み取ります。Claude Code のセッションは、実行しているリポジトリへの読み取りアクセスを、すでに持っています。
3. **`targets.<name>` とシナリオのステップを起草します。** 手順 2 で見つけた識別子だけを使います。ドラフトは、[`selectors.md`](../../docs/reference/scenario/selectors.md) の安定度のはしごに従います。id ベースのセレクタは、座標を使うジェスチャーやインデックスに常に優先します。識別子のない要素がゴールに必要な場合、スキルは不足を報告します。報告では、対象の名前空間規約に沿った名前を示します（[`configuration.md`](../../docs/reference/config.md)）。スキルは、不安定なセレクタへ後退して不足を覆い隠しません。後退は、決定論を第一に置くプライムディレクティブ 2 への違反です。
4. **自己検証ループを実行します。** ループは、次の作業単位 4 で定義します。手順書は、ドラフトを準備完了と報告する前に、このループを実行します。

### 4. デバイス不要の自己検証ループがドラフトと開発者のあいだに立つ

手順書は、スキルがドラフトを準備完了と報告する前に、4 つのツールを要求します。要求する順序は、次のとおりです。

第一に、`bajutsu lint` が、ドラフトが文法として妥当かを確認します。

第二に、`bajutsu audit` が、ドラフトの安定度の判定を確認します。この判定には、Fragile なセレクタを含んではいけません。含む場合、スキルはそのステップを自ら書き直します。Fragile の指摘を、他人の問題として報告することはありません。

第三に、`bajutsu trace --explain` が、広すぎる capture policy のルールを検出します。最初の実行がそのルールのコストを払う前に検出します。

第四に、スキルは `bajutsu doctor --target <name> --scenario <file> --environment-only` を実行します。これは capability プリフライトです。選択したバックエンドが、ドラフトの使う構文をすべてサポートすることを確認します。

4 つのツールは、いずれも読み取り専用です。いずれも、すでに `bajutsu` の Claude 不要の経路です（[`ai-boundary.md`](../../docs/concepts.md)）。手順書へ組み込んでも、新しいモデル呼び出しはどこにも増えません。

4 つすべてに通ってはじめて、スキルの報告はドラフトの準備完了を告げます。その前には告げません。報告は、開発者が次に行うべき手順も名指しします。それは、唯一の権威ある確認です。稼働中の対象に対する `bajutsu doctor --target <name>`、または最初の `bajutsu run` です。

### 5. ドキュメント

- [`docs/getting-started/ios.md`](../../docs/start/ios.md) と [`web.md`](../../docs/start/quickstart.md) には、既存の「AI でオーサリングする」節があります。それぞれの節に、小節を追加します。追加する小節は、対象をまだ稼働させていない開発者向けに、`record` に代わるソースコード接地の選択肢として `bajutsu skill install` を紹介します。Android 向けの getting-started ページは未作成です。それまでの間、Android バックエンドの導入手順は [`docs/configuration.md`](../../docs/reference/config.md) に記載します。
- [`docs/cli.md`](../../docs/reference/cli.md) に、新しい `skill install` コマンドを `lint` / `schema` の隣で記載します。
- [`docs/ai-boundary.md`](../../docs/concepts.md) に、`skill install` の新しい行を追加します。行は Claude 不要の列に置きます。コマンド自体は、ファイルをコピーするだけです。あわせて、注記を添えます。注記は、インストールしたスキルが行うドラフト作成の位置づけを示します。ドラフト作成は、外部エージェントである Claude Code の内部で実行されます。Claude Code は、`bajutsu` の既存の Claude 不要のコマンドを呼び出します。ドラフト作成そのものは `bajutsu` のコードパスではないので、独自の行は持ちません。

## 検討した代替案

* **専用に凝縮した新しいチートシートの執筆**（既存文書の同梱ではなく）。却下しました。文法の説明を手作業で別に持てば、`scenarios.md` と `dsl-grammar.md` のどちらかが変わった最初の瞬間に、チートシートの対応する編集を伴わないまま乖離するおそれがあります。手順書は、重複せずに、同梱した文書への道筋をつけるだけにとどめます。これによって、「手早く参照できる」という同じ目的を別の方法で達成します。
* **`bajutsu` リポジトリの Git submodule としてのバンドル配布。** 却下しました。理由は 3 つあります。
  * submodule は、わずか数個のファイルのために、本モノレポの全履歴を持ち込みます。
  * submodule のチェックアウトは、つまずきの多い操作として知られています。`--init --recursive` の付け忘れや、detached `HEAD` がその例です。普段 submodule を使っていない contributor には、特に大きな負担になります。
  * submodule は、新鮮さの基準を `bajutsu` のバージョンではなく Git の ref に結び付けます。対象プロジェクトは、`bajutsu` のバージョンを自身の依存管理ですでに扱っています。
* **手作業のコピー&ペースト手順の文書化**（新しい CLI コマンドの見送り）。より小さな v1 として検討しました。getting-started にパッケージのインストール先を示し、開発者に手作業でのコピーを委ねる案です。却下しました。開発者は、`bajutsu` のアップグレード後に、手作業のコピーをやり直し忘れます。すると、コピーがインストール済みのバージョンの受け付けるスキーマから、誰にも気づかれないまま乖離します。`bajutsu skill install` は、小さな 1 つのコマンドで、この乖離を避けます。
* **`record` や `crawl` へのソースコード読み取りの追加**（別スキルを設けるのではなく）。却下しました。`record` と `crawl` は、稼働中の対象を操作するための `bajutsu` の Python コードパスです。この 2 つに任意のソースツリーを読む力を教え込めば、「ツールが対象を操作する」と「コーディングエージェントがソースコードからドラフトする」という境界が曖昧になるおそれがあります。さらに、`bajutsu` 自身に、ソースコードを読むエージェント的な振る舞いを埋め込む必要が生じます。この振る舞いは、Claude Code をスキルとして呼び出せば、もともと無償で得られます。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] **パッケージの構成** — `bajutsu/scenario_author_skill/` への `SKILL.md` と `references/` の配置。
  `docs/` との乖離チェックの `make check` への組み込み。
- [x] **`bajutsu skill install`** — 新しい CLI コマンド、wheel パッケージング、`--dest` / `--force`。
- [x] **手順書** — バックエンドの特定、バックエンドごとの識別子の見つけ方、ソースコード接地のドラフト
  作成、識別子不足の報告。
- [x] **自己検証ループ** — `lint` → `audit` → `trace --explain` → `doctor --scenario
  --capabilities-only` の手順書への組み込み。Fragile 時の書き直しルール付き。
- [x] **ドキュメント** — getting-started の小節、`cli.md`、`ai-boundary.md`。

ログ：

- [#2833](https://github.com/bajutsu-e2e/bajutsu/pull/2833) — 5 つの作業単位すべて。手順書と `docs/` の 5 ページの逐語コピーを持つ
  `bajutsu/scenario_author_skill/` を追加し、コピーが元のページから乖離すると `make check` が失敗する
  テストを加えました。Claude-free の `bajutsu skill install` を追加し、目印のファイルで前回のインストールを
  その場で更新できるようにしました。`--environment-only` は起動済みの端末がないと失敗するため、端末不要の
  4 つ目の検査として `doctor --scenario --capabilities-only` を追加しました。コマンドは両言語で文書化しました。

## 参考

- [`docs/configuration.md`](../../docs/reference/config.md)：ターゲットのオンボーディングと識別子の命名規約です。
- [`docs/scenarios.md`](../../docs/reference/scenario/README.md) と [`docs/dsl-grammar.md`](../../docs/reference/scenario/README.md)：このスキルがドラフトの拠り所とする文法です。
- [`docs/selectors.md`](../../docs/reference/scenario/selectors.md)：安定度のはしごです。
- [`docs/glossary.md`](../../docs/reference/glossary.md)：他の 4 つの同梱文書が前提とする用語です。
- [`docs/ai-boundary.md`](../../docs/concepts.md)：Claude 不要と Claude を使う経路の分離です。
- [BE-0012](../BE-0012-action-capture-record/BE-0012-action-capture-record-ja.md)：`record` です。このスキルが補完する、稼働中の対象を操作する [Tier 1](../../docs/reference/glossary.md) のオーサリング経路です。
- [ロードマップ → 取り込まない](../README-ja.md#取り込まない既に充足--スコープ外)：本提案が距離を置く、退けられた「AI が合否を決める」という発想です。
