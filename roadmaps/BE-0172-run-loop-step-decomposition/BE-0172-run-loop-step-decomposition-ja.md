[English](BE-0172-run-loop-step-decomposition.md) · **日本語**

# BE-0172 — run 経路のステップループとシナリオ実行関数の分解

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0172](BE-0172-run-loop-step-decomposition-ja.md) |
| 提案者 | [@hirosassa](https://github.com/hirosassa) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0172") |
| 実装 PR | [#693](https://github.com/bajutsu-e2e/bajutsu/pull/693)、[#694](https://github.com/bajutsu-e2e/bajutsu/pull/694) |
| トピック | コードベース品質・技術的負債 |
| 関連 | [BE-0143](../BE-0143-run-command-decomposition/BE-0143-run-command-decomposition-ja.md)、[BE-0092](../BE-0092-crawl-coordinator-extraction/BE-0092-crawl-coordinator-extraction-ja.md) |
<!-- /BE-METADATA -->

## はじめに

決定的な `run` 経路のなかでもとりわけ実行頻度の高い2つの関数は、状態を可変リストや外側スコープの変数へのクロージャとして持っています。2つの関数とは、ステップループ（`bajutsu/orchestrator/loop.py:_run_steps`）と、シナリオ単位の実行関数（`bajutsu/runner/pipeline.py:run_one`）です。どちらも、その状態を明示的な引数としては受け取りません。

この項目は、挙動を保存したリファクタリングです。隠れた状態を、素直なデータを受け渡す名前付きヘルパへ引き上げます。すべてのステップの合否を決めるコードが最初から最後まで読み通せるようになり、シミュレータなしで単体テストできるようになります。

この項目は、[BE-0143](../BE-0143-run-command-decomposition/BE-0143-run-command-decomposition-ja.md) が `run` の CLI コマンドに対して行った分解の、run 経路における兄弟にあたります。[BE-0143](../BE-0143-run-command-decomposition/BE-0143-run-command-decomposition-ja.md) が触れなかった2つの関数を対象にします。

## 動機

次の2つの関数が run ループの制御フローを集約しており、どちらも読む、テストする、変更するのが難しくなっています。

- **`bajutsu/orchestrator/loop.py:_run_steps`（304〜454 行、150 行の関数）は、すべてのステップを駆動します。** この関数は、ステップごとの状態を、要素数1の可変リストで引き回しています。このリストは、入れ子の再帰クロージャが捕捉します。`step_counter = [0]` は共有のステップ番号で、`exec_steps` の内部でインクリメントされます。`_active_driver: list[base.Driver] = [driver]` は現在アクティブなドライバです。web ステップが2つ目のドライバへ制御を渡すときに入れ替えられ、あとで戻されます。再帰（`exec_steps` は `for_each` やネストしたステップ群のために自分自身を呼びます）は、入口で `_active_driver[0]` を読み、本体の途中で書き換えます。そのため、あるステップ群の挙動は、先行する反復が積み上げた状態に依存します。どれか1つの分岐を理解するにも、安全に手を入れるにも、クロージャ全体を頭に入れておく必要があります。`[0]` で箱に入れた変数は、Python のクロージャ規則を迂回して変更を持ち込むためだけに存在しています。この形は、正しさがもっとも問われる経路で、変更を危うくします。

- **`bajutsu/runner/pipeline.py:run_one`（およそ 140〜229 行）は、シナリオ単位の実行関数で、`run_all`（74〜229 行）に入れ子になっています。** この関数は、外側スコープの広い範囲を捕捉します。`eff`、`lease`、`mailbox`、`redactor`、`caps`、`run_dir`、`bindings`、`clock`、`progress`、`total`、baselines と schemas の各ディレクトリ、`golden_context`、アラートガードのハンドラなどです。`run_one` はクロージャなので、`run_all` のセットアップを丸ごと再構築しない限り、テストから実行できません。しかも `run_all` は、この関数を逐次と `ThreadPoolExecutor`（`pool.map(lambda pair: run_one(*pair), …)`）の2通りで実行します。暗黙に捕捉された状態は、ワーカースレッド間で共有されます。スレッド処理は現状で正しく動いていますが、クロージャは、各ワーカーがどの状態に触れるのかを見えにくくしています。

どちらの関数も、ここで挙動を変えるわけにはいきません。どちらも決定的な Tier-2 のゲート上にあるからです。得られる価値は構造上のもので、要となるコードを読めてテストできる状態にすることです。これは規模 M の作業ですが、継ぎ目はすでに存在します。

- `_run_steps` の web ステップのドライバ入れ替えとステップ番号の管理は、それぞれ自己完結しています。
- `run_one` の捕捉変数は、そのまま引数リストになります。

この手順は、2つの先例が示しています。CLI コマンドのカバレッジを整えた [BE-0142](../BE-0142-cli-command-coverage/BE-0142-cli-command-coverage-ja.md) と、クロールのコーディネータ抽出（[BE-0092](../BE-0092-crawl-coordinator-extraction/BE-0092-crawl-coordinator-extraction-ja.md)）です。どちらも、まず回帰テストの網を敷き、それから再設計せずに移動して名前を付けました。

## 詳細設計

このリファクタリングは**挙動を保存します**。ステップの意味、ドライバのライフサイクル、証跡の取得、判定、スレッド処理、その他あらゆる観測可能な出力を変えません。プライムディレクティブ 1 は守られます。決定的なコードの形を整えるだけなので、`run` や CI の経路に LLM を加えることはありません。回帰テストの網は、既存の `tests/` スイートと、先に埋める不足分（下記）です。作業は MECE で、互いに独立した次の4単位からなります。

- **回帰テストの網の確認（最初に行う）。** `_run_steps` と `run_one` が、高速でシミュレータ不要なテストによって分岐単位で覆われていることを確認します。対象は、ステップ番号の進行、`for_each` やネストした群、web ステップのドライバの入れ替えと復元、逐次実行と `ThreadPoolExecutor` 実行です。抽出に先立って不足する分岐テストを足し、緑の基準に対して移動を検証できるようにします。

- **`_run_steps` のステップ番号の状態を `[0]` の箱から引き上げる。** `step_counter = [0]` というクロージャへの持ち込みを、明示的なカウンタに置き換えます。カウンタは、引数と返り値で受け渡すか、小さくまとまったヘルパオブジェクトに持たせます。これで `exec_steps` は、箱入りのリストを読み書きしなくなります。挙動は同じで、番号がシグネチャ上に見えるようになります。

- **`_run_steps` から web ステップのドライバ入れ替えを抽出する。** `_active_driver` の入れ替えと復元を、名前付きヘルパに移します。この入れ替えでは、web ステップが `web_driver` に制御を渡し、あとで `prev_driver` に戻します。ヘルパは、小さなコンテキストマネージャでも、`_exec_web_step(step, driver, …) -> (driver, result)` のような関数でも構いません。`_active_driver[0]` を書き換える代わりに、アクティブなドライバを明示的に受け取り、返します。これで2つ目の箱入り変数がなくなり、ライフサイクルが単純でない唯一の分岐が切り離されます。

- **`run_one` を明示的なシグネチャのトップレベル関数に昇格する。** クロージャを、捕捉していた値を明示的な引数に取る独立した関数（あるいは `_ScenarioRunner` のような、小さな呼び出し可能な dataclass）に変えます。`run_all` の2つの呼び出し箇所、すなわち逐次の内包表記と `ThreadPoolExecutor.map` が、値を渡します。スレッドモデルは変わりません。共有状態が明示的な引数リストになり、`run_one` は単独で単体テストできるようになります。

各単位は、それぞれ独立して小さな PR で投入でき、いずれも単独でスイートを緑に保ちます。

## 検討した代替案

- **どちらの関数もそのままにして、コメントに頼る。** [BE-0143](../BE-0143-run-command-decomposition/BE-0143-run-command-decomposition-ja.md) が `run` について退けたのと同じ理由で退けます。これらの関数には、すでに工程ごとのコメントがあります。`[0]` の箱入りクロージャ状態と多数の自由変数の捕捉は、コメントでは安全に編集できるようにできません。リスクは説明文の不足ではなく、隠れた可変状態にあります。

- **[BE-0143](../BE-0143-run-command-decomposition/BE-0143-run-command-decomposition-ja.md) に取り込む。** 退けます。[BE-0143](../BE-0143-run-command-decomposition/BE-0143-run-command-decomposition-ja.md) は `cli/commands/run.py` の `run` 関数に限定され、すでに出荷済みです（[#624](https://github.com/bajutsu-e2e/bajutsu/pull/624)）。こちらの関数は別のファイルにあります。別項目として追跡するほうが、各 PR を小さく保ち、回帰テストの網の焦点も絞れます。

- **ステップループを再設計する（明示的な状態機械やイテレータプロトコルなど）。** スコープ外として退けます。そのような再設計は、決定的なゲート上の挙動に影響し、まさにこの項目が避けるものです。この項目は、現在の設計を読めるようにするだけにとどめます。再設計が必要になるなら、固有のリスクを負う別の提案にします。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 回帰テストの網の確認：`_run_steps` と `run_one` に対する高速でシミュレータ不要な分岐テストを先に投入する。
- [x] `_run_steps` のステップ番号の状態を `[0]` の箱から明示的なカウンタへ引き上げる。
- [x] web ステップのドライバ入れ替えを、ドライバを明示的に受け渡す名前付きヘルパへ抽出する。
- [x] `run_one` をクロージャから、捕捉していた値を明示的なフィールドに持つトップレベルの `_ScenarioRunner`（frozen dataclass、`run_one` はメソッド）へ昇格する。

## 参考

- [BE-0143 — run コマンドの巨大関数の分解](../BE-0143-run-command-decomposition/BE-0143-run-command-decomposition-ja.md)（`run` CLI コマンドに対する兄弟の分解）
- [BE-0092 — クロールコーディネータの抽出](../BE-0092-crawl-coordinator-extraction/BE-0092-crawl-coordinator-extraction-ja.md)（先例：run 経路のコーディネータを挙動保存で抽出）
- [BE-0142 — CLI コマンドのカバレッジ](../BE-0142-cli-command-coverage/BE-0142-cli-command-coverage-ja.md)（「まず回帰テストの網を敷く」先例）
- `bajutsu/orchestrator/loop.py:304`（`_run_steps`）、`bajutsu/runner/pipeline.py:140`（`run_one`）
