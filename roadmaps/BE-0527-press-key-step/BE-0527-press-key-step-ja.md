[English](BE-0527-press-key-step.md) · **日本語**

# BE-0527 — 決まった語彙のキーをフォーカス中の要素へ送る press ステップを追加する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0527](BE-0527-press-key-step-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0527") |
| 実装 PR | [#2679](https://github.com/bajutsu-e2e/bajutsu/pull/2679)（単位 1–6） |
| トピック | シナリオ記述機能 |
| 関連 | [BE-0464](../BE-0464-web-navigate-step/BE-0464-web-navigate-step-ja.md)、[BE-0265](../BE-0265-text-editing-steps/BE-0265-text-editing-steps-ja.md)、[BE-0489](../BE-0489-paste-step/BE-0489-paste-step-ja.md)、[BE-0128](../BE-0128-device-step-capability-preflight/BE-0128-device-step-capability-preflight-ja.md)、[BE-0212](../BE-0212-granular-device-control-capabilities/BE-0212-granular-device-control-capabilities-ja.md)、[BE-0062](../BE-0062-playwright-codegen/BE-0062-playwright-codegen-ja.md) |
<!-- /BE-METADATA -->

## はじめに

[シナリオ](../../docs/reference/glossary.md)は文字を入力できますが、キーを 1 つ押すことはできません。`type` ステップが取るのは `text`、`into`、`submit` です。[BE-0265](../BE-0265-text-editing-steps/BE-0265-text-editing-steps-ja.md) のステップは、選択、消去、削除、コピーを扱います。候補を確定する Enter を押すステップはありません。ダイアログを閉じる Escape、フォーカスを動かす Tab、一覧を移動する矢印キーを押すステップもありません。

この項目では `press` ステップを追加します。決まった語彙のキーを 1 つ、フォーカス中の要素へ送ります。回数を指定すると、同じキーを繰り返します。各バックエンドは、送れるキーを宣言します。バックエンドが持たないキーをシナリオが求めたときは、実行の前に preflight が止めます。

## 動機

キーボードで操作する UI は多く、いまのテストはそこへ届きません。オートコンプリートは、↓で候補を選び Enter で確定する作りが多くあります。候補をタップしても確定しない実装もあります。ダイアログは、Escape で閉じるのに閉じるボタンを持たないことがあります。日付入力には、Tab で離れたときに値を確定する部品があります。キーボードだけで流れを完了できることを、アクセシビリティの要件とする場合もあります。シナリオには、それを確かめる手段がありません。

代わりになりそうな方法は、それぞれ別の理由で使えません。`type` の文字列に制御文字を入れると、意図が読み取りにくくなります。制御文字の届き方もバックエンドごとに違います。同じ働きのボタンをタップする方法は、ボタンのない UI では使えません。どちらも、キーボードの経路そのものは確かめられません。

自由な文字列でキーを指定すれば、不足は埋まります。ただし決定性が弱まります。キーの名前と届け方は、バックエンドごとに違うからです。語彙を固定すれば、ステップは決定的なままです。同じキーと回数を指定すれば、同じバックエンドでは常に同じ入力になります。送れないキーは、実行の前に失敗します。

この項目が入ると、web のシナリオで `press: Escape` を実行し、ダイアログが消えたことを確かめられます。実行の actionLog は、ドライバーが実際に行った操作の記録です。そこに押したキーと回数が残ります。キーを持たないバックエンドでは、同じシナリオが preflight で失敗します。エラーにはキーとバックエンドの名前が出ます。

## 詳細設計

### ステップの形

```yaml
- tap: { id: city-search }
- type: { text: "Kyo" }
- press: ArrowDown                        # { key: ArrowDown } の省略形
- press: { key: Enter }
- press: { key: Tab, count: 2 }
- press: { key: Escape, into: { id: city-search } }
```

| フィールド | 意味 |
|---|---|
| `key` | 下の語彙にある名前を 1 つ指定します。必須です。 |
| `count` | キーを押す回数です。デフォルトは 1 で、固定の上限があります。 |
| `into` | フォーカスできる要素を指す、省略可能なセレクターです。`type` と同じく、先にタップしてフォーカスを移します。 |

フォーカスできない入れ物をタップしても、フォーカスは移らず、キーはそこへ届きません。preflight はそれを検出できません。作者は、入れ物ではなくフィールドを指定します。

`into` がないときは、その時点でフォーカスを持つ要素へキーが届きます。文字列だけを書くと、`{ key: <文字列> }` の省略形になります。

### 語彙

語彙は 14 個のキーです。

- `Enter`、`Escape`、`Tab`、`Space`
- `Backspace`、`Delete`
- `ArrowUp`、`ArrowDown`、`ArrowLeft`、`ArrowRight`
- `Home`、`End`、`PageUp`、`PageDown`

名前は Playwright のキー名に合わせます。シナリオモデルは、この名前を列挙型として検証します。語彙にない名前は、シナリオのロード時に失敗します。バックエンドを選ぶより前の段階です。

この項目は修飾キーを含めません。Cmd+A のような組み合わせは、macOS では Meta、ほかでは Control を指します。バックエンドごとに届け方も違います。よく使う組み合わせには、すでに `select`、`copy`、`paste` のステップがあります。失うものとして大きいのは、フォーカスを戻す Shift+Tab です。具体的な必要とバックエンドごとの対応が揃った時点で、後続の項目が `modifiers` フィールドを足せます。

### preflight と capability

各バックエンドは、送れるキーを capability のトークンで宣言します。トークンはキーごとに 1 つです。バックエンドは、対応づけを足す単位と同じ単位で、自分のトークンを宣言します。バックエンドがキーのトークンを宣言するのは、そのキーを送れるようになってからです。そうすれば、下の保証は、マージされたどの単位の後でも成り立ちます。最初の単位がトークンの名前を足した時点では、まだどのバックエンドも宣言しないので、preflight はすべての `press` を止めます。形式は
[BE-0212](../BE-0212-granular-device-control-capabilities/BE-0212-granular-device-control-capabilities-ja.md)
の操作ごとのトークンに合わせます。preflight は、すべての `press` ステップをキーのトークンへ対応づけます。
[BE-0128](../BE-0128-device-step-capability-preflight/BE-0128-device-step-capability-preflight-ja.md)
がデバイス制御ステップのために作った仕組みを、そのまま使います。

宣言のないキーを求めるシナリオは、実行の前に失敗します。エラーにはキーとバックエンドの名前が出ます。バックエンドは、宣言していないキーを送りません。ステップが実行の途中で、キーがないことを理由に失敗することはありません。

preflight は、デフォルトでは `web:` と `app:` のブロックの中のステップを検査しません。そのままでは、どちらのブロックの中の `press` も preflight を通り、実行の途中で失敗しえます。そこで preflight は、`navigate`（[BE-0464](../BE-0464-web-navigate-step/BE-0464-web-navigate-step-ja.md)）と同じく、`press` については両方のブロックの中まで検査します。

`web:` の中の `press` は、バックエンドが宣言するキーのトークンにかかわらず、その位置を理由に弾きます。web ビューのコンテキストドライバーは、キーを送らないからです。位置で弾く規則は新しく足すものです。`navigate` の検査はトークンだけで判定しますが、`web:` ブロックを動かすバックエンドはどれもキーのトークンを宣言します。トークンだけで判定すると、ステップが通ってしまいます。

`app:` ブロックの中のステップは、同じネイティブのドライバーで動きます。そのため `app:` 内の `press` はキーを送れます。preflight は、`app:` の中で見つけた `press` を、バックエンドのキーのトークンで判定します。位置の規則は使いません。

### バックエンドごとの操作

ドライバーには、`press_key(key, count)` というメソッドを 1 つ足します。各バックエンドは、語彙を自分の入力経路へ対応づけます。

| バックエンド | 対応 |
|---|---|
| web (Playwright) | キー名を渡した `page.keyboard.press` を、`count` 回繰り返します。 |
| Android (adb) | 対応するキーコードで `input keyevent` を実行します。 |
| iOS (XCUITest) | 対応する `XCUIKeyboardKey` を入力する、ランナーのエンドポイントです。 |

web では、Playwright が `Space` を名前で受け付けることを、実装時に確かめます。

Android では、キーは次のキーコードに対応します。

| キー | キーコード |
|---|---|
| Enter、Escape | `KEYCODE_ENTER`、`KEYCODE_ESCAPE` |
| Tab、Space | `KEYCODE_TAB`、`KEYCODE_SPACE` |
| Backspace、Delete | `KEYCODE_DEL`、`KEYCODE_FORWARD_DEL` |
| 4 つの矢印 | `KEYCODE_DPAD_UP`、`_DOWN`、`_LEFT`、`_RIGHT` |
| Home、End | `KEYCODE_MOVE_HOME`、`KEYCODE_MOVE_END` |
| PageUp、PageDown | `KEYCODE_PAGE_UP`、`KEYCODE_PAGE_DOWN` |

iOS のエンドポイントは、既存の `/deleteText` と同じ形にします。いくつかのキーは、定数の名前が語彙と合わないので、対応を明記します。`Enter` は、テンキーの Enter である `XCUIKeyboardKey.enter` ではなく、`XCUIKeyboardKey.return` に対応づけます。矢印キーは、`upArrow`、`downArrow`、`leftArrow`、`rightArrow` に対応づけます。

`XCUIKeyboardKey.delete` はバックスペースです。[BE-0265](../BE-0265-text-editing-steps/BE-0265-text-editing-steps-ja.md) の `delete` ステップも、この定数を続けて入力しています。そこで `Backspace` は `XCUIKeyboardKey.delete` に、`Delete` は `XCUIKeyboardKey.forwardDelete` に対応づけます。

iOS の対応は、実装時に測ります。[BE-0265](../BE-0265-text-editing-steps/BE-0265-text-editing-steps-ja.md) と [BE-0489](../BE-0489-paste-step/BE-0489-paste-step-ja.md) も、それぞれのメソッドで同じ測定をしました。キーイベントがアプリに届くかは、Simulator のハードウェアキーボードの設定によって変わる可能性があります。アプリが観測しないキーは、届いても何も起こらないことがあります。実装では、Simulator 上で動作を示せたキーを記録します。iOS バックエンドは、そのキーだけを宣言します。ほかのキーは宣言しないので、preflight がわかりやすいエラーで止めます。

実機のルート（`runsOn.ios.kind: device`）は、simctl に依存する機能と同じくキーのトークンを外します。実機で測るまでは宣言しません。live WebDriver のルートも宣言しません。

Bajutsu は、Simulator のハードウェアキーボードの設定を変えません。ハードウェアキーボードを接続すると、デバイス全体でソフトウェアキーボードが隠れます。その変更は、同じデバイスで動くほかのシナリオの `type` やスクリーンショットを変えてしまいます。測定はデフォルトの設定で行います。

この設定はホストの Simulator が持つものなので、実行ごとに違いえます。届くかどうかが設定に左右されると測定でわかった場合、静的な宣言では足りません。そのときは、iOS のルートが設定を読み、`capabilities_for_run` でキーのトークンを絞ります。この関数は、実機のルートでもすでに静的な集合を絞っています。設定が違うホストでは、何も起こさないキーを送る代わりに、preflight で失敗します。

iOS の範囲が狭すぎたときは、web と Android で先に出す案が代わりになります。capability の宣言があるので、対応するバックエンドを減らしても追加の作業は生じません。

web ビューのコンテキストドライバーは、テキスト編集ステップと同じく `UnsupportedAction` を送出します。

### 決定性と記録

キーを押す操作は固定の入力なので、ステップは決定性のモデルの内側に収まります。

ステップは `sleep` を足しません。自分の結果に対する再試行もしません。Large Language Model (LLM) も呼びません。

ステップは、キーの効果を待ちません。効果は、`tap` の後と同じく、後続のアサーションや条件待ちが観測します。

ステップ自身には、アサートすべき状態がありません。検証は、キーが変えたものに向けます。消えた要素、変わった `value`、移ったフォーカスなどです。

ドライバーは、`press` ステップごとに `pressKey` の actuation を 1 つ記録します。`into` があるときは、`type` と同じく、その前に `tap` の actuation も記録されます。`pressKey` の記録が持つのは、キー名と回数です。そのために `Actuation` へ `key` と `count` のフィールドを足します。`key` に入るのは語彙の名前で、作者が書いた文字列は入りません。`type` は、文字列が秘密になりうるので、記録から文字列を外しています。決まった語彙のキーに秘密はありません。記録しても失うものはなく、何が実行されたかを読み手が確かめられます。

### 既存のステップとの関係

`press: Backspace` は、生のキーを送ります。[BE-0265](../BE-0265-text-editing-steps/BE-0265-text-editing-steps-ja.md) の `delete` は、フォーカスしたフィールドから指定した文字数を消します。`press: { key: Backspace, count: N }` は、フィールドを意識せずに同じキーを送ります。フィールドの文字を編集するなら `delete` を、キーそのものを確かめるなら `press` を使います。`type` は `submit` フラグを宣言していますが、いまは、ハンドラーとドライバーのどちらも、このフラグに従って動きません。シナリオで Enter を押すには、`press: Enter` を使います。`back` は、システムの戻るステップのままです。

### コード生成

各エミッターは、ステップをネイティブの呼び出しへ対応づけます。`// TODO` のスタブではなく、実際のコードを出力します。Playwright は `keyboard.press`、UI Automator は `pressKeyCode`、XCUITest は型付きの `XCUIKeyboardKey` を使います。iOS バックエンドの静的な宣言に含まれないキーには、XCUITest のエミッターが `CodegenError`（[BE-0297](../BE-0297-codegen-xcuitest-dsl-coverage/BE-0297-codegen-xcuitest-dsl-coverage-ja.md)）を送出します。静的な宣言とは、ドライバーが公開する集合です。`capabilities_for_run` がホストごとに絞る集合ではありません。コード生成は Simulator につながらないので、後者を評価できないからです。エミッターは、iOS バックエンドが宣言しないキーの呼び出しを出力しません。ただし、キーボードの設定で実行時の集合が絞られるホストでは、出力した呼び出しが何も起こさないことがあります。実行時なら preflight がその呼び出しを止めます。

### 作業分解（MECE）

1. シナリオモデルとロード時の検証（語彙、省略形、`count`、`into`）、まだどのバックエンドも宣言しないキーのトークン、`web:` と `app:` の中までの検査、`web:` 内の位置の規則。
2. ドライバーのメソッド、web バックエンドとそのキーのトークン、`pressKey` の gesture と `key`、`count` のフィールド。
3. Android バックエンドの対応づけと、そのキーのトークン。
4. iOS のランナーエンドポイントとドライバーの対応づけ（そのキーのトークン、実装時のキーの測定）。
5. 3 つのエミッターのコード生成。
6. 日英のドキュメントと、Escape でダイアログを閉じるショーケースのシナリオ。

## 検討した代替案

**`type` の文字列に制御文字を入れる。** 採用しません。意図が読み取りにくく、制御文字の届き方もバックエンドごとに違います。

**同じ働きの画面上のボタンをタップする。** 代わりにはなりません。そのようなボタンのない UI があります。タップでは、キーボードの経路そのものも確かめられません。

**自由な文字列でキーを指定する。** 採用しません。キーの名前がバックエンドごとに違うので、書き間違いや未対応の名前が、遅れて、あるいは気付かれずに失敗します。列挙型なら、ロード時に失敗します。

**`enter` や `escape` のように、キーごとにステップを用意する。** 採用しません。ほぼ同じステップが 14 個になり、スキーマが膨らみます。列挙型の `key` を持つ 1 つのステップでも、同じ範囲に届きます。

**この項目で修飾キーの組み合わせまで扱う。** 見送ります。修飾キーは macOS とほかのシステムで違います。よく使う組み合わせには、すでにステップがあります。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] シナリオモデル、ロード時の検証、preflight の検査
- [x] ドライバーのメソッド、web バックエンドとキーのトークン、actuation のフィールド
- [x] Android バックエンドの対応づけとキーのトークン
- [x] iOS のランナーエンドポイント、ドライバーの対応づけ、キーのトークン
- [x] 3 つのエミッターのコード生成
- [x] 日英のドキュメントとショーケースのシナリオ

ログ：

- 提案
- [#2679](https://github.com/bajutsu-e2e/bajutsu/pull/2679)：単位 1 と 2
  - `press` ステップ：14 キーの語彙、上限 50 の `count`、省略できる `into`
  - preflight の判定：キーごとの `pressKey.<Key>` トークン。`app:` ブロックと割り込みの中まで対象
  - `web:` 内の `press`：位置で停止
  - ドライバー：すべてに `press_key` を追加。web バックエンドとフェイクドライバーは 14 トークンを宣言
  - actionLog の記録：`key` と `count` を持つ `pressKey`
  - Playwright のキーボード配列：`Space` を含む語彙の名前をすべて確認
- [#2679](https://github.com/bajutsu-e2e/bajutsu/pull/2679)：単位 3
  - adb バックエンド：キーコードを 1 回の `input keyevent` で `count` 回送信。14 トークンを宣言
  - 読み取りのバリア：`select_all` と同じく、デバイスの時計が応答したときだけ設定
  - `pressKey` の記録：どのバックエンドでも `key` チャネル
- [#2679](https://github.com/bajutsu-e2e/bajutsu/pull/2679)：単位 4〜6、項目の完了
  - 単位 4：iOS のランナーに `POST /pressKey` を追加。2 つのトランスポートで応答
  - 単位 4 の計測：iOS 27.0 の Simulator で、生成した XCUITest を標準のキーボード設定のまま実行
  - 計測の結果：アプリに届いたキーは `Enter`、`Space`、`Backspace` の 3 つ
  - 届かなかったキー：カーソル移動のキー、`Delete`、`Tab`、シートの上の `Escape`
  - 単位 4 の宣言：iOS Simulator の経路は 3 つのトークン。実機と WebDriver の経路は宣言なし
  - 今後の余地：ハードウェアキーボードを接続した状態での計測による、対応キーの拡大
  - 単位 5：Playwright、UI Automator、XCUITest の 3 エミッターがネイティブのキー入力を出力
  - 単位 5 の制約：iOS バックエンドが宣言しないキーは、XCUITest のエミッターが `CodegenError` で拒否
  - 単位 6：日英のドキュメントへの記載と、web デモの `<dialog>` と `press.yaml` の追加
  - `press.yaml` の確認：入力欄の編集と `Escape` によるダイアログの終了を Chromium で実行し、成功

## 参考

[BE-0265](../BE-0265-text-editing-steps/BE-0265-text-editing-steps-ja.md) は、テキスト編集ステップです。この項目は、ステップの形と、バックエンドごとの動作を実装時に確かめる進め方を、[BE-0265](../BE-0265-text-editing-steps/BE-0265-text-editing-steps-ja.md) から受け継ぎます。

[BE-0489](../BE-0489-paste-step/BE-0489-paste-step-ja.md) は、約束する前に iOS のキーボードの挙動を測った、paste ステップの先例です。

[BE-0128](../BE-0128-device-step-capability-preflight/BE-0128-device-step-capability-preflight-ja.md) と [BE-0212](../BE-0212-granular-device-control-capabilities/BE-0212-granular-device-control-capabilities-ja.md) は、この項目が再利用する capability の preflight の仕組みと、操作ごとのトークンです。

[BE-0062](../BE-0062-playwright-codegen/BE-0062-playwright-codegen-ja.md) は、この項目が `press` を `keyboard.press` に対応づけるよう拡張する、Playwright のエミッターです。
