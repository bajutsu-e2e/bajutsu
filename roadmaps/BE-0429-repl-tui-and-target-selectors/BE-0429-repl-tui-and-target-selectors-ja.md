[English](BE-0429-repl-tui-and-target-selectors.md) · **日本語**

# BE-0429 — `repl`のncurses風画面と、`tap`/`type`の`label`・`index`・座標ターゲット

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0429](BE-0429-repl-tui-and-target-selectors-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0429") |
| 実装 PR | [#2026](https://github.com/bajutsu-e2e/bajutsu/pull/2026) |
| トピック | オーサリング体験 |
| 関連 | [BE-0423](../BE-0423-cli-repl-inspect-actuate/BE-0423-cli-repl-inspect-actuate-ja.md) |
<!-- /BE-METADATA -->

## はじめに

[BE-0423](../BE-0423-cli-repl-inspect-actuate/BE-0423-cli-repl-inspect-actuate-ja.md)は、`bajutsu
repl`をプレーンな1行ずつの`bajutsu>`プロンプトとして実装しました。このプロンプトの`tap`/`type`は、`id`だけで要素を指定します。これは意図的なv1の範囲縮小です。[BE-0423](../BE-0423-cli-repl-inspect-actuate/BE-0423-cli-repl-inspect-actuate-ja.md)自身の「詳細設計」と「検討した代替案」は、シェル本体が着地したあとの自然な続きとして、この縮小を明記していました。本項目はその続きを、次の3つの方向で実現します。

- **より豊かなターゲット指定**：`tap`/`type`が、シェルが内部ですでに解決している`Selector`の語彙に届くようになります。短いショートカット文法が`label`と`index`をカバーします。`--sel <yaml>`という逃げ道は、ショートカットでは届かないフィールド(`idMatches`・`labelMatches`・`traits`・`value`・`within`)のために、シナリオの`Selector`モデルをそのまま再利用します。
- **座標の直接指定**：座標タップは、セレクタの解決を一切経由しません。
- **画面**：標準入力と標準出力の両方が対応する端末では、シェル自体がncurses風の画面として描画されます。コマンド行は画面の一番上に固定されます。各コマンドへの応答は、その下のスクロール可能で検索可能な領域に積み重なります。

## 動機

v1のシェルを実際に使うなかで、2つの隙間が見えてきました。

`id`を持たず`label`だけを持つ要素は、`tree`が`label`をそのまま表示しているにもかかわらず、`repl`から届きませんでした。操作者は行を読めても、その要素を操作するコマンドを持ちませんでした。同じ`id`や`label`を共有する2つの要素(重複した行、繰り返しのリスト項目)も、同様に届きませんでした。`tap`は`AmbiguousSelector`を報告して止まり、どちらを指すかを伝える方法がありませんでした。

`label`と`index`は、どちらも`Selector`(`bajutsu/common/drivers/base/selector.py`)に端から端まで存在します。`resolve_unique`(`bajutsu/common/drivers/base/_functions.py`)も、すでにこれらを尊重しています。欠けていたのは、ターゲットを指定するREPL自身のコマンドライン文法だけでした。

座標タップは、3つ目の、より狭い隙間を埋めます。覆っている要素の端が正確にどこにあるかを確かめたり、ツリーが誤って報告するコントロールに届いたりする作業を、シナリオのステップを書かずに済ませられます。`Driver.tap_point`はどのbackendにもすでに存在しますが、`repl`にはそれを呼び出すコマンドがありませんでした。

`id`・`label`・`index`をカバーするショートカット文法だけでは、本当の隙間が残ります。`idMatches`・`labelMatches`・`traits`・`value`・`within`には、ショートカットの綴りが一つもありません。それぞれにglobフラグ、正規表現フラグ、trait一覧、入れ子セレクタ構文といった綴りを発明すると、コマンドライン文法はショートカットが持つべき範囲をはるかに超えて膨らみます。

シナリオの著者は、まさにこのための語彙をすでに持っています。ステップが使う`Selector`のYAMLです。これをREPLの逃げ道として再利用すれば、新しい語彙を設計したり覚えたりせずに、この隙間を埋められます。

もう一つ、プレーンなプロンプトループでは、長い`tree`を読み返したり、以前の`tap`の結果を探したりするために、端末自体の履歴をスクロールする必要がありました。シェル自身は表示した内容を覚えておらず、検索する方法もありません。不安定なセレクタを調査する操作者は、まさにそれを求めます。いくつかコマンドを打ってから、画面を巻き戻し、何が変わったかを説明する1行を出力全体から検索する、という使い方です。

古典的なncurses風の分割は、この要求によく知られた答えを与えます。入力を画面の一番上に固定し、出力をその下でスクロール可能にし、1つのキーで両者を行き来します。Pythonの標準ライブラリはすでに`curses`を同梱しているため、この分割は新しい依存を増やしません。[BE-0423](../BE-0423-cli-repl-inspect-actuate/BE-0423-cli-repl-inspect-actuate-ja.md)の対象はmacOSとLinuxに限られ、このプロジェクトが元々持つSimulator専用の対応範囲と一致します。

## 詳細設計

### `tap`/`type`のターゲット構文

`bajutsu/repl/session.py`に`_parse_target(token) -> Selector | Point | None`を追加します。既存の`Selector`のフィールドと`Driver.tap_point`を再利用し、新しい解決の意味付けは発明しません。新しいのはトークンの文法だけです。

| 形式 | 解決する先 |
|---|---|
| `<id>` | `{"id": token}`。既定の挙動は変わりません。`tap`ではこれまでどおり残り全体をそのままidとして扱い、空白を含んでいてもかまいません |
| `<id>#<index>` | `{"id": id, "index": index}`。`index`は0始まりで、負の値は末尾から数える`resolve_unique`の既存の意味付けそのままです |
| `label:<text>` | `{"label": text}`。`label`だけを持つ要素に届く唯一の方法です。`matches()`のどこにもidからlabelへのフォールバックが存在しないことを確認済みです |
| `label:<text>#<index>` | `{"label": text, "index": index}` |
| `@<x>,<y>` | 生の`Point`。`tap`専用で、`resolve_unique`を一切経由せず`driver.tap_point((x, y))`を直接呼び出します |

末尾の`#<index>`は、`label:`の接頭辞を調べる前に切り離します。そのため、どちらの形式とも組み合わせられます。

idやlabel自体が`#<digits>`で終わる場合や、`@`や`label:`で始まる場合は、この方法では届きません。この制約は狭く、`help`にも書かれています。シェルが黙って誤読することはありません。実際の値は`tree`/`find`で確かめられます。

`_tap(rest)`は、`rest`全体を1つのターゲットとして解析します。枠組みは変わりません。`tap`は引数を1つだけ取り、その後には何も続かないので、空白を含むlabelにも引用符は要りません。

`_type(rest)`は、ターゲットと、それに続くテキストを分ける必要があります。そのため、引用符を認識する小さな分割処理を加えました。`shlex`は使いません。自由に打つテキストが引用符を要求されたり、たまたま含む引用符でエラーになったりしてはならないからです。規則は次の2つです。

- 行が`"`で始まっていれば、対応する`"`までをターゲットとして読みます。`type "label:Sign in" hello`のように、空白を含むlabelを指定できます。
- それ以外では、最初の空白区切りトークンがターゲットになります。これは今までどおりの挙動です。

`type`は、`@<x>,<y>`ターゲットをそのまま拒否します。「その座標にタップする」という概念はありますが、「その座標にタイプする」という概念は存在しないためです。

### 完全なセレクタへの逃げ道(`--sel`)

`tap --sel <yaml>`と`type --sel <yaml> <text>`は、flowスタイルの`{...}`という1つのYAMLマッピングだけを受け付けます。blockスタイルは改行を必要とし、1行で打つ入力にはその形を取れません。そのため、flowスタイルがこの入力にとりうる唯一の形です。閉じる`}`は、`type`のターゲットとテキストの境界も示します。これは`"<空白を含むターゲット>"`における引用符と同じ役割です。

このマッピングは`yaml.safe_load`で解析します。そのあと、シナリオのステップが使うのと**同じ**`bajutsu.common.scenario.Selector` pydanticモデルで検証します(`Selector.model_validate(data).as_selector()`)。独自に組んだスキーマではありません。そのため、シナリオが使えるすべてのフィールドがここでも使えます。`id`・`idMatches`・`label`・`labelMatches`・`traits`・`value`・`within`・`index`で、snake_caseのフィールド名もcamelCaseの別名も使えます。2つの入口は語彙のずれを持ちません。ショートカットの綴りでは表せない`within`の入れ子セレクタの形も含まれます。

YAMLの構文エラーやSelectorの検証失敗は、根本の例外をそのままコマンドの応答として表示します。検証失敗の例は、未知のフィールド、空のセレクタ、不正な`id`のOR候補リストです。例外は`yaml.YAMLError`または`pydantic.ValidationError`です。汎用的な使い方の案内の代わりに表示するのは、これらのメッセージがすでに具体的で、そのまま手がかりになるからです。

上のショートカット形式は、`--sel`に置き換えられることなく既定のまま残ります。よくある単一idの場合には、`tap <id>`のほうが`--sel {id: ...}`より短く打てるためです(「検討した代替案」を参照)。

### ncurses風の画面

新しい`bajutsu/repl/tui.py`を、既存のプレーンなループ(`loop.py`)を置き換えずに並べて追加します。`bajutsu/repl/cli.py`は、`sys.stdin.isatty() and sys.stdout.isatty()`でどちらを使うかを選びます。この選択には2つの効果があります。

- パイプされた`repl`(スクリプトやテストハーネス)は、ほとんどの端末ツールと同じように、プレーンな1行ずつのシェルのままです。
- `CliRunner`経由で`repl`を駆動する既存のCLI配線テストは、実際の端末を持ちません。変更なしに、プレーンなループを検証し続けます。

`tui.py`は、`loop.py`がテスト容易性のために使っている依存注入の形を踏襲します。`loop.py`は`read_line`と`say`を注入します。`tui.py`は、`getmaxyx`・`get_wch`・`erase`・`addnstr`・`move`・`refresh`を持つ小さな`Screen` Protocolを注入します。これらは、実際の`curses.wrapper`が渡す`stdscr`がすでに実装しているメソッドの部分集合です。本番でアダプタクラスは要りません。

振る舞いのすべては、2つの純粋な部品が持ちます。

- `TuiState`データクラスは、モード、入力バッファとカーソル、履歴、出力の全文、スクロール位置、フィルタ文字列を保持します。
- `handle_key(state, key, pane_height)`関数は、1つのキーをその状態に適用します。

`run_tui`は、描画し、1つキーを読み、送信された行を`repl_loop`とまったく同じやり方で`session.dispatch`に通します。`COMMAND_ERRORS`/`FATAL_ERRORS`/`ReplExit`の扱いも同じです。テストは`handle_key`を直接駆動します。`run_tui`は、`get_wch()`の呼び出し列を台本どおりに返して描画を記録する`FakeScreen`という代役に対して駆動します。実際の端末は要りません。`test_repl.py`がプレーンなループをテストするのと同じ形です。

キー割り当ては、今回求められていた「何らかのショートカットキー」1つでモードを切り替える設計になっています。

- **`"input"`モード**(起動時の既定)：
  - 表示可能な文字は、カーソル位置に挿入されます。`get_wch`は1回の呼び出しで1文字分のUnicodeをまるごと解決するため、日本語の`type`/`tap label:`引数も正しく往復します。生の`getch`ではUTF-8の1バイトずつしか返りません。
  - Backspace・Left・Right・Home・Endは行を編集し、Enterは送信します。
  - 上下キーは、シェルの慣習どおりに履歴を呼び出します。
  - **Tab**は`"scroll"`へ切り替えます。
- **`"scroll"`モード**：
  - 上下キーは出力を1行ずつ、PageUp/PageDownは1画面分ずつスクロールします。動く範囲は、いまの(フィルタがかかっていればその)内容に制限されます。
  - 下端に固定されている(`scroll_offset == 0`)あいだに新しい出力が届いても、下端に固定され続けます。上にスクロールしている最中に届いた場合は、読んでいる最中に下まで引き戻されることなく、いま見えている内容がそのまま保たれます。
  - `/`はフィルタの入力欄を開きます。行編集の仕組みはそのまま使います。
  - **Tab**は`"input"`に戻ります。
- **`"filter"`モード**(`/`で入る)：
  - Enterで確定すると、大文字小文字を区別しない部分一致のフィルタが出力全体にかかります。空のパターンで確定すると解除されます。
  - Escは、そのときアクティブだったフィルタを変えずに、編集だけを取り消します。

Ctrl-Cは、打ちかけの行(またはフィルタの入力)を捨てます。プレーンなループと同じ意図です。`input()`と違い、cursesはcbreakモードでCtrl-D/EOFの合図を返しません。そのため、`exit`/`quit`を打って送信することが、このTUIからシェルを抜ける唯一の方法です。これが、プレーンなフォールバックとの唯一の挙動差で、文書化しています。

### カバレッジ

`bajutsu/repl/session.py`と`bajutsu/repl/tui.py`は、どちらも本項目自身のPRの時点で、ファイルごとのカバレッジ下限(`coverage-floors.json`)を満たしています。[BE-0423](../BE-0423-cli-repl-inspect-actuate/BE-0423-cli-repl-inspect-actuate-ja.md)がこのパッケージ全体について定めた基準と同じです。

## 検討した代替案

- **サードパーティのTUIライブラリ**(`prompt_toolkit`、`textual`)。却下しました。`curses`は、このプロジェクトが対象とするすべてのプラットフォーム(macOSとLinux。Windows向けCIはありません)で、すでに標準ライブラリに含まれています。新しい依存は増えません。本項目が必要とするのは、固定された入力行、スクロール可能な領域、いくつかのキー割り当てだけです。フレームワークのウィジェット機構までは必要ありません。
- **プレーンなループへのフォールバックを持たず、つねにTUIを描画する。** 却下しました。パイプされた`repl`(スクリプトやテストハーネス)には、cursesが描画できる実際の端末がありません。`repl_loop`を非ttyのフォールバックとして残すことに、追加のコストはありません。すでに存在していたものだからです。しかも、`repl`を`CliRunner`経由で駆動する既存のCLI配線テストが、実際の端末を使わずに、curses用の代役なしで、変更されていないコードを検証し続けられます。
- **YAMLの`tapPoint`アクションに合わせて、`tap @<x>,<y>`を正規化(0から1)座標にする。** 却下しました。REPL自身の`tree`/`find`はすでにデバイスの生ポイントでframeを報告しているため、生ピクセルの`tap_point`呼び出しのほうがREPLの流儀に合っています。YAMLアクション側の正規化は、複数回の実行をまたいだ解像度の違いに対する移植性のためのものです。すでに起動済みの1台のデバイスに対する1回の対話セッションには、当てはまりません。
- **`Esc`を、`Tab`と同じく`"scroll"`/`"input"`を切り替える2つ目のショートカットにする。** 今回は却下しました。単独で押された`Esc`を、エスケープシーケンス(矢印キーやファンクションキー)の先頭と確実に区別するには、curses内部の短いタイムアウトが必要です。このタイムアウトは、今回の要望が求めていた「何らかのショートカットキー1つ」に遅延を持ち込みます。`Tab`がすでに、その1つのキーです。`Esc`は代わりに、進行中のフィルタ編集を取り消す用途に限って使っています。小さな遅延が気にならない場面だからです。
- **`--sel`を並べて足すのではなく、ショートカットのターゲット文法を丸ごとYAMLに置き換える。** 却下しました。素朴な`tap <id>`は圧倒的によくある使い方です。`tap {id: stable.save}`は、それに対して打つ量が増えるだけで、得るものがありません。ショートカットが存在する理由は、操作者がまず手を伸ばす操作に対して、完全なセレクタ構文より速いことにあります。先頭の`{`を検知する方式ではなく、明示的な`--sel`フラグにすると、パーサにとっても読み手にとっても2つの文法が曖昧になりません。このシェルがすでに持つフラグの流儀(`tree --json`)にも合います。

## 進捗

> 作業の進行に合わせてつねに最新の状態に保ってください。チェックリストは「詳細設計」のMECEな
> 作業分解に対応します(作業の単位ごとに1つのボックス)。ログには、何がいつ変わったかを、PRへの
> リンクとともに古い順に記録します。

- [x] `bajutsu/repl/session.py`の`_parse_target`/`_split_target_and_text`。`tap`/`type`向けの
  `<id>`、`<id>#<index>`、`label:<text>[#<index>]`、`@<x>,<y>`(tap専用)の各ターゲット形式と、
  それを文書化した`_HELP`の更新。
- [x] `bajutsu/repl/session.py`の`--sel <yaml>`。`_strip_sel_flag`/`_split_yaml_selector`/
  `_parse_yaml_selector`が、`bajutsu.common.scenario.Selector`を通じて
  `id`・`idMatches`・`label`・`labelMatches`・`traits`・`value`・`within`・`index`の全語彙を検証します。
- [x] `bajutsu/repl/tui.py`。`Screen` Protocol、`TuiState`、`handle_key`、`run_tui`、そして実際
  のエントリポイントである`run`(`curses.wrapper` + `locale.setlocale`)。`bajutsu/repl/cli.py`
  は、標準入力と標準出力の両方が端末であるときはそちらへ、そうでなければ従来どおり
  `repl_loop`へ振り分けます。
- [x] 新しいターゲット形式(`--sel`を含む)に対する`FakeDriver`ベースのテスト(`tests/test_repl.py`)
  と、TUIのエンジンに対する`FakeScreen`ベースのテスト一式(`tests/test_repl_tui.py`)。どちらも
  カバレッジ100%です。
- [x] `docs/cli.md`と`docs/ja/cli.md`の`## repl`節を更新しました。新しいターゲット構文の表
  (`--sel`を含む)とTUIのキー割り当ての表を加え、閉じた「`id`だけで指定する」というv1の制約を
  置き換えました。

ログ:

- [#2026](https://github.com/bajutsu-e2e/bajutsu/pull/2026)：作業単位1〜5、本項目の全体。

## 参考

- [BE-0423 — 要素ツリーを閲覧し id で操作する対話シェル](../BE-0423-cli-repl-inspect-actuate/BE-0423-cli-repl-inspect-actuate-ja.md)：
  本項目が続きとなる元の項目です。id だけに限定した v1 の範囲縮小については、その「詳細設計」と
  「検討した代替案」を参照してください。
- [`Selector`](../../docs/reference/glossary.md)：`bajutsu/common/drivers/base/selector.py`、
  `bajutsu/common/drivers/base/_functions.py`(`resolve_unique`、`matches`)
- シナリオの`Selector` pydanticモデル：`bajutsu/common/scenario/models/selector.py`。`--sel <yaml>`
  がそのまま再利用するバリデータです
- `Driver.tap_point`：`bajutsu/common/drivers/base/driver.py`
- [BE-0332 — 読み取り遅延バリア](../BE-0332-read-lag-barrier/BE-0332-read-lag-barrier-ja.md)：
  本項目による影響は受けません。すべての`tree`読み取りに対して、[BE-0423](../BE-0423-cli-repl-inspect-actuate/BE-0423-cli-repl-inspect-actuate-ja.md)のときと同じように働き
  続けます。
