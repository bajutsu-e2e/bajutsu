[English](BE-XXXX-adb-target-scoped-settle.md) · **日本語**

# BE-XXXX — adb の操作前 settle を、対象とそれに重なる要素が静止した時点で終える

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-XXXX](BE-XXXX-adb-target-scoped-settle-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **承認済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| トピック | Driver & backend architecture |
| 関連 | [BE-0332](../BE-0332-read-lag-barrier/BE-0332-read-lag-barrier-ja.md)、[BE-0339](../BE-0339-adb-device-side-actuation/BE-0339-adb-device-side-actuation-ja.md)、[BE-0351](../BE-0351-adb-settle-proven-key/BE-0351-adb-settle-proven-key-ja.md)、[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md)、[BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) |
<!-- /BE-METADATA -->

## はじめに

Android の[ドライバ](../../docs/ja/glossary.md#driver-backend-actuator-platform)は、セレクタで対象を指すジェスチャの前に、毎回画面の静止を待ちます。この待ちはホスト（Bajutsu を動かすコンピュータ）側の `_settle()` で走ります。`_settle()` は、連続する2回の読み取りで全ノードの identifier と frame が一致するまで、アクセシビリティツリーを読み続けます。そのため、画面のどこかで frame の動き続けるノードがあると、対象自体は止まっていても、ジェスチャのたびに8秒の settle 予算を使い切ります。

同じジェスチャのデバイス側では、この判定がすでに絞り込まれています。`/act` ハンドラは対象自身の境界矩形を読み直しのたびに比べるので、ほかの場所で動くノードに引き止められません。この変更は [BE-0332](../BE-0332-read-lag-barrier/BE-0332-read-lag-barrier-ja.md) の追補として記録されています。

この項目は、ホスト側の settle に、より狭い2つ目の終了条件を加えます。連続する2回の読み取りが次の3点で一致すれば、待ちを終えてよいことにします。対象が1つの要素と1つの frame に解決されること、ツリーのノードの並びが変わらないこと、対象に重なるノードがすべて frame を保つことの3点です。この変更は待ち時間を縮めるだけで、合否の規則には手を入れません。曖昧なセレクタは狭い終了条件を通らず、これまでどおり `AmbiguousSelector` で失敗します。

## 動機

現在のホスト側 settle は、意味のある動きと意味のない動きを区別できません。待ちは全ノードの `(identifier, frame)` の組を整列して比べます（[`coordinate_tree.py`](../../bajutsu/common/drivers/coordinate_tree.py) の `_stable_key`）。ラベルと値は比較から外しているので、時刻のラベルが進んでも待ちは止まりません。一方で、どこかの frame が変われば待ちは続きます。自動で送られるカルーセル、伸びていくプログレスバー、画面の別の場所でフリング後に減速し続けるリストが典型です。

このような画面では、タップのたびに予算を使い切ります。`AdbDriver._settle()`（[`adb_driver.py`](../../bajutsu/common/drivers/adb/adb_driver.py)）のループは、2つの条件がそろうまで回ります。`_SETTLE_DEADLINE_S`（8.0秒）が過ぎることと、`_MIN_DEVICE_WAITS`（4回）の読み取りを終えることです。そのあと `settle: the tree was still changing` を記録し、最後の読み取りから対象を解決します。シナリオは成功しますが、その画面でのジェスチャは毎回、何も決めない8秒の待ちを払います。

デバイス側は同じ種類の画面に出会い、自分の側で解決しました。ステータスバーの時計、スピナー、点滅するカーソルが、以前はすべての `/act` に読み直しの予算を使い切らせていました。BE-0332 の追補以降、`/act` は対象自身の境界矩形が止まった時点で待ちを終えます。`/act` の直前に走るホスト側の settle は、画面全体の比較のまま残りました。

画面全体の比較は、対象の座標以外の判断も守っています。狭い規則も、その判断を守り続ける必要があります。ホストは settle 後のツリーから次の3つを決めます。

| 判断 | ツリーから読むもの |
|---|---|
| セレクタがどの要素を指すか、曖昧かどうか | セレクタに一致するノードと、その並び |
| 別のノードが対象を覆っていないか | frame が対象と重なるノードと、その文書順 |
| 座標経路で、どこに触れるか | 対象の frame と画面の大きさ |

どの行も、セレクタに一致せず対象にも重ならないノードの frame は読みません。この項目の3つの一致条件は、表のすべての行を覆います。3条件の外にある frame の動きが、狭い終了条件で無視してよい動きです。

後から確かめられる成果は、このような画面での settle の読み取り回数です。偽のツリーで対象以外のノードを毎回動かすユニットテストでは、`_settle()` が警告なしに2回の読み取りで戻るはずです。現在は同じテストが期限まで回ります。実機では、進捗に挙げた計測で、タップステップの settle 部分が約8秒から2回の読み取りに縮むはずです。

## 詳細設計

### 狭い終了条件を適用する範囲

`_settle()` は、省略できるセレクタ引数を受け取るようになります。`_device_act()` からの `_resolve_target()` の呼び出しがセレクタを渡し、この呼び出しが `tap`、`doubleTap`、`longPress` を担います。`pinch` と `rotate` は、常駐サーバ経由でもホスト側の frame から2本の指の位置を決めるので、画面全体の比較を保ちます。`_scroll_into_view()` は、呼び出し元の `_resolve_target()` がセレクタを受け取ったときに限り、各スクロール後の settle へそれを引き継ぎます。

狭い終了条件には、さらに次の3つの前提を課します。

| 前提 | 理由 |
|---|---|
| このジェスチャでデバイス側の操作チャネルを使える | `/act` は注入の前にデバイス上で対象の境界矩形を読み直すので、ホスト側の frame が触れる位置にならない |
| デバイスが2回とも settle 済みと報告した（`_device_settled is not False`） | デバイスが落ち着かせられなかった読み取りは何も証明せず、画面全体の比較もこの条件を求めている |
| 先に `_await_catchup()` が閉じている | 読み取り遅延のバリアは待ちの前にこれまでどおり走るので、直前のジェスチャより古いツリーは判定に加わらない |

最初の前提を決めるのは、チャネルの状態ではなく呼び出し側です。`_device_act()` は、自身の `_resolve_target()` の呼び出しへセレクタを渡します。その呼び出しが届く `_scroll_into_view()` も、そのセレクタを引き継ぎます。選択UIの経路と `_resolve_frame_and_screen()` は、セレクタを渡しません。`_device_act()` が False を返したあとの座標経路も、すべて渡しません。狭い終了条件は `_settled_key` を `None` に戻すので、そうした座標経路は画面全体をあらためて読み直します。

座標経路は画面全体の比較を保ちます。座標経路ではホスト側の frame がそのまま触れる位置になります。また [BE-0351](../BE-0351-adb-settle-proven-key/BE-0351-adb-settle-proven-key-ja.md) は、裂けた frame が2回の読み取りで一致したあとに正しい値へ直った例を記録しています。常駐サーバのある端末では `/act` が通常の経路なので、座標経路に強い証明を残しても損はありません。`settled_query()` と `is_tappable()` も画面全体の比較を保ちます。どちらも、`/act` がデバイス上で解決し直すジェスチャを運ばないからです。

### 対象に絞った一致判定

待ちの中で連続する2回の読み取りを、それぞれ A、B と呼びます。次の表のすべての行が成り立つとき、2回の読み取りはそのセレクタについて一致したとみなします。

| 検査 | 成り立つ条件 |
|---|---|
| 対象が一意 | `resolve_unique` と同じ照合規則で、セレクタが A でも B でもちょうど1つの要素に一致する |
| 対象が同じ | 2つの一致が、同じ identifier と同じ frame を持つ |
| 構造が同じ | 文書順に並べたノードの identifier の列が A と B で等しい（identifier のないノードは空文字列として数える） |
| 周辺が静止 | frame が対象の frame と交わるノードについて、`(identifier, frame)` の組の多重集合が A と B で等しい |

構造の検査は、ノードの出現、消滅、文書順の入れ替わりを捉えます。周辺の検査は、対象の上を滑るオーバーレイや兄弟要素を捉えます。対象の領域へ入ってくるノードは B の周辺にだけ現れるので、2つの多重集合は一致しません。対象の祖先は frame が対象を含むので、すべて周辺に入ります。そのため、動くコンテナはこれまでどおり待ちを引き止めます。

待ちは、画面全体の比較とこの判定のどちらかが先に成り立った時点で終わります。どちらの判定も同じ2回の読み取りを使うので、静止した画面での settle のコストは現在と変わりません。狭い判定が読み取りを増やすことはありません。

### 変わらないもの

狭い終了条件が変えるのは、待ちを止めてよい時点です。判定結果を左右する規則には手を入れません。

| 対象 | 振る舞い |
|---|---|
| 曖昧さ | 一致が2つ以上ある読み取りの組は対象の一意性の検査に通らず、待ちは現在の条件で続く。返したツリーに対する最後の `resolve_unique` が、以前と同じく `AmbiguousSelector` を送出する |
| 見つからない場合 | 一致がない読み取りの組も同じ検査に通らない。対象へ向けてスクロールする経路（[BE-0210](../BE-0210-android-actuation-fidelity/BE-0210-android-actuation-fidelity-ja.md)）は以前と同じく走る |
| 証明済みのキー | 狭い終了条件は、タイムアウト時と同じく `_settled_key` を `None` に戻す。BE-0351 はこのキーを画面全体の静止の証明に限っており、狭い判定はその証明にならない。後続の settle は、狭い終了条件を根拠に1回読みの高速経路を使えない。古い証明済みのキーを残すと、後続の1回の読み取りが偶然一致して待ちを省いてしまう |
| 予算 | 期限、読み取り回数の下限、期限切れの警告は、値も意味も変わらない |

### 決定性

早く終えると、重複する要素が現れる前に一意の一致をタップしてしまう、という懸念があります。この懸念が当てはまるのは、2回の読み取りのどちらにもない重複だけです。B に現れた重複は、構造の検査が捉えるからです。そのような遅れて現れる重複に対して、現在の画面全体の settle も狭い判定より強くは守れていません。静止した画面では、画面全体の settle も同じ2回の読み取りで止まるからです。画面全体の settle が長く待つのは、無関係な frame がたまたま動き続けているときだけです。その延長中に現れた重複が捉えられるのは、規則ではなく、無関係な動きという偶然のおかげです。狭い判定はこの偶然を取り除くので、結果が無関係なアニメーションの有無に左右されなくなります。

どの判断も、2つのツリーの決定的な比較のままです。待ちに固定の停止は入らず、どの経路にも Large Language Model（LLM）は入りません。

### テスト

ユニットテストは、偽の常駐チャネルと偽の時計で `_settle()` を動かします。

| 状況 | 期待する結果 |
|---|---|
| 対象以外のノードが毎回動く | 警告なしに2回の読み取りで戻る |
| 対象が動く | 狭い終了条件を使わず、現在と同じに振る舞う |
| 対象に重なるノードが動く | 狭い終了条件を使わない |
| 2回の読み取りのあいだにノードが現れる | 狭い終了条件を使わない |
| セレクタが2つの要素に一致する | 待ちが続き、ジェスチャは現在と同じく `AmbiguousSelector` を送出する |
| 狭い終了条件の前に証明済みのキーがあった | 終了後の `_settled_key` は `None` |
| デバイス側の操作チャネルがない | 画面全体の比較の振る舞いは変わらない |
| デバイスが読み取りを未 settle と報告する | 狭い終了条件を使わない |
| 対象以外が動く画面での `pinch` や `rotate` | 狭い終了条件を使わない |
| `_device_act()` が settle のあとで座標経路へ戻る | 戻った先の settle は画面全体の比較を使う |
| 座標経路や `set_picker_value` の解決が対象へスクロールする | スクロール後の settle は画面全体の比較を使う |

## 検討した代替案

**次のステップのセレクタをステップループへ渡し、操作後の待ちをそのセレクタで終える案。** 終えるべきループ側の待ちが存在しないので、採りません。ステップループは操作のあとに settle を走らせません。ジェスチャに続く settle は次のジェスチャの中で走り、そのジェスチャはすでに自分のセレクタを持っています。`wait for` ステップは最初の一致で戻り、単純な `assert` は1回だけ読むので、どちらにも縮める settle がありません。先読みはステップをまたぐ状態を増やすだけで、何も節約しません。

**記述された `wait until: settled` を、次のステップの対象に絞る案。** 作者は静かな画面を求めており、狭い待ちはステップが確かめる内容を黙って変えてしまうので、採りません。対象だけが必要な作者は、その対象に `wait for` を書きます。

**ツリー差分による `settled` の待ちを、3回ではなく2回の一致で終える案。** 採りません。BE-0351 は、2回続けて誤ったままだった frame があとで正しい値に直った例を記録しており、短い証明はその frame を受け入れてしまいます。

**画面遷移の静穏期間が閉じる前にツリーの読み取りを始める案。** これは iOS でオーケストレーターが行う `wait until: settled` の話です。iOS では [BE-0310](../BE-0310-ios-accessibility-screen-change-readiness/BE-0310-ios-accessibility-screen-change-readiness-ja.md) の画面遷移シグナルが静穏期間を定めます。adb バックエンドにはそのシグナルがないので、Android に対応する案はありません。読み取りが期間の終わりではなく期間の途中を写すことになるので、採りません。iOS の実行器（[BE-0409](../BE-0409-step-latency-ios-device-executor/BE-0409-step-latency-ios-device-executor-ja.md)）は、読み取りが数十ミリ秒で済むデバイス上へこの待ちを移します。

**アクセシビリティイベントが来なかったときに、デバイス側の確認の読み取りを省く案。** BE-0407 の unit 17 として試し、計測の結果で差し戻しました。確認の読み取りには、読み取りマークを進め続ける役目もあったからです。

**`/act` 経路でホスト側の settle をなくす案。** ホストは曖昧さ、要素の同一性、覆いの有無を自分のツリーから決め続けるので、採りません。

**構造と周辺の検査を省き、対象の frame だけを比べる案。** 対象が静止したまま、オーバーレイが対象の上へ滑り込むことも、重複が現れることもありうるので、採りません。

**[BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) の Android 実行器を待つ案。** 代わりにはなりません。BE-0410 が変えるのは settle が静止を判断する方法（アクセシビリティイベントによる判断）で、settle が見張るべきノードの範囲ではありません。対象に絞った一致判定は、そのままその実行器へ持ち越せます。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [ ] `_device_act()` の解決経路からだけ `_settle()` へセレクタを渡す
- [ ] 対象に絞った一致判定を画面全体の比較と並べて加え、狭い終了条件では `_settled_key` を `None` に戻す
- [ ] 「テスト」に挙げたユニットテストを加える
- [ ] 対象以外が動く画面で、タップステップの settle 部分を変更の前後で計測し、ここに数値を記録する

## 参考

| 資料 | 内容 |
|---|---|
| [BE-0332](../BE-0332-read-lag-barrier/BE-0332-read-lag-barrier-ja.md) | 読み取り遅延のバリアと、`/act` 自身の settle を対象の境界矩形に絞った追補 |
| [BE-0339](../BE-0339-adb-device-side-actuation/BE-0339-adb-device-side-actuation-ja.md) | 注入の前に対象の境界矩形を読み直す、デバイス側の操作チャネル |
| [BE-0351](../BE-0351-adb-settle-proven-key/BE-0351-adb-settle-proven-key-ja.md) | `_settled_key` と、2回の読み取りで一致した裂けた frame |
| [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md) | ステップ待ち時間の調査、`misc/step-performance/` の Android の報告、unit 17 |
| [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) | 計画中の Android 実行器 |
| [`bajutsu/common/drivers/adb/adb_driver.py`](../../bajutsu/common/drivers/adb/adb_driver.py) | `_settle()`、`_resolve_target()`、`_scroll_into_view()` |
| [`bajutsu/common/drivers/coordinate_tree.py`](../../bajutsu/common/drivers/coordinate_tree.py) | 画面全体の射影である `_stable_key()` |
| [Android `AccessibilityNodeInfo.getBoundsInScreen`](https://developer.android.com/reference/android/view/accessibility/AccessibilityNodeInfo#getBoundsInScreen(android.graphics.Rect)) | デバイスが各ノードについて読む境界矩形 |
