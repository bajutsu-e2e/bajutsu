[English](BE-0143-run-command-decomposition.md) · **日本語**

# BE-0143 — run コマンドの巨大関数を分解する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0143](BE-0143-run-command-decomposition-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0143") |
| 実装 PR | [#624](https://github.com/bajutsu-e2e/bajutsu/pull/624) |
| トピック | コードベース品質・技術的負債 |
<!-- /BE-METADATA -->

## はじめに

すべてのシナリオの合否を決める `run` コマンドは、418 行の 1 関数として実装されています。
本項目では、そのオプション宣言とオーケストレーションの各ステップを、同じ CLI 面の裏側で
まとまりのある補助関数へ切り出します。決定的コアの中で最も重みのあるこのコマンドが、挙動を
変えずに、読みやすく、独立してテストできる形になります。

## 動機

`bajutsu/cli/commands/run.py:186` から始まる `run` 関数は、`bajutsu/cli/commands/run.py:603`
まで続きます（`register` は 604 行目から始まります）。1 つの関数本体が 418 行あり、次の 2 つの
部分に分かれます。

- **約 118 行（186〜303 行目）** は、このコマンドの広大なフラグ面に対応する `typer.Option`
  宣言です。
- **残りの約 300 行（304〜601 行目）** は、オーケストレーションです。関数は次のステップを
  順に実行します。
  1. effective 設定を解決し、必要ならアプリをビルドします。
  2. `--headed`、`--browser`、`--browsers` を解決します。
  3. シナリオを読み込み、`--tag` と `--exclude` で絞り込みます。
  4. actuator を選択し、`--browsers` マトリクスがその actuator に合うかを検証します。
  5. デバイスレーンを解決します。
  6. alert-guard ファクトリを構築します。
  7. baseline、schema、golden の各ディレクトリを解決します。
  8. 開始 webhook を発火します。
  9. launch server を起動します。
  10. 単一エンジンの経路とクロスブラウザマトリクスの経路のどちらを取るかをディスパッチします。
  11. 判定結果、終了 webhook、任意の `--zip` アーティファクト、AI 使用量サマリを出力します。

この規模の関数には、3 つの問題があります。

- 最初から最後まで読み通すのが難しくなっています。
- 「コマンド全体を実行する」より細かい粒度ではテストできません。
- 変更のリスクが高くなっています。本体のどこか一箇所を編集するだけで、それまでの 300 行で積み上げてきた
  状態に触れてしまうからです。

規模は M です。各ステージの境界は、コード自身のコメントにすでに現れています。たとえば
「Validate the backend before touching the Simulator CLIs」や「Mocks ride the network channel」
です。そのため、切り出しは大部分が再設計ではなく、命名と移動の作業になります。

## 詳細設計

この作業は挙動を変えずに行います。`run` の CLI 面は変更しません。フラグ、デフォルト値、終了
コード、標準出力と標準エラー出力は、そのままです。cli-command-coverage 項目で追加するカバレッジ
を先に着地させ、この分解に検証用の安全網を持たせます。作業は独立した 2 つの軸に分解します。

- **オプション宣言のグルーピング。** 約 118 行の `typer.Option(...)` 宣言
  （`bajutsu/cli/commands/run.py:186`〜`303`）は、並び順にすでに現れているまとまりに分けられます。
  - target と scenario の選択
  - backend と device の選択
  - browser と engine の選択
  - baseline、schema、golden の各ディレクトリの上書き
  - レポートと出力のフラグ（`--progress`、`--zip`、`--runs-dir`）

  `typer.Option` の呼び出しはシグネチャの中に置く必要があるので、宣言を別関数にする必要は
  ありません。シグネチャ自体は、より明確なセクションコメントで整理できます。`run` が再展開する
  少数の `dataclass` ベースのオプションバンドルにまとめる方法もあります。どちらの方法でも、
  `typer` の introspection を壊さず、フラグ面を二重管理しないことが条件です。この二重管理は、
  兄弟項目の serve-cli-flag-mirror-drift が扱う裏返しの問題です。`serve` 側は現在、この同じ面を
  手作業で複製しています。
- **オーケストレーションステップの切り出し。** 約 300 行の本体を、このファイルに既存の
  `_resolve_*`、`_scenario_files`、`_expand_file` といった補助関数と並ぶ形で、補助関数へ
  分解します。各補助関数はプレーンなデータを受け取って返すので、Simulator なしでユニット
  テストできます。
  - 設定とビルドの解決（`_load_effective_with_source` の呼び出しから `build_if_missing` まで）
  - browser と engine の解決（`--headed`、`_resolve_browser`、`_parse_browsers`）。一部は
    すでに切り出し済みです。
  - シナリオの読み込みと `--tag` / `--exclude` による絞り込み（`--erase` の上書きを含む）
  - backend と actuator の選択、および web 以外での `--browsers` マトリクスの検証
  - デバイスレーンの解決と `--dismiss-alerts` の上書き
  - alert-guard ファクトリの構築（`_guard_for` クロージャとその credential-gap チェック）
  - baseline、schema、golden の各ディレクトリの解決（すでに切り出し済みです。新しいステップへ
    配線します）
  - 単一エンジンとクロスブラウザマトリクスのディスパッチ（`run_pass` / `device_pool` /
    `run_and_report` / `run_matrix_and_report` の分岐）
  - 実行後のレポーティング（判定結果の出力、終了 webhook、`--zip` パッケージング、AI 使用量
    サマリ）

  こうすると、`run` 自体はこれらの補助関数を順に呼び出す薄いシーケンスになります。それぞれの
  補助関数は、cli-command-coverage 項目が追加する高速テストで独立して検証できます。

## 検討した代替案

- **`run` を 1 関数のまま残し、コメントで各ステージを区切るにとどめる。** 却下します。
  この関数には、各ステージの境界に説明的なコメントがすでに付いています（前述のとおり）。
  このコメントは、境界が認識されていながら、コードとしては表現されていないことを示しています。
  コメントだけでは、ステージを独立してテストしたり、単独で安全に変更したりできるようには
  なりません。
- **オーケストレーションを共有状態上のメソッド群として持つ `Runner` クラスを導入する。** 今回の
  作業としては却下します。このクラスは、大きな面を残したまま、`self` を介した暗黙の共有状態を
  持つメソッド群に散らすだけです。本項目が志向するプレーンなデータを扱う補助関数のほうが、
  単体でのテストも理解も容易です。切り出した補助関数が、関数引数として渡すには収まりが悪い
  ほどの共有コンテキストを必要とすると判明した場合にのみ、改めて検討する価値があります。
- **切り出しとカバレッジ追加を 1 つの PR で行う。** 却下します。既存のテスト網がない状態で
  リファクタリングすると、切り出しが挙動を保ったかどうかを判別しづらくなります。
  cli-command-coverage 項目を先に進めることで、この作業を検証する安全網を確保します。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] `run` の約 118 行のオプション宣言を、フラグ面を変えずに明確なまとまり
      （またはオプションバンドル）にグルーピングする
- [x] 設定・ビルドの解決を補助関数として切り出す
- [x] browser/engine の解決（既存の `_resolve_browser` / `_parse_browsers` の上に構築）を
      補助関数として切り出す
- [x] シナリオの読み込み + `--tag` / `--exclude` の絞り込み + `--erase` の上書きを
      補助関数として切り出す
- [x] backend/actuator の選択 + `--browsers` マトリクス検証を補助関数として切り出す
- [x] デバイスレーンの解決 + `--dismiss-alerts` の上書きを補助関数として切り出す
- [x] alert-guard ファクトリの構築を補助関数として切り出す
- [x] 単一エンジンとクロスブラウザマトリクスのディスパッチを補助関数として切り出す
- [x] 実行後のレポーティング（判定結果、webhook、`--zip`、使用量サマリ）を
      補助関数として切り出す

- 2026-07-04: `run` を素データを受け渡す補助関数（`_resolve_config_and_engines`、
  `_resolve_secrets`、`_load_scenarios`、`_filter_scenarios`、`_select_actuator`、
  `_apply_dismiss_alerts`、`_alert_guard_factory`、`_apply_mocks`、`_resolve_evidence_dirs`）、
  イミュータブルな `_RunPlan` レコード、`_dispatch` / `_finish`（および `_write_zip` /
  `_upload_evidence`）へ分解しました。オプションのシグネチャはセクションコメントでまとめています。
  オプションバンドルは、serve が `run` の `typer` オプションメタデータをそのまま参照している
  （[BE-0134](../BE-0134-serve-cli-flag-mirror-drift/BE-0134-serve-cli-flag-mirror-drift-ja.md)）ため採用していません。挙動は保ちつつ、[BE-0142](../BE-0142-cli-command-coverage/BE-0142-cli-command-coverage-ja.md) のカバレッジに加えて新しい純粋な補助
  関数の単体テストを追加しました。

## 参考

- `bajutsu/cli/commands/run.py:186`〜`603`（`run` 関数。`register` は `:604` から）
- `bajutsu/cli/commands/run.py:49`、`:68`、`:87`、`:98`、`:108`、`:118`、`:148`
  （本項目が並行して補助関数を積み上げる、既存の切り出し済みヘルパー）
- この分解に安全網を持たせるため、先に着地させておくべき cli-command-coverage 項目より
  後の順序で進める
- 関連: [BE-0043](../BE-0043-conflict-resistant-file-flow/BE-0043-conflict-resistant-file-flow-ja.md)（コンフリクトに強いファイルフロー／自動レジストリ）
- この同じフラグ面を `serve` 側から見た裏返しの問題については、serve-cli-flag-mirror-drift
  項目も参照
- 2026-07-02 のコードベース分析レポート（技術的負債の棚卸し）に由来します。
