[English](BE-0546-hook-annotations-in-report.md) · **日本語**

# BE-0546 — 指定したフックのログとファイルを、合否に影響しない注釈として report にまとめる

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0546](BE-0546-hook-annotations-in-report-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0546") |
| 実装 PR | [#2692](https://github.com/bajutsu-e2e/bajutsu/pull/2692) |
| トピック | Verification & coverage |
| 関連 | [BE-0040](../BE-0040-ai-assertions/BE-0040-ai-assertions-ja.md), [BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary-ja.md), [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md), [BE-0501](../BE-0501-scenario-command-hooks/BE-0501-scenario-command-hooks-ja.md) |
<!-- /BE-METADATA -->

## はじめに

フックは、シナリオや run の前後に、config が指定した外部コマンドを実行する仕組みです（[BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md)）。本項目では、`afterScenario` と `afterRun` のフックのエントリに、`annotate` というキーで注釈の項目名を付けられるようにします。あわせて `files` というキーで、注釈に添えるファイルを指定できるようにします。

`report.html` は、項目名を付けたエントリを「注釈（合否には影響しません）」という欄にまとめます。欄に並ぶのは、項目名、コマンドの終了の状況、そのエントリのログファイルと指定したファイルへのリンクです。

Bajutsu はログやファイルの中身を解析せず、注釈を記録するためのスキーマも定義しません。注釈のエントリが非 0 で終了しても、時間切れになっても、run の合否は変わりません。

## 動機

run の合否は、決定的な assertion だけで決まります。一方で、チームは合否の外でもレビューします。アクセシビリティの検査ツール、スクリーンショットの知覚的な比較、レイアウトの崩れを判断する生成 AI などです。

こうしたツールは、いまでも `afterScenario` のフックから実行できます。フックの標準出力と標準エラー出力は run のディレクトリに保存され、report の `hook commands` 欄からリンクされます。しかし、不便な点が2つあります。

1つ目は、欄が run 全体で1つしかないことです。レビューの所見は、サーバーの停止やデータの削除といった後片付けのログに混ざります。読み手は、どのシナリオの所見かを探さなければなりません。

2つ目は、終了コードの扱いです。レビューのツールが所見を見つけて非 0 で終了すると、フックの失敗としてシナリオが失敗します。避けるには、終了コードを握りつぶすスクリプトが必要です。

所見を、Bajutsu が定義するスキーマで受け取る方法は採りません。外部ツールの出力形式はそれぞれ異なります。スキーマに合わせるには、ツールの修正か変換のスクリプトが必要になり、ツールが増えるほど運用が続かなくなるからです。

**出荷後に確かめられること。** `afterScenario` のエントリに `annotate` を付け、非 0 で終了するツールを指定します。すると、report のそのシナリオの節に、項目名、終了コード、ログへのリンクが並びます。`files` で指定した、ツールが書き出したファイルへのリンクも並びます。ツールには手を加えません。run の合否は、このエントリがない run と同じままです。

## 詳細設計

設計は5つの単位から成ります。

### 1. config のキー

フックのエントリに、省略可能な文字列のキー `annotate` を追加します。値は report に表示する項目名です。

```yaml
targets:
  web:
    hooks:
      afterScenario:
        - cmd: "sh -c 'a11y-check --out /tmp/a11y-$BAJUTSU_WORKER.html'"
          annotate: アクセシビリティ
          files: ["/tmp/a11y-$BAJUTSU_WORKER.html"]
```

| 規則 | 内容 |
|---|---|
| 指定できる場所 | `afterScenario` と `afterRun` のエントリ。`on` と同じく、`before` の側に書くと読み込みに失敗します。 |
| 値 | 空でない文字列。同じ項目名を複数のエントリに付けられます。 |
| 併用 | `use`、`on`、`when`、`timeout`、`mask` などの既存のキーは、意味を変えずに併用できます。 |
| 宣言の場所 | target の config に加え、シナリオ自身の `hooks`（[BE-0501](../BE-0501-scenario-command-hooks/BE-0501-scenario-command-hooks-ja.md)）と、`hooks` の部品でも使えます。 |

外部ツールには何も要求しません。標準出力と標準エラー出力が、そのまま注釈のログになります。ツールがファイルを書き出すときは、そのパスを `files` に書きます。

**シナリオのフック。** シナリオの YAML に書く `hooks` の `afterScenario` でも、同じキーを使えます。そのシナリオにだけ必要なレビューは、config を変えずに宣言できます。

```yaml
- name: checkout with an expired card
  hooks:
    afterScenario:
      - cmd: "./scripts/review-layout.sh"
        annotate: レイアウト
        files: ["out/layout.html"]
  steps:
    - tap: { id: checkout.pay }
```

注釈は、そのシナリオの節に表示します。target のフックと同じシナリオに両方があるときは、両方を実行順に並べます。

### 2. 添えるファイル

`files` は、ファイルのパスを並べる省略可能なキーです。`annotate` のないエントリに書くと、読み込みに失敗します。Bajutsu はエントリの終了後に、終了の状況にかかわらず各ファイルを run のディレクトリの `annotations/` へコピーします。保存先は、エントリごとに分けます。

| 観点 | 規則 |
|---|---|
| パス | 任意の場所のファイル。相対パスはエントリの `cwd` が基点。`cwd` の基点は、target のエントリでは config のディレクトリ、シナリオのエントリではシナリオファイルのディレクトリ。`use` では config のディレクトリ |
| 変数 | パス中の `$BAJUTSU_*` は展開。並列の worker が同じパスに書く衝突の回避に使用 |
| 対象 | 通常ファイルのみ。シンボリックリンクとディレクトリは拒否。glob は不使用 |
| 見つからないファイル | 注釈の欄に理由を表示。合否への影響はなし |
| 古いファイル | パスにあるものをそのままコピー。前回の出力の削除はコマンド側の責任 |
| マスク | Unicode Transformation Format (UTF) の UTF-8 テキストは秘密値をマスク。画像などのバイナリはそのまま保存し、未検査として記録 |

コピーはホスト上の処理なので、config がパスを自由に指定できると、worker のファイルを持ち出せてしまいます。そのため Bajutsu は、worker の方針がそのエントリの出どころのコマンド行をホストで実行させる場合に限って、`files` を集めます。出どころは、コマンドの実行を判断するときと同じです。シナリオのエントリではシナリオの出どころを使います。たとえば config と別にアップロードしたシナリオは `uploaded` として扱います。`sandbox` や拒否の方針のもとでは、`use` のエントリであってもコピーせず、理由を欄に表示します。

保存したファイルには、任意の HTML や Scalable Vector Graphics (SVG) が含まれえます。`serve` などの配信では、`annotations/` の下のファイルのスクリプトが `serve` の権限で動かないようにします。具体的には `Content-Security-Policy: sandbox` ヘッダーを付けます。ヘッダーを付けられない配信経路では、ダウンロードとして返します。

### 3. 終了の扱い

`annotate` を付けたエントリは、コマンドを実行した結果でシナリオや run を失敗させません。

| エントリで起きたこと | 合否への影響 | 注釈の欄の表示 |
|---|---|---|
| 0 で終了 | なし | 終了コード 0 |
| 非 0 で終了 | なし | 終了コード |
| `timeout` の超過 | なし | 時間切れ |
| コマンドを起動する前の失敗（worker の方針による拒否、未知の `use` など） | [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md) のとおり失敗 | 失敗の理由 |
| `$BAJUTSU_OUTPUT` の書式の誤り | [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md) のとおり失敗 | 失敗の理由 |

下の2行を失敗のままにするのは、config や worker の設定の誤りであり、レビューの所見ではないからです。`annotate` のないエントリの扱いは変わりません。

この扱いでは、レビューのツールが壊れていても run は成功のままです。読み手は、欄の終了コードとログから気付きます。ツールの実行そのものを必須にしたいチームは、`annotate` を付けない別のエントリで確認します。

### 4. 記録

run の `manifest.json` は、フックのエントリの記録をすでに持っています。`annotate` を付けたエントリの記録には、項目名と終了の状況（終了コードまたは時間切れ）を足します。添えたファイルは、保存先か集めなかった理由を記録します。

ログの取得は [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md) の仕組みをそのまま使います。ログは `hooks/` の下に保存され、書き込みの際に秘密値がマスクされます（[BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary-ja.md)）。新しく増えるのは、添えたファイルを置く `annotations/` だけです。環境変数やファイル形式は追加しません。

オフラインの `bajutsu report <run>` は manifest だけから、同じ欄を描き直せます。

### 5. 表示

`report.html` に「注釈（合否には影響しません）」という欄を設けます。

| 観点 | 内容 |
|---|---|
| 置き場所 | `afterScenario` のエントリはそのシナリオの節、`afterRun` のエントリは run 単位の欄 |
| 1件の表示 | 項目名、エントリの名前、終了の状況、ログと添えたファイルへのリンク |
| 配色と集計 | 中立の配色。合否の緑や赤は不使用。合格と不合格の集計の対象外 |
| エスケープ | config から来る項目名とファイル名は、ほかのラベルと同じくエスケープ |
| 省いたエントリ | `on` や `when` で省いた分は注釈の欄の対象外。省いた事実は既存の `hook commands` 欄に記録 |

`hook commands` 欄は、注釈のエントリも引き続き一覧します。JUnit と Common Test Report Format (CTRF) の出力には、注釈を含めません。

合否への影響がないことは、テストで固定します。同じシナリオを、注釈のエントリなし、終了コード 0、終了コード 1、時間切れの4通りで実行します。4回の manifest の `ok`、各シナリオの status、run の終了コードが同じであることを検証します。

### 対象外

**ログやファイルの中身の解釈。** 状態、重要度、指摘の件数などは読み取りません。

**ディレクトリや glob の指定。** `files` に書くのはファイルのパスだけです。

**`sandbox` の下でのファイル収集。** コンテナ内のパスを扱う仕組みが別に必要なためです。

**レビューのツールへの入力の拡充。** シナリオの証跡ディレクトリを渡す環境変数や、`sandbox` のコンテナから run のディレクトリを読む仕組みは追加しません。`sandbox` の下のフックは、引き続き証跡を読めません。

**注釈を関門として使うこと。** 所見でマージを止めたいチームは、決定的な assertion を書くか、`annotate` のないエントリを使います。

## 検討した代替案

| 案 | 採らない理由 |
|---|---|
| 注釈のスキーマを定義し、フックが JSON を書き出す | 外部ツールの修正か変換のスクリプトが必要になります。スキーマの版の管理、検証、上限の維持も増えます。 |
| 専用のディレクトリに置かれたファイルをすべてリンクする | 出力先を変えられないツールでは、コピーするスクリプトが必要になります。 |
| ファイルをコピーせず、元の場所へリンクする | zip や `serve`、別の machine で開く report からは読めなくなります。 |
| `annotate` なしで、既存の `hook commands` 欄のまま使う | 後片付けのログと混ざり、非 0 の終了でシナリオが失敗します。 |
| 非 0 の終了を、通常のフックと同じく失敗にする | 所見を非 0 で知らせるツールが多く、終了コードを握りつぶすスクリプトが必要になります。 |
| AI assertion（[BE-0040](../BE-0040-ai-assertions/BE-0040-ai-assertions-ja.md)） | モデルが合否を決めることになり、prime directive 1（AI は判定しない）に反します。 |

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] config の `annotate` キーと、読み込み時の検査。
- [x] `files` の収集、マスク、配信時の保護と、そのテスト。
- [x] 注釈のエントリの終了を合否から外す扱いと、そのテスト。
- [x] manifest の記録への項目名と終了の状況の追加。
- [x] report の注釈の欄と、ドキュメント（`docs/` と `docs/ja/`）。

- [#2692](https://github.com/bajutsu-e2e/bajutsu/pull/2692)（2026-12-01）：5 つの単位をすべて実装しました。`annotate` と `files` を追加し、注釈エントリの終了を判定から外しました。ファイルは `annotations/` に収集して安全に配信し、レポートに注釈の欄を追加しました。

## 参考

- [DESIGN §2 / §3.1](../../docs/concepts.md)
- [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md)：フックのフェーズ、終了の扱い、本項目が再利用するログの取得。
- [BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary-ja.md)：ログをマスクする artifact の書き込み口。
