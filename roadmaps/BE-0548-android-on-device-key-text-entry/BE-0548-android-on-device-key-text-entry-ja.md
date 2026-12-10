[English](BE-0548-android-on-device-key-text-entry.md) · **日本語**

# BE-0548 — Android の 7 ビットテキストを常駐サーバーが注入するキーイベントで入力する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0548](BE-0548-android-on-device-key-text-entry-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0548") |
| 実装 PR | [#2695](https://github.com/bajutsu-e2e/bajutsu/pull/2695)（単位 1〜4、7）、[#2712](https://github.com/bajutsu-e2e/bajutsu/pull/2712)（単位 5〜6） |
| トピック | Platform support |
| 関連 | [BE-0476](../BE-0476-android-non-ascii-text-entry/BE-0476-android-non-ascii-text-entry-ja.md)、[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md)、[BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol-ja.md)、[BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md)、[BE-0233](../BE-0233-adb-clipboard-fidelity/BE-0233-adb-clipboard-fidelity-ja.md)、[BE-0489](../BE-0489-paste-step/BE-0489-paste-step-ja.md) |
<!-- /BE-METADATA -->

## はじめに

Android バックエンドの `type` ステップは、7 ビットのテキストを `adb shell input text` で入力します。7 ビットの
テキストとは、`str.isascii()` が受け付ける範囲の文字だけでできたテキストです。呼び出しのたびに、最初のキーが
アプリへ届く前に2つのプロセスが起動します。1つは Bajutsu を動かすコンピューター上の `adb shell` クライアントです。
もう1つは、デバイス上で `input` コマンドを動かす Java 仮想マシンです。

この項目は、同じキーイベントを常駐 UI Automator サーバーへ移します。常駐サーバーは、Bajutsu がデバイス上で
動かし続けるインストルメンテーションのプロセスです。階層の読み取りとタップ、7 ビットの範囲を外れるテキストの入力を
すでに担っています。サーバーは、`input text` と同じ仮想キーボードの文字マップからキーイベントを組み立てます。
組み立てたイベントを `UiAutomation.injectInputEvent` で注入し、入力が届いたことをアクセシビリティイベントの
流れから確かめます。

フィールドが受け取るのは引き続き本物のキーイベントなので、パスワードフィールドとキーリスナーはこれまでどおり
動きます。なくなるのは、`type` ステップのたびに払うプロセスの起動です。テキストが届いたかどうかわからない状態も
なくなります。

## 動機

[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md)
の背景にあるステップ遅延の調査は、2つのプロセス起動の費用を見積もっています。その
[Android レポート](../BE-0407-step-latency-driver-internal-tuning/misc/step-performance/reports/android.md)は、
`adb shell input` の呼び出し全体を約70ミリ秒としています。
[BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance-ja.md) がタップで実測した値です。
この値は2つのプロセス起動の両方を含みます。7 ビットの `type` ステップは、キーイベントが1つも生まれる前に、
おおよそ70ミリ秒を使う計算です。

リテラルの `%s` を含むテキストは、`input` の起動を2回払います。`input` コマンドは `%s` を空白として読み、
その書き方自体をエスケープする手段を持ちません。ドライバーはこの制約を、呼び出しを2回に分けて回避しています
（[BE-0476](../BE-0476-android-non-ascii-text-entry/BE-0476-android-non-ascii-text-entry-ja.md)）。

しかも、ドライバーは結果について何も知りません。`input` コマンドは、イベントをキューへ入れた時点で終了します。
テキストの後にバリアも張りません。次の読み取りからは、まだ追いついていないフィールドと、テキストを受け取らなかった
フィールドの区別がつきません。タップにはこの答えがすでにあります。常駐サーバーがタップを反映したイベントの
デバイス時刻を返し、次の読み取りはその時刻だけを待ちます。

デバイス側のステップ実行器も、この変更を必要とします。実行器のプロトコルは
[BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol-ja.md)
が定めています。そのプロトコルで束ねた `type` ステップは、`/type` のリクエストの形と、フォーカスを持つフィールドへ入力する意味を
再利用します。Android のサーバーがデバイス上で入力する手段は、現在は `/type` だけです。
その `/type` は `ACTION_SET_TEXT` でフィールドの値全体を置き換え、パスワードフィールドを拒否します。
パスワードフィールドへの 7 ビットの `type` は、現在は動きますが、束ねた呼び出しの中では止まってしまいます。Android の
実行器（[BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md)）は、
束ねた呼び出しの途中で `adb shell` を呼ぶこともできません。

後から読む人は、次の3箇所で成果を確かめられます。

| 確かめる場所 | 期待する結果 |
|---|---|
| ステップ遅延のベンチマーク（`step-latency-benchmark` として提案中） | Android の 7 ビットの `type` ステップが、上で見積もった起動の分だけ速い |
| `demos/showcase/scenarios/text_entry_android.yaml` | Compose と Views のショーケースアプリで引き続き通る |
| パスワードフィールドと `%s` を含むテキスト | 7 ビットのテキストがキャレット位置に入り、` 100%sure` が1回の呼び出しで届く |

## 詳細設計

### `/type` のモードではなく新しいエンドポイント

サーバーに `POST /keys` を加えます。本体はテキストを base64 で運びます。`/type` と同じ符号化なので、
テキストはリクエストターゲットとログのどちらにも残りません。クエリは、`/type` と同じく `since` の時刻を運びます。

`/type` のクエリフラグではなくパスを足すのは、古いサーバーの振る舞いのためです。この項目より前に作ったサーバーは、
未知のフラグを無視して `ACTION_SET_TEXT` でテキストを設定してしまいます。その結果、パスワードフィールドは拒否され、
キーリスナーは呼ばれません。どちらの結果もエラーになりません。未知のパスなら 404 が返るので、ドライバーは理由を
把握したうえで `input text` へ戻れます。

### サーバーの処理

サーバーは次の表の順に処理します。

| 手順 | 処理 |
|---|---|
| 1 | `/type` と同じく、`since` より新しいアクセシビリティイベントを待ち、続いてアイドルを待つ |
| 2 | 既存のフォーカス待ちの予算の範囲で、編集可能なノードが入力フォーカスを持つまで待つ。パスワードフィールドも対象に含める |
| 3 | `KeyCharacterMap.load(KeyCharacterMap.VIRTUAL_KEYBOARD).getEvents(chars)` で、テキストをキーイベントへ変換する。対応のない文字があれば 422 で応答する |
| 4 | 各イベントに新しいイベント時刻を付け、`UiAutomation.injectInputEvent(event, true)` で注入する。プラットフォームが注入を拒んだら、そこで止めて既存の注入エラーのステータスで応答する |
| 5 | 最後の注入が戻ったら、上限のある予算の範囲でアプリのアイドルを待つ。続いて、最後のキーダウンより新しい `TYPE_VIEW_TEXT_CHANGED` イベントのうち最新のものを取る。あればそのデバイス時刻を、なければ未確認であることを応答で返す |

手順2で `ACTION_SET_TEXT` への対応を問わないのは、キーイベントがその操作もフィールドのテキストの読み取りも
必要としないからです。手順3の 422 は、7 ビットのテキストでも起こりえます。
`input_text_can_type` は `str.isascii()` の文字をすべて通しますが、`\x1b` のような制御文字に対応するキーは
文字マップにありません。このテキストは、現在もステップを失敗させます。`input text` が、対応のない同じ文字で
異常終了するからです。手順4の呼び出しは、サーバーがタップの注入にすでに使っているものです。手順5で返す時刻は、確定した
タップの応答と同じ応答項目に入ります。

手順5でアイドルを待つのは、テキストの変更を通知する時機がツールキットごとに違うからです。View のフィールドは、
キーを処理する途中でイベントを送ります。Compose のフィールドは、後で行うセマンティクスツリーの走査からイベントを送ります。
どちらのイベントも、最後のキーを処理する前に届くことがあります。そのとき、フィールドはテキストの先頭部分しか
持っていません。アイドルとは、プラットフォームが定める静止の時間のあいだ、アクセシビリティイベントが届かない状態です。
この時間は、Compose のフィールドがまだ済ませていない走査を含みます。そのため、アイドルの後で最新のイベントは
テキスト全体を反映しています。両方のショーケースアプリでこの点を確かめる作業は、進捗の節にあります。

### 値を比べない確認

手順5で確かめるのは、フィールドが変わったことです。フィールドの値とテキストを比べることはしません。等値の比較は、
次の表のようにアプリが入力を作り替える場面で、正しい入力を誤りと判定してしまいます。

| 作り替えの例 | 値に起きること |
|---|---|
| 文字数の上限などの入力フィルター | 文字を落とす、または書き換える |
| 電話番号の欄などの書式整形 | 区切り文字を挟む |
| パスワードフィールド | 伏せ字のテキストを返す、またはテキストを返さない |

値の判定は、引き続きシナリオ自身のアサーションが担います。第一原則1により、その判定は機械で検査でき、デバイスの
外にあります。変更イベントが決めるのは、次の読み取りがデバイスによるテキストの反映を待つ必要があるかどうかの
1点だけです。

### ドライバーの経路

`AdbDriver.type_text` は、テキストとリースの状態から経路を選びます。

| テキスト | 常駐サーバー | 経路 |
|---|---|---|
| 7 ビット | 動いていて `/keys` に応答する | `POST /keys` |
| 7 ビット | 復旧を試みても動いていない、またはこのリースで一度 404 を返した | 現在と同じ `adb shell input text` |
| 7 ビットを超える | 問わない | 現在と同じ `POST /type` |

経路を決めるのはテキストとサーバーの版なので、実行のたびに同じ経路を選びます（第一原則2）。ドライバーは 404 を
リースの終わりまで覚えます。古いサーバーの費用は、余分なリクエスト1回で済みます。

タイミングが経路に影響しうるのは、リースの途中でサーバーを失った場合だけです。ドライバーは 7 ビットのテキストの
経路を決める前に、`_revive_channel_for_text` を呼びます。7 ビットを超えるテキストが現在使っている復旧と同じものです。
サーバーが戻れば、テキストはバリア付きの `/keys` に残ります。`input text` への切り替えは、復旧でサーバーが戻らない
ときに限ります。この経路はバリアを張りません。現在の 7 ビットの入力と同じです。サーバーを失ったリースでは、
読み取りを引き継ぐダンプの経路もバリアを持たないので、この損失は受け入れます。

それ以外の拒否ではステップを失敗させ、`input text` へは戻りません。注入エラーのステータスは手順4から返り、そのときには
一部のキーがすでに入っているおそれがあります。切り替えるとキーを二重に入力しかねません。422 とフォーカスの不在は、
どちらも注入より前に起きるので、まだ何も入っていません。それでもステップを失敗させます。切り替えても同じ状態に
出会い、役に立つ入力ができないからです。

コンピューターから送り出せなかったリクエストは、拒否ではありません。サーバーは何も受け取っていないので、
キーが二重に届くことはありません。ドライバーはこの入力を `input text` で打ちます。

フォーカス中のノードが編集可能でない状態は、フォーカスの不在とは異なります。独自のキーパッドは、この状態で
キーイベントを受け取ることがあり、現在は `input text` で入力できます。サーバーは何も注入せずに 412 を返し、
ドライバーはこの入力を `input text` で打ちます。

確定した応答は、確定したタップと同じく、返された
時刻から読み取りのバリアを設定します。未確認の応答は、パンと `delete_text` がすでに使う追いつき待ちのバリアを張ります。現在の 7 ビットの入力は、
バリアを張りません。

応答が失われたときは、`/type` とタップがすでに使っている規則に従います。ドライバーは警告を記録し、再送しません。
再送するとテキストを二重に入力するおそれがあるからです。届かなかったテキストは、シナリオ自身のアサーションで
不合格になります。

### 変わらないもの

新しい経路が入力できる文字は、`input text` が入力できる文字と同じです。どちらの経路も仮想キーボードの文字マップを
使うからです。Input Method Editor (IME) は、どちらの経路でも同じ種類の注入されたキーイベントを受け取ります。
戻り先の経路が使うので、リテラルの `%s` の分割は `adb.text_script` から消しません。新しい経路では分割が要りません。

エンドポイントは、フォーカスを持つフィールドが `into` の対象かどうかを確かめません。`input text` も確かめません。
`into` のタップが、すでにフォーカスをそこへ移しています。

## 検討した代替案

| 代替案 | 採らなかった理由 |
|---|---|
| すべての文字列に `ACTION_SET_TEXT` を使う | パスワードフィールドを拒否し、キーリスナーと IME のアクションを飛ばす。[BE-0476](../BE-0476-android-non-ascii-text-entry/BE-0476-android-non-ascii-text-entry-ja.md) はこの理由で 7 ビットのテキストをキーイベントに残した |
| クリップボードと `KEYCODE_PASTE` | Android 10 以降、クリップボードを読めるのはフォーカスを持つアプリとデフォルトの IME だけになった。サーバーはどちらでもないので、元のクリップを読んで戻せない |
| 同じ貼り付けでプレビューを隠す | プレビューを隠す追加情報はシステム UI の内部の値で、公開リファレンスにない。プラットフォームがこの値を尊重するのは、エミュレーターの上か、シェルのパッケージからのクリップに限られる |
| `Instrumentation.sendStringSync` | 同じプロセスで同じ文字マップを使う。サーバーのタップがすでに使っている呼び出しのほうを選ぶ |
| `input text` のために `adb shell` の接続を保ち続ける | 減るのは `adb` クライアントの起動だけで、呼び出しごとに `input` は起動し、ドライバーは確認も得られない |
| [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) の実行器を待つ | [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) は iOS の実行器を待っている。この変更は単独で入り、実行器の束ねた `type` は `/keys` を再利用できる |

クリップボードの経路には、元のクリップを戻せない問題のほかに2つの費用があります。1つ目に、貼り付けは
`clipboard` アサーション（[BE-0233](../BE-0233-adb-clipboard-fidelity/BE-0233-adb-clipboard-fidelity-ja.md)）と
`paste` ステップ（[BE-0489](../BE-0489-paste-step/BE-0489-paste-step-ja.md)）が読む内容を上書きします。2つ目に、
Android 12 以降は、別のアプリがコピーした内容をアプリが貼り付けるたびに通知を表示します。この通知は、ステップの
スクリーンショットに写り込むことがあります。[BE-0476](../BE-0476-android-non-ascii-text-entry/BE-0476-android-non-ascii-text-entry-ja.md) は、1つ目の費用を理由にクリップボードの経路を以前に退けました。
入力した秘密の値がデバイスに残る点も、そのとき指摘しています。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 常駐サーバーに `POST /keys` を加える（画面とフォーカスの待ち、同期注入）
- [x] アイドルの後で最新の `TYPE_VIEW_TEXT_CHANGED` イベントによって入力を確かめる
- [x] ドライバーで 7 ビットのテキストを新しいエンドポイントへ回し、404 からの戻りとバリアを実装する
- [x] 経路の表、戻り、応答が失われたときの警告のユニットテストを加える
- [x] 両方のショーケースアプリで、`text_entry_android` と 7 ビットのパスワードフィールド入力を走らせる
- [x] ~~ステップ遅延のベンチマークで、7 ビットの `type` ステップを変更の前後に測る~~
  - この単位が名指しするベンチマーク [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark-ja.md) へ移管。
    ベンチマークは未実装で、手で計った結果には [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark-ja.md) が取り除こうとするばらつきが残るため。
    [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark-ja.md) には、この計測を引き受ける旨を追記済み。
- [x] ドライバーのドキュメントとサーバーの README を両言語で更新する

ログ：

[#2695](https://github.com/bajutsu-e2e/bajutsu/pull/2695) で、2026-12-01 に `/keys` を加え、7 ビットのテキストをそこへ回しました。
ユニットテストとドキュメントも更新しています。
コンピューターから送り出せなかったリクエストは、`input text` に切り替えます。
指定したベンチマークがまだ存在しないため、測定は残っています。

同日、Android 14 のエミュレーターで `text_entry_android` を実行し、両方のショーケースアプリで成功しました。
Compose アプリのパスワード欄には、入力した文字数と同じ数の伏せ字が表示されました。
Views アプリにはパスワード欄がないため、実行の項目は残します。
サーバーは、キーに由来するイベントを待ってからアイドルを判定するようにしました。

同日、フォーカス中のノードが編集可能でない場合は、ステップを失敗させずに `input text` へ切り替えるようにしました。

同日、確認に使うイベントを、入力欄と同じウィンドウのものに限りました。
エミュレーターでは、Views アプリの入力が確認済みになりました。
Compose アプリはテキスト変更イベントを発行しなかったため、入力は未確認のまま、バリアを張ります。

[#2712](https://github.com/bajutsu-e2e/bajutsu/pull/2712) で、2026-12-02 に Android の両方のショーケースアプリへサインイン画面（`SHOWCASE_SIGNIN`）を加えました。
新しいシナリオ `text_entry_password_android` は、`%s` を含む 7 ビットのテキストをユーザー名とパスワードの欄へ入力します。
Android 15 のエミュレーターでは、このシナリオと `text_entry_android` が両方のアプリで成功しました。
ホストの負荷が高いときに、Views の 1 回の実行で、最初のキーが入った後に `/keys` の応答が失われました。
ドライバーは再送せず、シナリオ自身のアサーションが実行を失敗させました。設計どおりの振る舞いです。
ベンチマークによる計測は [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark-ja.md) へ移したので、この項目は完了です。

## 参考

| 資料 | この項目での役割 |
|---|---|
| [BE-0476](../BE-0476-android-non-ascii-text-entry/BE-0476-android-non-ascii-text-entry-ja.md) | `/type` エンドポイントと、この項目が置き換える 7 ビットの経路 |
| [BE-0407 の Android レポート](../BE-0407-step-latency-driver-internal-tuning/misc/step-performance/reports/android.md) | `adb shell input` の呼び出し1回の費用 |
| [BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol-ja.md)、[BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) | `type` ステップを束ねるデバイス側の実行器 |
| [`UiAutomation.injectInputEvent`](https://developer.android.com/reference/android/app/UiAutomation#injectInputEvent(android.view.InputEvent,%20boolean)) | 注入の呼び出し |
| [`KeyCharacterMap.getEvents`](https://developer.android.com/reference/android/view/KeyCharacterMap#getEvents(char[])) | 文字からキーイベントへの変換 |
| [`AccessibilityEvent.TYPE_VIEW_TEXT_CHANGED`](https://developer.android.com/reference/android/view/accessibility/AccessibilityEvent#TYPE_VIEW_TEXT_CHANGED) | 入力を確かめるイベント |
| [`ClipboardManager`](https://developer.android.com/reference/android/content/ClipboardManager) | 採らなかったクリップボードの経路の背景にある、バックグラウンドからの読み取り制限 |
