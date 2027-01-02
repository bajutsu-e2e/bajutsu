[English](BE-0603-static-security-rules.md) · **日本語**

# BE-0603 — プロジェクト固有の静的セキュリティルールをゲートに加える

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0603](BE-0603-static-security-rules-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **承認済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0603%22) |
| トピック | セキュリティ強化 |
| 関連 | [BE-0067](../BE-0067-code-quality-gate-hardening/BE-0067-code-quality-gate-hardening-ja.md), [BE-0387](../BE-0387-ruff-lint-rule-expansion/BE-0387-ruff-lint-rule-expansion-ja.md) |
<!-- /BE-METADATA -->

## はじめに

`make check` が実行する、Bajutsu 固有の静的セキュリティチェックを提案します。標準ライブラリだけで書いた AST スクリプト `scripts/lint_security.py` と、人が付けるラベルのもとでだけ増えるコミット済み例外台帳（exemption ledger）の組です。ゲートにある汎用ツールは、Bajutsu 自身の作りから導かれるルールを表現できません。たとえば、ツールが開いてよい URL スキーム、`serve` のリクエストが届いてよいパス、検証なしで subprocess に渡してよい argv 要素、YAML ローダーを呼んでよい場所です。スクリプトがそれらを符号化し、台帳が既存の例外を、散らばった `noqa` ではなく、数えられて理由の付いた項目に変えます。

## 動機

`make check` と CI は合わせて、依存関係の監査（pip-audit）、シークレット検出（gitleaks）、ワークフローの lint（zizmor）、`security-extended` レベルの CodeQL をすでに実行しています。ruff の `S` ルール（[BE-0067](../BE-0067-code-quality-gate-hardening/BE-0067-code-quality-gate-hardening-ja.md)）は、Bandit の汎用パターンを受け持ちます。これらはどれも、コード一般についての問いに答えるツールです。Bajutsu で何が危険かは、どれも知りません。コストは次の3点に表れています。

1. **例外が散らばり、数えられていません。** 執筆時点で `bajutsu/` には、Bandit 系の `# noqa: S<数字>` の付いた行が49あります（`SLF` と `SIM` は接頭辞 `S` を共有しますがセキュリティルールではなく、単純な `# noqa: S` の検索は64行に一致します）。うち27が `S310`（`urlopen` だけでなく `Request(...)` も対象）で、14ファイルにまたがります。加えて `pyproject.toml` に `S506`、`S607`、`S310` のファイル単位の無視があります。`S310` の無視が指す `bajutsu/common/runner/launch_server.py` はすでに存在せず、数えられない例外がコードより長く残る例になっています。`S603` は全 subprocess 呼び出し（`bajutsu/` の直接呼び出しは38箇所）で無視されています。マーカーが1つ増えても、レビュアーが差分の1行を見るだけで、合計が増えたことは誰にも伝わりません。
2. **繰り返し見つかった欠陥は、プロジェクト固有の形をしていました。** いくつかの強化項目は、汎用ルールでは名指しできないパターンを直しています。[BE-0116](../BE-0116-udid-argument-validation/BE-0116-udid-argument-validation-ja.md)は、`-` で始まる値が subprocess の argv に届く問題を塞ぎました。[BE-0121](../BE-0121-serve-csrf-host-allowlist/BE-0121-serve-csrf-host-allowlist-ja.md)は、リクエスト面に Origin と Host の検査を加えました。[BE-0174](../BE-0174-scenario-ref-path-containment/BE-0174-scenario-ref-path-containment-ja.md)は、シナリオの参照をスイートのルート内に閉じ込めました。[BE-0131](../BE-0131-run-artifact-permissions/BE-0131-run-artifact-permissions-ja.md)は、成果物ファイルのモードを制限しました。いずれも人がコードを読んで見つけ、1度だけ直したもので、argv、パス、ファイルモードの形については、同じ形が新しいモジュールに現れるのを止める仕組みがありません。
3. **構造的に安全なコードは、汎用ツールからは見えません。** `bajutsu/common/_yaml.py` は `SafeLoader` のサブクラスで `yaml.load` を呼びます。ruff は呼び出しを名前で検出するため、リポジトリはファイル全体で `S506` を無視しています。この無視は、後でそのファイルが安全でないローダーに切り替わっても隠してしまいます。

出荷後に確認できる違いは次のとおりです。承認された経路の外での `urlopen`、安全でないローダーでの `yaml.load`、`shell=True`、包含検査のない `serve` でのリクエスト由来のパス結合、あるいは `# noqa: S<数字>` マーカーをもう1つ加えるプルリクエストは、ルールとファイルを示すメッセージとともに `make check` で失敗します。台帳の合計はレビュアーが差分で読める数であり、人が付けるラベルのもとでしか増えません。

対象外は、動作中の `serve` HTTP 面に対する動的な異常系テスト、自動化 GitHub App のトークンスコープ、OpenSSF Scorecard です。以下のルールが守るランタイム防御とスコープ境界は、すでに[BE-0121](../BE-0121-serve-csrf-host-allowlist/BE-0121-serve-csrf-host-allowlist-ja.md)と[BE-0129](../BE-0129-serve-scope-boundary/BE-0129-serve-scope-boundary-ja.md)が定めています。

## 詳細設計

三大原則は保たれます。チェックはソースの静的解析で、モデル呼び出しを含まず、決定的で、オフラインです。扱うのはコードであってシナリオではないため、アプリごとの設定には触れません。

### 1. チェッカー：Semgrep ではなく標準ライブラリの AST スクリプト

`scripts/lint_security.py` は、`bajutsu/` 配下の全 `.py` を `ast` で解析し、`path:line: SECnnn message` の形で報告します。`scripts/lint_be_refs.py` などの `scripts/lint_*.py` ゲートと同じ型で、純粋かつオフラインです。`make lint-security` ターゲットから実行し、`check:` の一覧に加えます。`ci.yml` はゲートの各ステップを手で列挙しているため、`make lint-security` のステップを加えます。`tests/ci/test_ci_mirrors_gate.py` がそれを要求します。

Semgrep を選ばない理由は4つあります。

- **新しいツールチェーンを持ち込みません。** リポジトリは `uv sync` ですべてを入れます。Semgrep は PyPI にあるので dev グループへ入れれば動きますが、大きなネイティブエンジンが付き、ルールパックとメトリクスのネットワーク経路をオフラインのゲート向けに切る必要があり、コードの変更なしに検出結果が変わりうるバージョン周期も抱えます。スクリプトにはどれもありません。
- **ルールがリポジトリの知識を必要とします。** いくつかのルールは、このリポジトリ自身のヘルパー（包含検査、検証済み識別子、承認された URL オープナー）を参照します。Python なら直接書けますが、Semgrep のパターンでは、ヘルパー名を第2の言語へ写すことになります。
- **この範囲では能力差がありません。** Semgrep OSS のテイント解析は関数内に限られ、関数単位の AST パスでできることと同じです。以下のルールは意図的にその深さで書くため、`SEC004` はリクエスト値を追跡せず、リテラルでない結合をすべて検出します。
- **ラチェットは共通のコードです。** 台帳（単位2）に必要な計数と書き換えの処理は、どちらを選んでも Python で書きます。

ルールが15個程度を超えるか、関数をまたぐテイントが必要になったときは、Semgrep を再検討します。ルールは小さな1つのインターフェース（解析済みモジュールから検出結果への関数）の背後に置くので、後で移行しても台帳はそのまま使えます。

### 2. 例外台帳とそのラチェット

リポジトリルートの `security-exemptions.json` は、受け入れた例外を `{rule, path, scope, count, reason}` の形で記録します。`scope` は行番号ではなく、囲む関数またはクラスの修飾名なので、無関係な編集で台帳が揺れません。ルール群に `SEC000` を含め、`bajutsu/` にある Bandit 系のマーカー（`# noqa: S<数字>`。接頭辞を共有する `SLF` と `SIM` は含めません）をファイルごとに数えます。（この項目に `scope` は付きません。）現在の49個は初日から台帳に入り、ラベルなしには増えません。

ラチェットは、[`docs/contributing/gate-and-ci.md`](../../docs/contributing/gate-and-ci.md) のカバレッジのラチェットに倣います。

- 台帳に項目のない検出は失敗します。
- 台帳の count が実際の検出数より多い項目（解消された例外）も失敗し、`make security-exemptions` の実行を促します。例外を消すのと同じプルリクエストで台帳が縮み、古い項目が同じスコープの後の退行を隠すことはありません。
- 項目の追加や count の引き上げは、マージベースに対する台帳の差分です。`accept-coverage-drop` と同種の、人が付けるラベルのあるプルリクエストでのみ通ります。どの項目も、空でない `reason` が必要です。同じ変更が、`rule`、`count`、`reason` が同じで `scope` または `path` だけが異なる項目を削除する場合、新しい項目にラベルは要りません。削除した1つの項目が許容する新しい項目は、多くても1つです。囲むスコープの改名や移動は、この形になります。
- この比較はローカルでも動きます。`git merge-base HEAD origin/main` を使い、`origin/main` がなければ比較を飛ばしてその旨を表示し、`ACCEPT_SECURITY_EXEMPTION=1` では失敗にせず新しい項目を報告します（`ACCEPT_COVERAGE_DROP=1` に倣います）。正当な例外を加える開発者が、通り抜けられない pre-push フックに遭うことはなく、マージはCI のラベルが引き続き守ります。

### 3. 最初のルール

各ルールはまず報告のみのモードで出荷し、どのルールもゲートを落とす前に、初回の実行で誤検出を測ります。下の表は出発点の候補一覧です。ノイズが多すぎると分かったルールは、単位3で落とすか形を変えます。

| ルール | 検出するもの | ruff や CodeQL が扱えない理由 |
|---|---|---|
| `SEC001` ネットワークオープン | スキーム（http/https）と、設定由来の URL ではリダイレクト連鎖を検査する承認済みオープナー以外での `urlopen`、`build_opener(...).open`、`http.client` 接続 | ruff の `S310` は全呼び出しを検出し、保護された呼び出しと保護されていない呼び出しを区別できません。13箇所の `urlopen` 呼び出しはすべて `noqa` が付いており、4箇所の `build_opener` 呼び出しは ruff がそもそも検出しません。 |
| `SEC002` subprocess の argv | リテラルでない実行ファイル（要素0）、および `bajutsu/serve/` では、台帳の項目でも名前付きバリデーターの結果でもないリテラルでない argv 要素。直接の `subprocess.*` 呼び出しに加え、`serve` が多くのプロセスを起動する際に通る注入済みスポナー（`state.popen(...)` と `popen=` 引数）も対象にする | ruff の `S603` は、呼び出しが argv リストなので全体で無視されています。[BE-0116](../BE-0116-udid-argument-validation/BE-0116-udid-argument-validation-ja.md)は、弱すぎたバリデーターの代償を示しています。このルールは、そうした値をすべて名前付きでレビュー可能なバリデーターに通させます。 |
| `SEC003` デシリアライズ | `Loader` が `SafeLoader` を基底に持つクラスでない `yaml.load`、および `marshal`/`shelve` の使用 | `_yaml.py` のファイル単位の `S506` 無視は残します。ruff がカスタムローダーを一律に拒否するためです。このルールは、無視が隠すものを、ローダーの基底クラスの検査で補います。 |
| `SEC004` serve のパス結合 | `bajutsu/serve/` で、いずれかのオペランドが、名前付きの包含ヘルパーの戻り値ではないリテラルでない `str` である `/` 結合、`Path(...)`、`os.path.join`、`open` | ハンドラーは値をストアや操作へ渡し、結合は別の場所（たとえば成果物ストアの `_resolve`）で起きるため、関数単位のテイント検査ではほとんど何も見つかりません。そこでルールを反転し、`serve` のリテラルでない結合はすべてヘルパーか台帳の項目を必要とします。初期の台帳が大きくなることは受け入れます。 |
| `SEC005` 成果物のモード | 制限的なモードを設定するヘルパーを通らない、実行成果物ディレクトリへの書き込み | [BE-0131](../BE-0131-run-artifact-permissions/BE-0131-run-artifact-permissions-ja.md)を退行チェックとして符号化します。 |

ruff がすでに失敗とするもの（`shell=True`、`os.system`、`pickle`、`yaml.unsafe_load`）はこれらのルールで繰り返さず、1つのルールに互いにずれうる2つの出所を持たせません。ルールを抑止できるのは台帳だけで、インラインのマーカーは使いません。数を唯一の正とするためです。

### 4. 作業の単位

1. **チェッカーの骨格と `SEC000`。** スクリプト、`make lint-security` ターゲット、`check:` と `ci.yml` への組み込み、現在のマーカーから `SEC000` を種にした台帳。`tests/` のテストは、ルールごとに小さな正例と負例のソースを使います。
2. **ラチェットの意味論。** 台帳の3つの検査（改名の許容と `ACCEPT_SECURITY_EXEMPTION=1` の抜け道を含め、ローカルでも実行）、台帳を縮める書き換えの `make security-exemptions`、ラベルで許可する引き上げ。`ci.yml` のステップがラベルを読み、カバレッジフロアのステップと同様にベースコミットと比較します。`auto-approve.yml` はラベルがあるときに自動承認を保留し、ラベルが人によるゲートになるようにします。
3. **`SEC001` から `SEC005`。** 1ルールずつ、まず報告のみとし、検出が修正されるか理由付きで台帳に入った時点で強制に切り替えます。`SEC001` が承認済みオープナーのヘルパーを1つ必要とする場合、その導入はこの単位に含まれます。
4. **ドキュメント。** [`docs/contributing/gate-and-ci.md`](../../docs/contributing/gate-and-ci.md) の節と、各ルールと代わりに書く安全な形を並べた短いページまたは節。

### 用語集

用語集は出荷済みの挙動だけを記すため、実装のプルリクエストが、次の項目をカテゴリページ `docs/reference/glossary-tooling.md` に書きます。

- **セキュリティルール（security rule）**：`scripts/lint_security.py` が `bajutsu/` に対して実行する、`SECnnn` で識別されるプロジェクト固有の静的チェック。
- **例外台帳（exemption ledger）**：コミット済みの `security-exemptions.json`。セキュリティルールに対して受け入れた例外の一覧で、人が付けるラベルなしには縮む方向にしか変わらない。

## 検討した代替案

- **Semgrep のカスタムルール。** 設計の1節に挙げた4つの理由で、今は採りません。ルール数や必要なテイントの深さが AST スクリプトを超えた場合は、Semgrep を代替の第一候補とします。
- **ruff のルール追加やプラグイン。** ruff にはプラグイン API がなく、ルールからリポジトリのヘルパーを参照できません。汎用ルールで得られる分は、[BE-0387](../BE-0387-ruff-lint-rule-expansion/BE-0387-ruff-lint-rule-expansion-ja.md)がすでに取りました。
- **import-linter の契約。** レイヤー分離には適しますが（[BE-0129](../BE-0129-serve-scope-boundary/BE-0129-serve-scope-boundary-ja.md)を参照）、契約が縛るのは import であって、呼び出しの引数ではありません。
- **CodeQL のカスタムクエリパック。** テイントをうまく表現できますが、CodeQL は GitHub 上でしか動かず、ローカルの `make check` には入りません。違反に気づくのは push のあとになります。
- **`serve` の動的な異常系テスト。** 提案者の判断で対象外にしました。これらは挙動を試すもので、本項目はその挙動を生むソースを調べます。
- **台帳なしで、`noqa: S<数字>` をすべて失敗にする。** すっきりしますが、49個の修正や書き換えを1つのプルリクエストに詰め込むことになり、1トピック1ブランチの原則に反します。台帳は同じ最終状態へ段階的に到達します。

## 進捗

> 作業の進行に合わせて更新します。チェックリストは「詳細設計」の MECE な作業分解（作業単位ごとに1つのチェックボックス）に対応し、ログには変更内容と日付を古い順に、PR へのリンク付きで記録します。

- [ ] 単位 1：チェッカーの骨格、ゲートと `ci.yml` への `make lint-security`、既存マーカーから種にした `SEC000`。
- [ ] 単位 2：ラチェットの意味論、`make security-exemptions`、ラベルで許可する引き上げ（`ci.yml` と `auto-approve.yml` の変更を含む）。
- [ ] 単位 3：`SEC001` から `SEC005`。それぞれまず報告のみ、のちに強制。
- [ ] 単位 4：`gate-and-ci.md` とルール一覧のドキュメント。

## 参考

- [BE-0067](../BE-0067-code-quality-gate-hardening/BE-0067-code-quality-gate-hardening-ja.md)：ruff の `S` ルールを有効にし、`SEC002` が補う `S603` の全体無視を定めました。
- [BE-0387](../BE-0387-ruff-lint-rule-expansion/BE-0387-ruff-lint-rule-expansion-ja.md)：ruff の汎用ルール選択を広げた項目で、汎用ルールの効果が頭打ちになる地点です。
- [BE-0116](../BE-0116-udid-argument-validation/BE-0116-udid-argument-validation-ja.md)、[BE-0121](../BE-0121-serve-csrf-host-allowlist/BE-0121-serve-csrf-host-allowlist-ja.md)、[BE-0129](../BE-0129-serve-scope-boundary/BE-0129-serve-scope-boundary-ja.md)、[BE-0131](../BE-0131-run-artifact-permissions/BE-0131-run-artifact-permissions-ja.md)、[BE-0174](../BE-0174-scenario-ref-path-containment/BE-0174-scenario-ref-path-containment-ja.md)：`SEC002`、`SEC004`、`SEC005` は、0116、0174、0131 の欠陥を一般化します。0121 と 0129 は、ルールが並び立つランタイム防御とスコープ境界です。
- [`scripts/lint_be_refs.py`](../../scripts/lint_be_refs.py)：標準ライブラリだけのゲートスクリプトの前例。
- [`pyproject.toml`](../../pyproject.toml)：ruff の `S` 設定とファイルごとの無視。
