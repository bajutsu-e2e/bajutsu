[English](BE-0595-native-code-format-lint.md) · **日本語**

# BE-0595 — Swift と Kotlin のコードに対する厳格な整形と lint

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0595](BE-0595-native-code-format-lint-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0595%22) |
| 実装 PR | [#3138](https://github.com/bajutsu-e2e/bajutsu/pull/3138), [#3286](https://github.com/bajutsu-e2e/bajutsu/pull/3286) |
| トピック | コードベース品質・技術的負債 |
<!-- /BE-METADATA -->

## はじめに

この項目では、Bajutsu が出荷する 2 つのネイティブコードに、formatter と linter をもっとも厳格な設定で導入します。1 つは [`BajutsuKit/`](../../BajutsuKit) の Swift コードで、アプリ組込みライブラリと XCUITest ランナーから成ります。もう 1 つは Kotlin コードです。対象は次の 3 ディレクトリです。

- [`BajutsuAndroid/`](../../BajutsuAndroid)
- [`BajutsuAndroidUIAutomatorServer/`](../../BajutsuAndroidUIAutomatorServer)
- [`IdentifierTool/`](../../IdentifierTool)

先に Swift を進めます。Kotlin は同じ原則に従って後から進めます。

## 動機

Python のコアは、ゲート（`make check`）の `ruff` と厳格な `mypy` で検査しています。ネイティブコードには同等の検査がありません。書き方や危うい構文を指摘できるかは、レビュアーの気づき次第です。SwiftLint の全ルールを有効にした最初の実行では、Swift コードに約 8,200 件の指摘が出ました。

この変更が届いたかは、次の 2 点で確かめられます。

- 指摘を持ち込む pull request では、チェックが失敗する。
- `main` で `make lint-swift` と `make lint-android` を実行しても、指摘は出ない。

## 詳細設計

両方の言語は、次の原則を共有します。

- ツールが持つルールは、opt-in や実験的なものも含めてすべて有効にする。
- ルールを無効にするのは、formatter や他のルールと矛盾する場合か、採用していない依存を要求する場合に限る。理由は設定ファイルの該当箇所に書く。
- 基準は指摘ゼロとする。既存の指摘を記録するベースラインは持たない。
- レイアウトは formatter が決める。linter には別のレイアウトを要求させない。
- ソース中の抑制は、修正すると公開 API かプラットフォームのシグネチャか振る舞いが壊れる箇所に限る。理由を併記する。
- 言語ごとに、指摘を報告する `make` ターゲットを 1 つ持つ。自動で直せるものは `make format` で書き換える。
- CI はすべてのツールのバージョンを固定する。新しいリリースのルールが、無関係な pull request で有効になるのを防ぐためである。
- 振る舞いと、アプリがリンクするライブラリの公開 API は変えない。

### 単位 1：Swift の設定

SwiftLint は `opt_in_rules: all` と `strict` で動かします（[`.swiftlint.yml`](../../.swiftlint.yml)）。`swift-format` は Xcode に同梱されており、全ルールを有効にします（[`.swift-format`](../../.swift-format)）。SwiftLint で無効にするルールは次のとおりです。

| ルール | 理由 |
|---|---|
| `contrasted_opening_brace` | 波括弧の位置が `swift-format` と矛盾する |
| `prefer_nimble` | テストが使っていない matcher ライブラリを要求する |
| `trailing_comma` | 末尾カンマは `swift-format` が管理する |
| `redundant_self` | `explicit_self` と正反対の要求になる |
| `unused_declaration` | プロトコルの実装や、別のビルド構成が使うコードを報告する |

### 単位 2：Swift の既存の指摘を解消する

機械的な修正には、2 つのツールの自動修正と `sourcekit-lsp` が推論した型を使います。残りは手で直します。ビルドと振る舞いが保たれることは、`swift test` と 2 通りのコンパイル構成と iOS 向けのランナーのビルドで確かめます。

### 単位 3：Swift のゲートと CI

[`scripts/lint_swift.sh`](../../scripts/lint_swift.sh) が 2 つのツールを実行します。`make check` はこのスクリプトを `lint-swift` として呼びます。macOS 以外ではスキップします。`swift-format` の結果を CI と揃えるには Apple のツールチェインが必要だからです。macOS 以外のホストの分は、[`swift.yml`](../../.github/workflows/swift.yml) の `lint` ジョブが補います。

### 単位 4：SwiftLint の analyzer ルール

未使用の import や未使用の宣言などを調べる analyzer ルールは、コンパイラのログを読みます。`make lint-swift-analyze` は macOS と iOS 向けのパッケージと、ランナーをビルドして 3 つのログを読みます。CI はこのターゲットを実行します。クリーンビルドが必要なので、`make check` には含めません。`unused_import` では、片方のプラットフォームだけが必要とするシステムの import を残します。

### 単位 5：Kotlin の設定

Swift では 2 つのツールが担う役割を、Kotlin では次の 3 つで分担します。

| ツール | 役割 |
|---|---|
| `ktlint` | formatter とスタイルのルール。実験的なルールも有効にする |
| `detekt` | 静的解析。全ルールを有効にする |
| Android Lint | プラットフォームのルール。全チェックを有効にし、警告はエラーにする |

`detekt` のレイアウト関連のルールは、`ktlint` と食い違えば無効にします。`detekt` はクラスパスなしで実行するため、型解決を必要とするルールは働きません。showcase アプリは、Swift と同じく対象外です。

### 単位 6：Kotlin の既存の指摘を解消する

対象は「はじめに」で挙げた 3 つのディレクトリで、テストも含みます。ビルドと振る舞いが保たれることは、JVM のユニットテストと Android のビルドで確かめます。

### 単位 7：Kotlin のゲートと CI

`make lint-android` が `ktlint` と `detekt` を実行します。2 つは Android SDK なしで、Java Virtual Machine（JVM）だけで動きます。そのため `make check` と [`ci.yml`](../../.github/workflows/ci.yml) の Linux ジョブに含められ、Swift より強い強制になります。Java がないホストではスキップし、CI で強制します。Android Lint は SDK と Gradle のビルドが必要なので、Android のワークフローで実行します。ライブラリのうち 2 つは独自の Gradle ビルドを持たず、showcase のビルド経由でビルドします。Android Lint もその経路で実行します。

## 検討した代替案

- **既存の指摘をベースラインに記録する。** 最初の変更は小さくなる。しかし古いコードは検査されないまま残り、`swift-format` にはベースラインの仕組みもない。
- **デフォルトのルールセットのまま使う。** 書き換えの量は減る。しかし危うい構文を見つけるルールの多くが外れ、この項目の目的を果たせない。
- **Kotlin の formatter に `ktfmt` を使う。** `ktfmt` は専用の formatter で、役割は `swift-format` に近い。しかし `ktlint` と並ぶ 2 つ目のツールになり、`ktlint` のスタイルのルールを合わせる作業が必要になる。
- **Swift のツールを Linux で動かす。** ジョブは安くなり、必須のゲートにも含められる。しかし Linux と、コードをビルドする Xcode とで、結果の食い違う可能性がある。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 単位 1：Swift の設定
- [x] 単位 2：Swift の既存の指摘の解消
- [x] 単位 3：Swift のゲートと CI
- [x] 単位 4：SwiftLint の analyzer ルール
- [x] 単位 5：Kotlin の設定
- [x] 単位 6：Kotlin の既存の指摘の解消
- [x] 単位 7：Kotlin のゲートと CI

ログ：2026-12-14 に提案を作成し、単位 1 から 4 を実装しました。

ログ：2026-12-22 に [#3286](https://github.com/bajutsu-e2e/bajutsu/pull/3286) で単位 5 から 7 を実装しました。`detekt` の `ReturnCount` はガード節を数えない設定にし、
Android Lint では新しいリリースの存在だけを報告するチェックを無効にしています。

## 参考

- [SwiftLint のルール一覧](https://realm.github.io/SwiftLint/rule-directory.html)
- [`swift-format`](https://github.com/swiftlang/swift-format)
- [`ktlint`](https://pinterest.github.io/ktlint/)
- [`detekt`](https://detekt.dev/)
- [Android Lint](https://developer.android.com/studio/write/lint)
