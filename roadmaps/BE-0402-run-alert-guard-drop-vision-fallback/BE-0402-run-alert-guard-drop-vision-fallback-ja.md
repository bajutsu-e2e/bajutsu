[English](BE-0402-run-alert-guard-drop-vision-fallback.md) · **日本語**

# BE-0402 — run のリアクティブなシステムアラートガードから AI vision フォールバックを廃止する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0402](BE-0402-run-alert-guard-drop-vision-fallback-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0402") |
| 実装 PR | [#1843](https://github.com/bajutsu-e2e/bajutsu/pull/1843) |
| トピック | AI プロバイダ設定 |
| 関連 | [BE-0177](../BE-0177-run-behavior-target-config/BE-0177-run-behavior-target-config-ja.md), [BE-0269](../BE-0269-ios-alert-guard-early-wait-intervention/BE-0269-ios-alert-guard-early-wait-intervention-ja.md), [BE-0315](../BE-0315-ios-native-system-alert-handling/BE-0315-ios-native-system-alert-handling-ja.md), [BE-0316](../BE-0316-ios-permission-alert-step/BE-0316-ios-permission-alert-step-ja.md), [BE-0382](../BE-0382-system-alert-per-prompt-rules/BE-0382-system-alert-per-prompt-rules-ja.md), [BE-0394](../BE-0394-ai-provider-none-kill-switch/BE-0394-ai-provider-none-kill-switch-ja.md) |
<!-- /BE-METADATA -->


## はじめに

本提案は、`run` のリアクティブなシステムアラートガード（`systemAlertHandling`）から、vision フォールバックを完全に取り除きます。ネイティブ経路が動けない場合、ガードはもう何もしません。ブロックされたステップや `wait` は、ガードが設定されていない場合とまったく同じように、自身のタイムアウトへ向かって進みます。最終的なタイムアウトのメッセージは、ガードが見たアラートがあればそれを名指しします。原因不明の要素未検出として読めてしまう、今のメッセージとは違う形です。

このガードは、アプリ自身のアクセシビリティツリーからは見えない OS のプロンプトを閉じます。通知許可の要求、App Tracking Transparency（ATT）、クロスプロセスのペースト同意などです。

[BE-0315](../BE-0315-ios-native-system-alert-handling/BE-0315-ios-native-system-alert-handling-ja.md)
以降、このガードは iOS の XCUITest バックエンドで、決定論的なネイティブ経路を優先します。SpringBoard にアラートのボタンを問い合わせ、方針で名指しされたボタンをモデル呼び出しなしで押します。

ネイティブ経路が動けない場合、現状は `bajutsu/agents/alerts.py` の `ClaudeAlertLocator` にフォールバックします。動けない場合とは、非対応のバックエンド、問い合わせが列挙できない画面、方針がどのボタンも名指しできない場合です。フォールバックはスクリーンショットを Claude vision に送り、モデルが返した座標をガードが押します。

ガードの決定論的な半分は、そのまま残します。ネイティブな SpringBoard 照会、`rules` と `instruction` によるラベル方針、ツリー内での dismiss 経路です。画面をスクリーンショットでモデルに読ませて答えを得る半分だけを、`run` の経路から削除します。

`record` と `crawl` は、この変更の対象外です。どちらもすでに Tier 1 の AI 主導な執筆経路であり、prime directive 1 が定める決定論的なゲートの関心事の外にあります。人間またはエージェントがシナリオを組み立てているあいだ、予期しないプロンプトを同じ vision ロケータで閉じる動作は残ります。

## 動機

`run` は Bajutsu の決定論的なゲートです。prime directive 2 は決定性を最優先に置き、prime directive 1 は大規模言語モデル（LLM）を合否判定の経路から完全に締め出します。

vision フォールバックは合否を決めません。`bajutsu/orchestrator/waits.py` の `AlertGuardConfig.__call__` と `_AlertGuardGate` は、フォールバックを wait 自身の条件判定とは別の、回復を早める補助としてのみ扱います。それでも、実行中の端末には実際に作用します。スクリーンショットを撮り、ホスト型のモデルへ送り、モデルの答えが指す座標を押すからです。

そのため、同じビルドに対する同じシナリオの 2 回の実行でも、名前のないプロンプトから画面がいつ、あるいはそもそも回復するかが揺れ得ます。モデルはどの 1 回の実行の結果も判定しませんが、揺れは起きます。

`run --system-alert-handling` は現状、決定論的なゲートの内側で唯一 LLM に届く経路でもあります。`bajutsu/capabilities.py` はすでに `--system-alert-handling` を、`run` を Claude フリーの分類（[BE-0101](../BE-0101-ai-free-zero-config/BE-0101-ai-free-zero-config-ja.md)）から外すフラグとして記録しています。`bajutsu/ai/__init__.py` のモジュール docstring も、このガードを `run` の内側から広く到達可能な AI 経路の唯一の入り口として名指ししています。フォールバックを取り除けば、この最後の経路がふさがります。「`run` は構造上 Claude フリーである」という主張は、フラグ依存の例外なしに成り立ちます。

[BE-0394](../BE-0394-ai-provider-none-kill-switch/BE-0394-ai-provider-none-kill-switch-ja.md) はすでに、`ai: { provider: none }` によってこのフォールバックを無効化する選択肢をプロジェクトに与えています。その提案自身の「動機」の節は、フォールバックを消す必要が生じ得る理由として、次の 3 つを挙げています。

- マスクされないスクリーンショットが端末の外へ出ること。
- ネイティブ照会なら名前付きのボタンに解決できるはずのタップが、座標頼みになること。
- モデルへの往復が実行のクリティカルパスに乗ること。

あの提案の貢献は、認証情報を設定しないという環境上の欠落を、プロジェクトが自ら選び取る、レビュー可能な明示の設定へと変えることでした。ただし、コード自体はそのまま残り、デフォルトで有効なままです。そのため、`ai.provider` を一度も設定しないプロジェクトは、ネイティブ経路が名指しできないケースについて、アラートの回復を AI vision の呼び出しに委ねたシナリオ一式を、今も出荷し続けます。

本提案は、その裏返しに当たります。フォールバックを無効化するもう 1 つの手段を足すのではなく、`run` からフォールバックそのものを取り除きます。決定論的な挙動を得るのに設定は要らず、どんな設定でもモデル呼び出しを呼び戻せなくなります。

フォールバックが実際にカバーする範囲は、書かれた当時から狭まってもいます。今それを無効化にとどめず削除する判断が正しい理由です。ネイティブの `HANDLE_SYSTEM_ALERT` capability を一度も広告したことのない 2 つのバックエンドは、そもそもよくあるプロンプトの処理を vision に頼っていません。

- Web（Playwright）バックエンドは、ガードが動く前に、固定された非破壊的な方針で JavaScript（JS）ダイアログを自動的に閉じます（`bajutsu/drivers/playwright.py:381`）。
- Android（adb）バックエンドは、システムの権限ダイアログを、通常の `tap` がすでに届く同じウィンドウダンプの内側に表示します（`bajutsu/drivers/adb.py:1589`）。

iOS の XCUITest バックエンドでは、[BE-0382](../BE-0382-system-alert-per-prompt-rules/BE-0382-system-alert-per-prompt-rules-ja.md) が、シナリオが対象のプロンプトごとに自分の rule を名指しできるようにしました。そのため、`bajutsu/scenario/system_alerts.py` が今日カバーする 3 つのプロンプトは、ボタンのラベルを共有していてもネイティブに解決できます。

フォールバックに残された答えるべき相手は、rule、ラベル、ツリー内 dismiss のいずれも名指しできない、正真正銘予期しないプロンプトだけです。赤くなった実行を調べる人間は、この場面でこそ、最善を尽くした当て推量ではなく読める失敗メッセージを必要とします。

自由テキスト形式の `instruction` は、フォールバックが消えると同時に効かなくなる、今の設定面のなかで唯一のものです。黙って無視するより、はっきりエラーとして拒否するほうが、著者にとって親切です。

`bajutsu/scenario/models/scenario.py:81` の `SystemAlertHandling.instruction` は、すでに 2 つの形式を文書化しています。1 つは、ネイティブ経路が決定論的に解決する候補ラベルのリスト形式です。もう 1 つは、vision ロケータだけが解釈してきた「自由テキストの文字列…レガシー形式」です。同じ docstring によれば、ネイティブ経路は「その文字列を無視し、デフォルトの dismissive なラベルを代わりに押す」とされています。

したがって、シナリオ、ターゲット設定、`--alert-instruction` フラグのいずれかに自由テキスト形式で書いた instruction は、対応済みの iOS バックエンドでは今すでに何の効果も持ちません。ネイティブ capability を持たないバックエンドでは、この変更が入る前の時点で、自由テキスト形式がフォールバックを動かす唯一の手段になっています。

フォールバックを取り除けば、この形式は iOS だけでなくあらゆるバックエンドで無反応になります。[BE-0382](../BE-0382-system-alert-per-prompt-rules/BE-0382-system-alert-per-prompt-rules-ja.md) 自身の「動機」の節は、同じ `rules` というフィールドについて、この種の黙った誤答という結果を排除することに長さを割きました。

自由テキストの `instruction` を、どのシナリオの端末作業にも入る前、`run` の実行開始時点で拒否します。そうすれば、拒否の理由は読める形のまま残り、著者を今も効くリスト形式や `rules` 形式へ案内できます。

## 詳細設計

作業は、次の 4 つに分かれます。

- ガード自身の 2 つの呼び出し箇所。
- ガードを組み立てるコマンドラインインタフェース（CLI）の配線。
- 自由テキストの検証。
- `run` が Claude へ届かなくなることに追随する、分類とドキュメント。

以下の各ユニットは `run` に限った変更です。`bajutsu/agents/alerts.py`（`ClaudeAlertLocator`、`SystemAlertGuard`）とそのテスト一式は変更しません。`record` と `crawl` が引き続きそれらを組み立てて使うためです。

### 1. `AlertGuardConfig` から `vision` フィールドを外す

`AlertGuardConfig`（`bajutsu/orchestrator/types.py:315`）は `BlockedHandler` です。呼び出すと、ブロッキング状態のアラートを閉じるか `None` を返します。必須の `vision: BlockedHandler` フィールドと、ネイティブ方針（`labels`、`rules`、`poll_interval`）から組み立てられています。

`__call__` はまず `self.probe_native` を呼びます。結果が `"dismissed"` 以外なら、`self.vision(driver)` へフォールスルーします。

本ユニットは `vision` フィールドを完全に取り除きます。`__call__` は `probe_native` 自身の結果をそのまま返す形になります。`"dismissed"` なら `AlertEvent` を、`"incapable"`、`"absent"`、`"unhandled"` なら `None` を返し、2 回目の呼び出しはありません。

`NativeAlertState` の 4 つの値、`pick_alert_label`、`match_alert_rule` は変更しません。呼び出し元がモデル呼び出しに交換できなくなる状態が変わるだけです。

本ユニットは同時に、`probe_native` がすでに読んだボタンを呼び出し元まで届けるため、その戻り値を広げます。現在の戻り値は `tuple[NativeAlertState, AlertEvent | None]` で、イベントを埋めるのは `"dismissed"` のときだけです。`"unhandled"` では `("unhandled", None)` を返します。このとき、`driver.system_alert_labels()` から読んだばかりの `buttons` を捨てています（`bajutsu/orchestrator/types.py:348`）。

ユニット 2 とユニット 3 は、アラートを名指しするのにまさにそのリストを必要とします。そこで、観測したラベルを運ぶ 3 つ目の要素を戻り値へ足します。`tuple[NativeAlertState, AlertEvent | None, list[str]]` とし、照会が実際にアラートを見たとき以外は空にします。

`"unhandled"` の時点で `system_alert_labels()` を引き直す案よりも、既存の戻り値を広げる案を採ります。2 度目のプロセス間照会は、runner の単一メインスレッドにもう 1 往復を課します。さらに、`probe_native` 自身の dismiss レース分岐が閉じている time-of-check/time-of-use の窓を開け直します。

### 2. `_AlertGuardGate` は vision を呼ぶ代わりに未処理のアラートを記録する

`_AlertGuardGate`（`bajutsu/orchestrator/waits.py:189`）は、[BE-0269](../BE-0269-ios-alert-guard-early-wait-intervention/BE-0269-ios-alert-guard-early-wait-intervention-ja.md) が追加した wait 途中のトリガーです。各ポーリングのツリーを `observe` 経由で受け取ります。ネイティブ対応のバックエンドではネイティブ照会（`_observe_native`）を優先し、それ以外では画面がブロックされているように見えるかどうかを、崩壊ツリーのプロキシ（`_observe_vision`、`shows_app_ui`）で見張ります。

どちらの経路も現状は `_fire_vision_bounded` にたどり着きます。この関数は、cooldown と wait ごとの試行上限のもとでモデル呼び出しを費やしたのち、諦めて警告を記録します。

本ユニットは、このモデル呼び出しと、それを制限していた仕組み（`_fire_vision_bounded`、cooldown、試行上限）を取り除きます。代わりに、ゲートは作用せず、メモを記録するだけにします。

- ネイティブ対応のバックエンドでは、`probe_native` が `"unhandled"` 状態を返すことがあります。アラートは出ているが、どの rule と候補ラベルもそのボタンを名指しできない状態です。このとき、その照会が返すようになったボタンラベル（ユニット 1）を記録します。
- ボタンを名指しできないのは 2 つの場合です。ネイティブ capability を持たないバックエンドと、ネイティブ対応バックエンドの `"absent"` ポーリングで、アクションシートや WKWebView のダイアログのように問い合わせが列挙できない非 SpringBoard の画面です。どちらでも、vision を起動していた debounce 済みの崩壊ツリー信号を使い、代わりに「画面はブロックされているように見えるが、名指しできるボタンラベルはない」ことを記録します。

ゲートはこのメモを、wait のループがタイムアウトを報告しようとする瞬間にだけ参照するメソッド越しに公開します。そのため、一時的な、あるいは自然に解消したブロックが、タイムアウトのメッセージに紛れ込むことはありません。

既存の debounce（`_GUARD_DEBOUNCE_POLLS`）が、すでに一時的な崩壊フレームを取り除いています。メモはゲートの直近の観測を反映するものであり、wait の早い段階から残った固定フラグではありません。

### 3. ガードの 2 つの呼び出し箇所がどちらも未処理のアラートを失敗理由に名指しする

ガードには呼び出し箇所が 2 つあります。「はじめに」は、ブロックされたステップ**または** wait が、何に阻まれたかを述べると約束しました。この約束は、両方の箇所がメモを持って初めて成り立ちます。

1 つ目は **wait 途中のゲート**です。`_wait` の `for` 分岐と `screenChanged` 分岐（`bajutsu/orchestrator/waits.py:608` と `:663`）が、タイムアウトを報告し得るガード対象の 2 分岐です。`gone` と `request` はガード対象外であり、`settled` は失敗しません。

ガード対象の 2 分岐は、すでに `f"wait timeout: for {target} ({timeout}s)"` のような単純な文字列を組み立てています。本ユニットは、タイムアウトの瞬間にゲートのメモ（ユニット 2）があれば、それをこの文字列へ追記します。

認識できないシステムプロンプトの裏で失敗する実行は、たとえば次のように読めるようになります。`wait timeout: for #submit (10.0s) — an unhandled system alert is blocking the screen (buttons: Allow, Don't Allow)`。今のメッセージは、ついに現れなかった要素だけを名指しします。ネイティブ非対応の場合は、ラベルなしの控えめな言い回しでカバーします。`… the screen appears blocked, possibly by a system alert or another overlay outside the app's view` です。

2 つ目は**ステップ末尾と `expect` の再試行**で、ゲートを介さず `AlertGuardConfig` を直接呼びます。呼び出しは、`expect` が失敗したあとの `alert_guard(driver)`（`bajutsu/orchestrator/loop.py:700`）と、ステップ再試行の `self.cfg.alert_guard(active_driver)`（`:1442`）です。

ユニット 1 のあと、この呼び出しは `"incapable"`、`"absent"`、`"unhandled"` のいずれでも `None` を返し、ステップは自分の `reason` をそのまま保ちます。つまり、wait の外で予期しないアラートに阻まれた `tap` は、素の `element not found` として失敗したままになります。本提案が取り除こうとしている、まさにその読み方です。

ステップ末尾の再試行は `_AlertGuardGate` を持たないため、ゲートのメモはここでは使えません。使えるのは、ユニット 1 で広げた `probe_native` の戻り値です。`AlertGuardConfig` が直近の照会で得たラベルを保持し、2 つの呼び出し箇所はどちらもそこからメモを読みます。こうすれば「見えたアラート」の概念が 2 つに分かれず、1 つの供給元を共有できます。

この状態を設定オブジェクトに持たせて安全なのは、`_guard_for` がシナリオごとに `AlertGuardConfig` を 1 つ組み立て、1 つのシナリオのステップは順番に実行されるからです。メモがシナリオやワーカーの境界を越えることはありません。ステップの失敗理由には、wait と同じ接尾辞が付きます。

### 4. `run` の CLI 配線が vision ロケータを組み立てなくなる

`_alert_guard_factory` と `_vision_instruction`（`bajutsu/cli/commands/run.py:420`–`525`）は、共有の `ClaudeAlertLocator` を組み立て、`SystemAlertGuard` に束ねます。そのうえで、各シナリオの `AlertGuardConfig` が持つ `vision` コールバックとして包みます。

本ユニットは、`_vision_instruction`、ロケータと guard の組み立て、シナリオごとの `vision` クロージャを削除します。`_alert_guard_factory` は、`labels`、`rules`、`poll_interval` だけから各シナリオの `AlertGuardConfig` を組み立てるようになります。それらへ渡していたフィールド自体を、ユニット 1 ですでに外しているためです。

`_build_alert_locator` と `_build_alert_guard`（`bajutsu/cli/_shared.py:460`–`519`）は変更しません。`record` と `crawl` は、引き続きこれらを直接呼び出します。

本ユニットは同時に `run --alert-instruction`（`bajutsu/cli/commands/run.py:999`）を廃止します。このオプションは素の文字列を取るため、利用者が渡せる値はすべて自由テキスト形式です。空でない値はユニット 5 が `run` 実行時のエラーに変え、空の値はすでに `None` へ正規化されます（`run.py:454`）。

つまり、残る結果は「何も起きない」か「実行を止める」の 2 つだけです。`run --help` には、正当な値を持たない罠だけが残ります。このフラグは、置き換え先のリスト形式がシナリオ単位（`instruction: [...]`）である以上、それを表現することもできません。そのため、解釈を変えるのではなく削除します。

`record` と `crawl` は、自前の `--alert-instruction`（`crawl.py:470`、`record.py:145`）を残します。このフラグは、2 つのコマンドが保持する vision guard を、引き続き制御します。

### 5. 自由テキストの `instruction` は `run` 実行時の検証エラーになる

`SystemAlertHandling.instruction`（`bajutsu/scenario/models/scenario.py:125`）は `str | list[str] | None` フィールドのままです。型自体は変わりません。`record` と `crawl` は、変更しない自分たちの vision guard のために、引き続き自由テキスト形式を受け付けるからです。変わるのは、`run` による解決のしかたです。

この設定を運ぶ入口は 3 か所あります。

- シナリオ自身の `instruction`。
- ターゲット設定の `run_defaults.system_alert_handling.instruction`。
- CLI の `--alert-instruction`。

フラグ（`bajutsu/cli/commands/run.py:999`）は常に素の文字列です。空でない値はすべて自由テキスト形式に当たります。

**`_alert_guard_factory` の本体で `scenarios` を先に一巡する検証**が、3 か所すべてを調べます。この一巡は、シナリオごとのクロージャを返すよりも前に走ります。解決された値が `list[str]` ではなく、かつ空でもない `str` である場合、`run` の実行全体を止めます。メッセージは、該当するシナリオまたはフラグを名指しし、リスト形式（`instruction: [...]`）または `rules` 形式へ誘導します。

先に一巡することは実装上の細部ではなく、本ユニットの中身そのものです。`_alert_guard_factory` が返すのは遅延評価の `AlertGuardFor`（`bajutsu/runner/types.py:25`）です。パイプラインはこれを、シナリオごとに、実行ループの内側のワーカーで、実行が始まったあとに呼び出します（`bajutsu/runner/pipeline.py:358`）。

したがって、`_guard_for` の内側に置いた検証は、シナリオ 1 から N-1 がすでに実行を終えた状態で、シナリオ N について発火します。まさに実行の途中です。すべてのシナリオを事前に一巡することで、シナリオ一式を全体として受理するか拒否するかが決まります。

これは `SystemAlertHandling.resolved_locale` の形とは意図的に異なります。ロケールの検証は `_guard_for` の内側から送出され、runner はそれを 1 つのシナリオの失敗として捕捉します（`run.py:496-500`）。そのため、未対応のロケールを 1 つ含むシナリオ一式でも、残りのシナリオは実行されます。

使えない `instruction` は、実行時の条件ではなくファイル上の記述ミスであり、端末なしで検出できます。だからこそ、どのシナリオが始まるよりも前に捕まえる価値があります。

混在したシナリオ一式では、両者の挙動の違いが実際に効いてきます。実装者が近いほうの前例に手を伸ばさないよう、本ユニットで違いを明示します。

### 6. Claude 境界の分類とドキュメントの追随

- `bajutsu/capabilities.py` の `Capability("run", uses_claude=False, claude_flag="--system-alert-handling")` から `claude_flag` を外します。`run` はどのフラグを立てても Claude に届かなくなります。エントリは `Capability("run", uses_claude=False)` になり、分類を変えるフラグを持たない他の Claude フリーなコマンドと同じ形に揃います。
- `bajutsu/ai/__init__.py` のモジュール docstring は、`run --system-alert-handling` のアラートガードを、`run` の内側から広く到達可能な AI seam の唯一の入り口として名指ししています。vision ロケータを組み立てるかどうかを決める `credential_gap` の参照です。この一文と、docstring の Tier 1 経路一覧にある `--system-alert-handling` の記載を、対応するコード経路とあわせて削除します。
- `docs/architecture.md` の「DSL（ドメイン固有言語）system-alert and tip handling」節と、その `docs/ja/architecture.md` の対訳は、`systemAlertHandling` の dismiss を「ネイティブ経路が名指しできない相手に対しては AI vision guard が fallback へ降格する」と説明しています。この一節を、新しい挙動の説明へ書き換えます。未処理のアラートは wait 自身のタイムアウトメッセージに現れ、自由テキストの `instruction` は `run` の実行時に拒否されます。
- `CLAUDE.md`、`CONTRIBUTING.md` / `CONTRIBUTING.ja.md`、`SECURITY.md` / `SECURITY.ja.md` は、いずれも `ANTHROPIC_API_KEY` を必要とする経路を「`record`、`run --system-alert-handling`」（またはその日本語訳）として列挙しています。本変更が入れば、`run` はどのフラグでも AI の認証情報を必要としなくなります。5 ファイルすべてで、この一覧から `run --system-alert-handling` を外します。

### 対象外

- **`record` と `crawl` は vision guard を残します。** どちらもすでに Tier 1 の AI 主導な執筆経路です。`record` は執筆ループ全体で Claude と対話し、`crawl` はサイト探索のために対話します。予期しないプロンプトを同じ手段で閉じても、prime directive 1 への負担はなく、実在する執筆上の利便性を保てます。
- **Web や Android 向けの新しいネイティブなアラート処理 capability は追加しません。** どちらのバックエンドも今日 `HANDLE_SYSTEM_ALERT` を広告しておらず、本提案もそれを追加しません。上の「動機」で示したとおり、どちらもすでに vision なしでよくあるプロンプトを処理できています。どちらかのバックエンドで予期しないプロンプトに出会った場合は、iOS で列挙できない画面と同じように、ユニット 3 の控えめでラベルなしのタイムアウトのメモとして現れます。
- **vision に代わる新しいヒューリスティックは追加しません。** 固定座標や、アラートらしき最前面の要素を推測する類いです。[BE-0315](../BE-0315-ios-native-system-alert-handling/BE-0315-ios-native-system-alert-handling-ja.md) 自身の「検討した代替案」節が、固定オフセットのタップをすでに同じ理由で退けています。当て推量の答えは、prime directive 2 が曖昧なセレクタについて別の場所で退けているのと同じ種類の非決定性です。1 段下で再導入してよい性質ではありません。
- **`iosTipKitHandling`（[BE-0389](../BE-0389-ios-native-tipkit-guard/BE-0389-ios-native-tipkit-guard-ja.md)）には触れません。** アラートガードと同じステップ末尾の再試行の形を共有していますが、そもそもモデルを呼んでいないため、本提案の関心の外にあります。

## 検討した代替案

| 案 | 概要 | 採らなかった理由 |
|---|---|---|
| 現状維持。`ai: { provider: none }`（[BE-0394](../BE-0394-ai-provider-none-kill-switch/BE-0394-ai-provider-none-kill-switch-ja.md)）だけを無効化の手段とする | フォールバックはそのままデフォルトで有効にしておき、プロジェクトごとに無効化できるようにします | `ai.provider` を一度も設定しないプロジェクトは、ネイティブ経路が名指しできないケースについて、アラートの回復を AI vision の呼び出しに委ねたシナリオ一式を今も出荷し続けます。取り除く理由（決定論的なゲートの内側にモデル呼び出しがあること自体）は、個々のプロジェクトの設定に依存しません |
| 未解決のケースに向けて、モデルを使わないヒューリスティックな代替（固定オフセット、アラートらしき最前面の要素）を足す | どの rule もラベルも名指しできないプロンプトに対しても、何らかの自動回復を残します | [BE-0315](../BE-0315-ios-native-system-alert-handling/BE-0315-ios-native-system-alert-handling-ja.md) が固定オフセットのタップを退けたのと同じ理由で採りません。当て推量の答えは、prime directive 2 が曖昧なセレクタについて別の場所で退けているのと同じ非決定性です |
| `record` と `crawl` も含め、vision guard をあらゆる場所から取り除く | モジュール（`agents/alerts.py`）を丸ごと削除でき、考えるべき挙動の種類が 1 つ減ります | 本提案の壁打ちのなかで退けました。`record` と `crawl` はすでに Tier 1 の AI 主導な経路であり、prime directive 1 が定める決定論的なゲートの関心事の外にあります。両者の guard を取り除いても決定性は上がらず、実在する執筆上の利便性だけが後退します |
| `run` 上の自由テキストの `instruction` を黙って無視する（デフォルトの dismissive な方針として扱う） | 後方互換になります。レガシー形式で書かれた既存のシナリオは、名指ししていた答えを失うだけで動き続けます | 採りません。`instruction: "tap Allow"` と書いて権限を許可するつもりのシナリオが、代わりに黙って拒否するようになってしまいます。[BE-0382](../BE-0382-system-alert-per-prompt-rules/BE-0382-system-alert-per-prompt-rules-ja.md) 自身の「動機」の節が同じフィールドについて挙げた、黙った誤答という結果そのものです |

## 進捗

- [x] ユニット 1 — `AlertGuardConfig` から `vision` フィールドを削除し、`probe_native` が読み取った
      ボタン群を返すようにしました。
- [x] ユニット 2 — `_AlertGuardGate` は vision を呼ぶ代わりに、画面を塞いでいるものを記録します。
      モデル呼び出しを制限していたクールダウンと wait ごとの試行上限も一緒に削除しました。
- [x] ユニット 3 — ガードの 2 つの呼び出し箇所が、対処できなかったアラートを失敗理由に書き出します。
      `gone` 分岐にも同じ注記を付けました。この提案を書いたあとにガード対象へ加わったためです。
- [x] ユニット 4 — `run` の CLI 配線が vision ロケータを構築しなくなり、`--alert-vision-instruction`
      を廃止しました（`serve` の CLI ミラーも追随します）。ガードのトークンを帰属させるためだけに
      導入していた AI 使用量台帳も、消費しうるものが無くなったため `run` から取り除きました。
- [x] ユニット 5 — シナリオまたはターゲット config の `visionInstruction` は、どのシナリオのデバイス
      操作が始まるよりも前に `run` 全体を停止させます。この提案と実装のあいだに [BE-0401](../BE-0401-system-alert-handling-dsl-consolidation/BE-0401-system-alert-handling-dsl-consolidation-ja.md) が入り、
      自由記述の `instruction` を `labels`（ネイティブ）と `visionInstruction`（vision 専用）に分割した
      ため、検査対象は文字列形式ではなく後者になりました。`serve` の HTTP ボディも同じ理由で
      `alertVisionInstruction` を 400 で拒否します。呼び出し側の意図を黙って反転させる入口を
      1 つも残さないためです。
- [x] ユニット 6 — Claude 境界の分類とドキュメントを両言語で追随させました。

## 参考

- [`bajutsu/agents/alerts.py`](../../bajutsu/common/agents/alerts)：vision ロケータ。本提案では変更しません。
- [`bajutsu/orchestrator/types.py`](../../bajutsu/common/orchestrator/types)：`AlertGuardConfig`、
  `NativeAlertState`、`pick_alert_label`、`match_alert_rule`。
- [`bajutsu/orchestrator/waits.py`](../../bajutsu/common/orchestrator/waits)：`_AlertGuardGate`、
  `_wait`。
- `bajutsu/cli/commands/run.py`：`_alert_guard_factory`、
  `_vision_instruction`。
- [`bajutsu/cli/_shared.py`](../../bajutsu/cli/_shared.py)：`_build_alert_locator`、
  `_build_alert_guard`（変更しません。`record` / `crawl` が引き続き使います）。
- [`bajutsu/scenario/models/scenario.py`](../../bajutsu/common/scenario/models/scenario)：
  `SystemAlertHandling`。
- `bajutsu/capabilities.py`：Claude 境界の分類。
