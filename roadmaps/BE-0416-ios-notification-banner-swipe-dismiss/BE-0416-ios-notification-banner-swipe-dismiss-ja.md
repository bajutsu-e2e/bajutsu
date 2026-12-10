[English](BE-0416-ios-notification-banner-swipe-dismiss.md) · **日本語**

# BE-0416 — 実行を妨げる iOS の通知バナーをリアクティブにスワイプで消す

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0416](BE-0416-ios-notification-banner-swipe-dismiss-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0416") |
| 実装 PR | [#1975](https://github.com/bajutsu-e2e/bajutsu/pull/1975)（単位 1、4、6、7）、[#2015](https://github.com/bajutsu-e2e/bajutsu/pull/2015)（単位 2、3、5、8） |
| トピック | プラットフォーム対応 |
| 関連 | [BE-0177](../BE-0177-run-behavior-target-config/BE-0177-run-behavior-target-config-ja.md)、[BE-0314](../BE-0314-scenario-interrupt-handlers/BE-0314-scenario-interrupt-handlers-ja.md)、[BE-0315](../BE-0315-ios-native-system-alert-handling/BE-0315-ios-native-system-alert-handling-ja.md)、[BE-0399](../BE-0399-ios-system-alert-interruption-policy/BE-0399-ios-system-alert-interruption-policy-ja.md)、[BE-0406](../BE-0406-system-alert-declared-prompts/BE-0406-system-alert-declared-prompts-ja.md) |
<!-- /BE-METADATA -->

## はじめに

Bajutsu はすでに、2種類の iOS の割り込み画面をモデルに頼らず処理できます。

- アプリ自身のアクセシビリティツリーから見える割り込み画面は、`interrupts` フィールドの条件と復帰手順の組で処理します
  （[BE-0314](../BE-0314-scenario-interrupt-handlers/BE-0314-scenario-interrupt-handlers-ja.md)）。
- ツリーから見えないオペレーティングシステムのアラートは、SpringBoard へのネイティブな照会とプロンプトごとのポリシーで処理します。
  詳細は [BE-0315](../BE-0315-ios-native-system-alert-handling/BE-0315-ios-native-system-alert-handling-ja.md)、
  [BE-0399](../BE-0399-ios-system-alert-interruption-policy/BE-0399-ios-system-alert-interruption-policy-ja.md)、
  [BE-0406](../BE-0406-system-alert-declared-prompts/BE-0406-system-alert-declared-prompts-ja.md) です。

どちらの経路も届かない第三の割り込みがあります。アプリをフォアグラウンドで実行している間にプッシュ通知やローカル通知が届くと、iOS は実行中の画面の上に**通知バナー**を表示します。

本提案は、この通知バナーの存在を検出するネイティブな照会と、スワイプで消すアクションを追加します。どちらも、[BE-0315](../BE-0315-ios-native-system-alert-handling/BE-0315-ios-native-system-alert-handling-ja.md) がシステムアラート向けに確立したリアクティブガードの形に組み込みます。これにより、ステップのタップは、シナリオが宣言していないバナーではなく、シナリオが名指しした要素に届きます。

## 動機

通知バナーは実行中のどの時点でも現れ得ます。ステップがこれからタップしようとしている要素の真上に重なることもあります。通知バナーには、シナリオが確認を置ける決まったきっかけがありません。プッシュ通知の到着はサーバー側に依存します。アプリ自身がスケジュールするローカル通知でも、届くのはどのステップの直後かではなく、実時刻が基準です。

そのため、タップ先がたまたま通知バナーの枠と重なっていると、ステップは意図した要素ではなく通知バナーをタップしてしまうことがあります。重なりが生じた瞬間に、XCUITest 自身のヒットテストが選んだ要素に対して解決されてしまうこともあります。実行のレポートには、通知バナーが現れたという記録が一切残りません。この不具合は、単なる不安定な失敗として読めてしまいます。

このギャップは偶然ではなく、構造に由来します。通知バナーを描画しているのは、テスト対象のアプリの外側のプロセスです。[BE-0315](../BE-0315-ios-native-system-alert-handling/BE-0315-ios-native-system-alert-handling-ja.md) の動機が SpringBoard のアラートについて測定したのと同じ、プロセスの境界です。`interrupts` フィールドの条件は、アプリ自身のツリーに対してだけ評価されます。そのため、判定する相手がありません。

さらに、通知バナーにはボタンがありません。[BE-0315](../BE-0315-ios-native-system-alert-handling/BE-0315-ios-native-system-alert-handling-ja.md) がシステムアラート向けに組んだ決定論的な dismiss は、label でボタンを解決して押します。しかし、実機で通知バナーを消す操作は、タップではなく上方向へのスワイプです。タップすると通知の送信元アプリが開き、実行中のシナリオから画面ごと離れてしまいます。

本提案に必要なジェスチャーは、Bajutsu にすでにあります。`swipe` です（[`docs/scenarios.md`](../../docs/reference/scenario/README.md) に、方向指定形式と座標指定形式の両方が記載済みです）。ただし、通知バナーがどこにあるか、いつ `swipe` を使うべきかを知っている既存の仕組みはありません。

本提案が実現したかどうかは、後から読む人が次の方法で確かめられます。タップの直前に `push` ステップで通知バナーを発生させ、通知バナーの実測された枠がそのタップ先とあらかじめ重なるようにシナリオを組み立てて、実行します。

- 本提案の前は、そのタップの成否は当てになりません。XCUITest が解決する瞬間に、2つの枠がどう重なっているか次第だからです。
- 本提案の後は、タップが発火する前にガードが通知バナーを消し、タップはタップ先に届きます。

## 詳細設計

### Unit 1：実測した通知バナーのアクセシビリティ上の見え方

専用の Simulator 上で、自分自身にフォアグラウンドの通知バナーを出す使い捨てのホストアプリを相手に測定しました。対象は iPhone 17 Pro（iOS 26.5）と iPhone 16 Pro（iOS 18.6）です。iOS 26.3 と 26.4 は、確認した2つのバージョンのあいだに位置するため、個別には測定していません。2つの端点は、識別子とサブツリーを含め、以下のすべてで一致しました。

| 問い | 実測結果 |
|---|---|
| どのプロセスの要素ツリーに現れるか | `com.apple.springboard` です。システムアラートと同じプロセスです。アプリ自身のツリーには何も現れません。 |
| どんな枠や識別子を持つか | `identifier: NotificationShortLookView` を持つ SpringBoard の要素で、label は通知の全文です。iOS 26.5 での実測枠は `{{8, 58.7}, {386, 78.7}}` でした。サブツリーには `ShortLook.Platter` があります。同じ枠を共有するタップ可能な `Button`（`ShortLook.Platter.Content.Seamless`）も1つあり、その label も同じ通知の全文です。 |
| 同時に2枚出したとき何が列挙されるか | 何も増えません。iOS が束ねるため、照会が見つける `NotificationShortLookView` は常に1つで、枠も1つです。Unit 2 が想定した「枠で最前面を選ぶ」順序付けには、解決すべき場面がありません。 |
| XCUITest の割り込み監視に届くか | 届きます。ただし届くのは**操作のとき**だけです。純粋な照会は、何回繰り返しても監視を呼ばず、通知バナーも消しません。 |
| ハンドラ内でスワイプし、`true` を返す前に消えたことを確認できるか | できます。要素自身の枠を起点にスワイプし、消えたことを確認してから `true` を返すハンドラは、ちょうど1回だけ呼ばれました。割り込まれたタップは本来のタップ先に着弾し、アプリはフォアグラウンドのままでした。 |
| 辞退が [BE-0399](../BE-0399-ios-system-alert-interruption-policy/BE-0399-ios-system-alert-interruption-policy-ja.md) の再入ループを再現するか | しません。辞退すると通知バナーは XCUITest 自身のハンドラに渡り、そちらが片付けます。監視が再び呼ばれることもありません。一方、**消さずに** `true` を返す監視は本当にループします。[BE-0399](../BE-0399-ios-system-alert-interruption-policy/BE-0399-ios-system-alert-interruption-policy-ja.md) が測定した際限のない失敗まで走らせず、使い捨てのテスト用監視を6回で打ち切って再現を確認しました。 |

6つの問いの外側で、以下の2つの測定が、下の設計を組み替えました。

**今日の問題はタップの誤爆ではなく、待ち時間です。** 割り込みのないタップは 0.58 秒でした。同じタップが通知バナーの下では **9.18 秒**かかりました。監視なしの場合も、[BE-0399](../BE-0399-ios-system-alert-interruption-policy/BE-0399-ios-system-alert-interruption-policy-ja.md) の辞退する監視の場合も同じです。XCUITest は何かを押すのではなく、通知バナーが消えるまで待っていました。スワイプするハンドラを入れると **3.72 秒**になりました。

測定したどの構成でも、通知バナーがタップを受け取ることはありませんでした。XCUITest 自身のハンドラが通知バナーのボタンを押すこともありませんでした。アプリの `didReceive` デリゲートが一度も発火しなかったからです。動機の節は、通知バナーをタップすると通知元アプリが開く危険を挙げています。この危険は、今日の挙動の説明ではありません。**この項目自身の実装**が避けるべき選択肢の説明です。

同じ測定は、その隣に並ぶ2つの主張も退けます。ステップが「意図した要素ではなく通知バナーをタップしてしまう」ことはありません。また、重なりが生じた瞬間に「XCUITest 自身のヒットテストが選んだ要素に対して解決される」こともありません。どちらも Unit 1 を実施する前に本提案が仮定していた内容です。上の測定ではどの構成でも、割り込まれたタップは意図したタップ先に着弾しました。

この2つの主張が退けられると、この項目自身の反証基準も一緒に退けられます。反証基準とは、動機の節が成否を確かめる基準として挙げる「タップはタップ先に届きます」という観察です。この観察は、本提案の前後で同じになり、何も見分けられません。前後を分けるものは別のところにあります。Unit 1 の測定が代わりに確立したのは、2つの根拠です。1つは、次に述べる偽のステップ失敗です。もう1つは、Unit 8 が対象とする壊れた `after.png` と視覚回帰の撮影です。

**`systemAlertHandling` が有効なら、通知バナーが来ただけで通るはずのステップが落ちます。** [BE-0399](../BE-0399-ios-system-alert-interruption-policy/BE-0399-ios-system-alert-interruption-policy-ja.md) の監視は、割り込んでいる要素に `alert.buttons` を問い合わせます。通知バナーはボタンをちょうど1つ返し、その label は通知本文そのものです。どの規則も同定できないので、`recordDeclined` が走ります。[BE-0406](../BE-0406-system-alert-declared-prompts/BE-0406-system-alert-declared-prompts-ja.md) Unit 2b は、この記録を、通った `expect` を上書きするステップの失敗に変えます。直接測定した結果は `wouldRecordDeclined=true` でした。実行が期待したボタンの位置に、通知本文が並びました。この欠陥は、この項目が作ったものではありません。Unit 4 を出荷すると、この欠陥が取り除かれます。

persistent スタイルの通知バナーは、iOS が「Ready for Apple Intelligence」の通知に使うスタイルで、自動では消えません。この項目のきっかけになったのも、この通知バナーの場面です。Simulator の `VersionedSectionInfo.plist` の `alertType` を `2` に書き換えて、別途測定しました。このスタイルの通知バナーは、30 秒を超えても消えずに残り続けます。それでも XCUITest はこれを片付け、3.53 秒でタップを着弾させました。つまり、persistent な通知バナーでは待ち時間の差が消え、偽の失敗だけが残ります。この項目の第一の根拠が待ち時間ではなく失敗のほうだというのは、この測定によります。

### Unit 2：決定論的な存在照会

通知バナーが表示中かどうかを返す driver のメソッドを追加します。表示中なら、Unit 3 のスワイプが必要とする画面上の枠も返します。形は [BE-0315](../BE-0315-ios-native-system-alert-handling/BE-0315-ios-native-system-alert-handling-ja.md) の `system_alert_labels()` にならいます。事実だけを返し、何も判断しない、ブロックしない薄い読み取りです。

メソッドは、専用の capability トークンの後ろに置きます。[BE-0315](../BE-0315-ios-native-system-alert-handling/BE-0315-ios-native-system-alert-handling-ja.md) の照会を `HANDLE_SYSTEM_ALERT` が守るのと同じ形です。最初にこのトークンを宣言するのは iOS XCUITest バックエンドだけです。宣言しないバックエンドは、エラーではなく不在を返します。

照会の形は、Unit 1 が確定しました。SpringBoard のツリー全体に対して `NotificationShortLookView` を照合し、返すのは最大1つです。iOS が同時の通知バナーを束ねるからです。コストも実測しました。通知バナーが出ていないときで約 32 ミリ秒です。隣にある既存の `springboard.alerts.firstMatch.exists` は約 15 ミリ秒です。

Unit 1 は、この照会が何のためのものかも絞り込みました。Unit 4 が取る割り込み経路では、この照会は使えません。その経路は、すでに通知バナーの要素を手に持っているからです。この照会が支えるのは、Unit 8 の能動的なポーリングです。何も操作しないまま画面に居座る通知バナーを片付けることは、割り込み経路にはできません。ポーリングはそれを担います。

### Unit 3：決定論的なスワイプによる dismiss アクション

通知バナーをスワイプで消す driver のアクションを追加します。基準にするのは、画面上の固定座標ではなく Unit 2 が返す枠です。そうすることで、ジェスチャーは端末サイズをまたいでも成立します。

方向は、人が実際の通知バナーを消すときと同じ上方向です。スワイプは、画面の端の外ではなく、通知バナー自身の枠の上にある画面内の点で終わらせます。端の外まで引くと、SpringBoard がその drag を自分の通知シェードのジェスチャーとして奪ってしまうからです。

アクションは、2つ目のジェスチャーの基本要素を足さず、`swipe` の既存の driver 実装が持つ座標の仕組みを再利用します。その仕組みは、点をアプリ自身の原点からのオフセットとして解決します。一方、Unit 2 の枠は、SpringBoard の座標系で測ったものです。この Unit では、その枠をアプリのオフセットへどう変換するかも定めます。

Unit 2 と同じく、この Unit が支えるのも Unit 8 の能動的なポーリングだけになりました。Unit 4 の監視経路は、XCUITest から渡された要素に対して同じジェスチャーを runner の中で行います。driver との往復は挟みません。

### Unit 4：割り込み監視の経路

Unit 1 の4つめと5つめの測定が、この経路を選びました。Unit 1 の2つめの追加発見が、この Unit をこの項目の価値の担い手にしました。[BE-0399](../BE-0399-ios-system-alert-interruption-policy/BE-0399-ios-system-alert-interruption-policy-ja.md) のアラート経路に入った通知バナーは、本来通るはずのステップを落とすからです。

runner の既存の割り込み監視に、通知バナー用の分岐を足します。分岐はポリシーの内側ではなく、**ポリシーを見るより前**に置きます。判定は識別子で行います。Unit 1 は、`NotificationShortLookView` が iOS 18.6 と 26.5 で変わらないことを測定しました。一方、要素の型は文書化されていない生の値です。唯一のボタンの label は、通知ごと、ロケールごとに変わります。

分岐を `governs` の判定より前に置くのは、アラート側のどちらの結末も通知バナーには合わないからです。

- 対象になっているポリシーは、通知バナーを未宣言の割り込みとして記録し、ステップを落とします。
- 対象外のポリシーは、XCUITest が通知バナーを待ち切るまで放置します。

この分岐では、監視が通知バナー自身の枠を起点に上方向へスワイプします。割り込みを引き受けたと宣言する前に、消えたことを確認します。確認は、その宣言を誠実に保つためのものです。Unit 1 は、[BE-0399](../BE-0399-ios-system-alert-interruption-policy/BE-0399-ios-system-alert-interruption-policy-ja.md) が警告していた再入ループを再現しました。消していない通知バナーを引き受けたと宣言する監視は、常駐 runner を道連れにします。確認が取れないスワイプは、辞退に切り替えます。辞退すると、割り込みは XCUITest 自身のハンドラに返ります。そのハンドラが通知バナーを片付けることも、Unit 1 で測定済みです。

消したことは、既存の drain を通じて `AlertEvent` としてレポートに届きます。`UndeclaredInterruption` ではなく dismiss として扱います。通知バナーを同定できる宣言は、シナリオの側に存在しないからです。通知バナーはボタンを持たないので、この記録には、読み取れる形にするための専用フィールドが要ります。`AlertEvent` が持つのは `label` だけです。そのままでは、「ボタンを名指ししなかったアラート」と同じ姿で届いてしまいます。この Unit では、`AlertEvent` に省略可能な識別子を追加します。既定は今日のアラートの側に置き、実行のレポートに描画します。

**config やシナリオのスイッチは追加しません。** 提案は、`systemAlertHandling` に対して [BE-0177](../BE-0177-run-behavior-target-config/BE-0177-run-behavior-target-config-ja.md) が確立した形で、スイッチを1つ置くとしていました。Unit 1 が、その根拠を取り除きました。シナリオは通知バナーを観測できません。`expect` はアプリ自身のツリーに対して動き、そこに通知バナーが現れないことは Unit 1 で確認しました。つまり、通知バナーを消すことで壊れるシナリオは存在せず、スイッチには既知の用途がありません。用途が現れたときの置き場所は Unit 8 です。能動的なポーリングのほうが、どのステップでも時間を使う側だからです。

### Unit 5：showcase の fixture と実機検証

タップ対象の直前に `push` ステップで通知バナーを発生させる showcase シナリオを追加します（[`docs/scenarios.md`](../../docs/reference/scenario/README.md)、`simctl push`）。これにより、通知バナーの到着リクエストは、タイミング頼みではなくステップの境界に固定されます。

シナリオは、次の2つの両方をアサートします。

- タップが、そのタップ先に届くこと。
- 実行のレポートが、Unit 4 で追加した通知バナーの dismiss 識別子を含んでいること。

`simctl push` は、ペイロードがデバイスに届いた時点で返ります。通知バナーが実際に画面に表示された時点ではありません。そのため、通知バナーが一度も現れなかった実行でも、タップだけのアサートでは何も検証せずに成功してしまいます。識別子をアサートすることで、そのギャップを塞ぎます。

通知バナーを発生させること自体が、この Unit が担うアプリ側の作業です。現在の showcase アプリは、フォアグラウンドで通知バナーを表示しません。[`demos/showcase/scenarios/push.yaml`](../../demos/showcase/scenarios/push.yaml) に、その `push` がフォアグラウンドの UI を変えないと記録されています。そのためこの Unit では、通知バナーの表示に必要な `UNUserNotificationCenterDelegate` のフォアグラウンド表示も追加します。通知の許可プロンプトには、fixture 内の `handleSystemAlert` ステップで答えます。iOS では `permissions` で通知の許可を事前に付与できないためです（[`docs/scenarios.md`](../../docs/reference/scenario/README.md)）。

テスト対象のタップ先は、Unit 1 が測定した通知バナーの枠の内側に置きます。6.3 インチ端末では `{{8, 58.7}, {386, 78.7}}` です。そうすれば、重なりはタイミング頼みではなく、構成として成立します。該当する showcase のコントロールがなければ、この Unit で追加します。

Simulator を使わないゲートでは、実機の通知バナーに対するネイティブなスワイプを証明できません。そのため、この Unit は、このシナリオを起動済みの Simulator 上で実行しなければなりません。

### Unit 6：ドキュメント

[`docs/scenarios.md`](../../docs/reference/scenario/README.md) に、通知バナーの分岐を `interrupts` や `systemAlertHandling` と並べて記載します。この記載は、どの仕組みを使うべきかという [BE-0314](../BE-0314-scenario-interrupt-handlers/BE-0314-scenario-interrupt-handlers-ja.md) の既存の比較を拡張します。[`docs/ja/scenarios.md`](../../docs/reference/scenario/README.md) にも対訳を置きます。

分岐そのものと、それを `governs` の判定より前に置いたことは、[`docs/architecture.md`](../../docs/internals/architecture.md) と日本語対訳に記録します。これらのページが記述する挙動を変えるときに [BE-0113](../BE-0113-design-doc-realignment/BE-0113-design-doc-realignment-ja.md) が求めるとおりです。

Unit 4 はスイッチを追加しないので、記載すべき CLI フラグはありません。

### Unit 7：テスト

Unit 4 について、次を検証します。

- SpringBoard の通知バナーの識別子を判定し、アラートの識別子を判定しないこと。
- 通知バナー自身のボタンが、どの規則も同定できないこと。これが、通るはずのステップを落としていた条件です。
- store が、スワイプした通知バナーを、タップした label とは別に返すこと。drain した後は空になり、古い順に並び、前のシナリオが積んだ分を捨てること。
- drain のエンドポイントが、生成された経路と旧来の経路の両方で通知バナーを運ぶこと。
- driver が通知バナーを読み取り、それ以前の runner からは何も読み取らないこと。
- 通知バナーを含まない `/tap` の fold も、fold として扱われること。
- オーケストレータが通知バナーを専用の種別の `AlertEvent` に対応づけ、`UndeclaredInterruption` には決して対応づけないこと。
- 通知バナーが、割り込んだステップを落とさずに、そのステップへ記録されること。
- レポートが、manifest の往復と描画された HTML の両方で、2つの種別を区別すること。

Unit 2、3、8 が実装されたときには、次を検証します。

- ポーリングのたびに存在照会の返り値が入れ替わる fake driver。
- ステップ自身の操作より前に、ガードが通知バナーを消すこと。
- capability を持たないバックエンドでは、何も変わらないこと。

### Unit 8：割り込み監視では届かない場面のための能動的なポーリング

Unit 1 は、純粋な照会が割り込み監視を呼ばず、通知バナーも消さないことを測定しました。つまり、Bajutsu の動作のうち操作ではないものは、すべて通知バナーが画面に載ったまま走ります。ステップの `after.png` がそうです。そこに載る視覚回帰の比較もそうです。撮影範囲に通知バナーが重なれば、比較は丸ごと壊れます。Unit 4 は、ここを何も塞ぎません。

この Unit では、ガードを起動します。ガードは、[BE-0315](../BE-0315-ios-native-system-alert-handling/BE-0315-ios-native-system-alert-handling-ja.md) が SpringBoard の照会に対してすでに確立した上限付きの間隔で、Unit 2 の存在照会をポーリングします。通知バナーを見つけた時点で、Unit 3 のアクションによって消します。

config とシナリオのスイッチが必要になったときの置き場所も、この Unit です。こちらは、割り込まれたときだけでなく、どのステップでも時間を使う側だからです。その場合は、`systemAlertHandling` が確立した、config からシナリオへ重ねてフラグで上書きできる優先順位に従います（[BE-0177](../BE-0177-run-behavior-target-config/BE-0177-run-behavior-target-config-ja.md)）。

### 維持される prime directive

- **AI は判定しません。** 判定は識別子の比較であり、dismiss はスワイプです。本項目は新しい AI の経路を追加しません。
- **決定論が最優先です。** 固定の sleep はありません。監視は、通知バナーが不在であることを上限付きで再観測して、スワイプを確認します。通知バナー自身の自動消滅を待つことはありません。誰も答えないときに XCUITest がまさにそうしていることは、Unit 1 が測定しました。
- **アプリに依存しません。** 分岐は、SpringBoard 自身の識別子を手がかりにした汎用的な runner の仕組みです。アプリ固有のコードは追加しません。

## 検討した代替案

- **通知バナーを `interrupts` 経由で処理する。** [BE-0315](../BE-0315-ios-native-system-alert-handling/BE-0315-ios-native-system-alert-handling-ja.md) の動機がシステムアラートについてすでに示した前提と、同じ理由で却下します。通知バナーを描画しているのは、テスト対象のアプリの外側のプロセスです。アプリ自身のツリーに対してだけ評価される `interrupts` の条件には、判定する相手がありません。
- **スワイプではなくタップで通知バナーを消す。** 却下します。通知バナーが持つ唯一のボタンは、通知元アプリを開くためのものです。タップすると、テスト対象のシナリオから実行が離れてしまいます。副作用なく通知バナーを取り除けるのは、スワイプです。XCUITest 自身の既定ハンドラもそのボタンを押さないことは、Unit 1 で測定しました。したがってこの却下は、今日の挙動の説明ではありません。**この項目**に開かれた選択肢を1つ除く判断です。
- **ネイティブな照会で解決できない場合に備え、かつてシステムアラートが持っていた vision guard のような AI vision の fallback を追加する。** prime directive 1 のもとで却下します。[BE-0402](../BE-0402-run-alert-guard-drop-vision-fallback/BE-0402-run-alert-guard-drop-vision-fallback-ja.md) は、同じ理由で `run` のシステムアラート経路から同等の fallback をすでに取り除いています。通知バナーの存在と枠は、まさにネイティブな照会が答えるべき事実です。モデルに判定させる余地はありません。
- **スワイプで消す代わりに、通知バナーが自身のタイムアウトで自動的に消えるのを待つ。** prime directive 2（固定 sleep の禁止）のもとで却下します。この選択が何を要するかは、Unit 1 が測定しました。誰も答えないときに、XCUITest がすでにそうしているからです。割り込まれた操作1回あたり 9.18 秒で、割り込みがなければ 0.58 秒でした。persistent スタイルの通知バナーは、そもそも自動的に消えません。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 単位 1 — 通知バナーのアクセシビリティ上の見え方を iOS 18.6 と 26.5 で測定しました。結果と、
      Units 2〜4 を組み替えた 2 つの発見は、上の *詳細設計* に記録しています。
- [x] 単位 2 — 決定論的な存在照会です。新しい能力トークン `HANDLE_NOTIFICATION_BANNER` の背後に
      `Driver.notification_banner_frame()` を置きます。Unit 1 によって範囲が狭まり、支える相手は
      Unit 4 ではなく Unit 8 になりました。新しい runner ルート `/notificationBanner/query` を
      `/systemAlert/query` と同型で追加しています。Unit 4 自身のルート再利用は drain の fold だけを
      カバーしていたためです。
- [x] 単位 3 — 実測した枠を基準にしたスワイプによる決定論的な dismiss アクションです。
      `base.notification_banner_swipe_points` が枠を計算します。2 つ目のジェスチャの基本要素を足す
      代わりに、既存の `swipe` アクションを再利用します。範囲の狭まり方は単位 2 と同じです。
- [x] 単位 4 — 割り込み監視の経路。ポリシーより前で通知バナーを判定し、自身の枠を起点にスワイプし、
      割り込みを引き受ける前に消えたことを確認し、専用の種別を持つ `AlertEvent` として報告します。
      提案が求めていた config/シナリオのスイッチは含みません。Unit 1 がその根拠を取り除いた経緯は、
      上の *Unit 4* を参照してください。
- [x] 単位 5 — showcase の fixture と実機検証です。アプリ側のフォアグラウンドでの通知バナー表示として
      SwiftUI 側だけに `UNUserNotificationCenterDelegate` を追加しました。fixture 自身の launch env
      で有効・無効を切り替えるため、`push.yaml` の既存の最初のシナリオには影響しません。通知バナーの
      枠の内側にタップ先を置きました。専用の Simulator で、通知許可のフロー、デリゲートの `willPresent`
      シグナル、タップ先の画面上の位置を確認しました。位置は Unit 1 が記録した枠の内側にあることを
      実測済みです。通知バナー自身は本セッションのホストでは画面に描画されませんでした。`simctl
      push` とローカル通知の両方で `willPresent` はまさしく発火する一方、SpringBoard は何も描画しません
      でした。原因は fixture や driver のコードではなく、このホスト固有の Simulator の通知権限に
      絞り込めます（無人のセッションではクリックできないシステムダイアログを伴う設定です）。シナリオと
      アプリ側の変更はそのまま出荷します。`push.yaml` をすでに実行している CI の `actuation` ジョブ
      （`ios-e2e.yml`）が、新しい macOS ランナー上で、本物のバナーがタップを妨げず生き残らないことを
      実地に確認します。バナーの出現とタップのあいだにはステップの境界（デリゲートの `willPresent`
      シグナルを待つ `wait`）が挟まるため、この fixture では割り込み監視（Unit 4）と能動的な
      ポーリング（Unit 8）のどちらが実際にバナーを消したのかを特定できません。どちらの経路でも
      正しい結果であり、シナリオ自身のコメントもそう記しています。
- [x] 単位 6 — ドキュメント（`docs/scenarios.md`、`docs/architecture.md`、および両方の `docs/ja/`
      対訳）。単位 2、3、8 の能動的な掃除について再度拡張しました。
- [x] 単位 7 — 単位 4 が実装した範囲のテストに加え、単位 2、3、8 の分も含みます。ポーリングのたびに
      存在照会の返り値が入れ替わる fake driver を用意しました。ステップ自身の after ショットと
      `expect` フェーズのビジュアル撮影、その両方の直前でガードが通知バナーを消すことも検証します。
      capability を持たないバックエンドでは何も変わらないこと、そして Swift 側の新規ルートの
      parity/contract テストも含みます。
- [x] 単位 8 — 実行が操作によって通り抜けることのない通知バナーのための、能動的なポーリング。
      割り込み監視では届かないことを Unit 1 が測定した、壊れた `after.png` と視覚回帰の撮影が対象です。
      config/シナリオのスイッチは追加しません。Unit 4 がすでに示した「トグルに使い道がない」という
      判断と同じです。

ログ：

- 2026-09-11 — [#1975](https://github.com/bajutsu-e2e/bajutsu/pull/1975) — 専用の Simulator（iPhone 17 Pro / iOS 26.5、iPhone 16 Pro / iOS 18.6）で単位 1 を
  測定し、その結果に合わせて単位 2〜4 を書き直しました。単位 4 を実装しました。runner の割り込み
  監視が、アラートのポリシーより前に通知バナーを判定し、実測した枠を起点にスワイプで消し、割り込みを
  引き受ける前に消えたことを確認し、`notificationBanner` 種別を持つ `AlertEvent` として報告します。
  これにより、単位 1 が測定した欠陥を取り除きました。`systemAlertHandling` が有効な実行に通知バナーが
  届くと、未宣言の割り込みとして記録され、実行が期待したボタンの位置に通知本文を並べたまま、本来通る
  はずのステップが落ちていました。
- 2026-09-16 — [#2015](https://github.com/bajutsu-e2e/bajutsu/pull/2015) — 単位 2、3、5、8 を実装し、この項目を完了しました。新しい能力トークン
  `HANDLE_NOTIFICATION_BANNER` と `Driver.notification_banner_frame()`（新しい runner ルート
  `/notificationBanner/query`）が、操作の合間に通知バナーの枠を報告します。
  `base.notification_banner_swipe_points` が、その枠を `swipe` がすでに行うスワイプへ変換します。
  ステップループはこれを 1 ステップにつき 1 回、`systemAlertHandling` 自身が解決した `pollInterval`
  でレート制限しながら、`after.png` の撮影の直前と `expect` フェーズのビジュアル撮影の直前に呼びます。
  Unit 1 が測定した、割り込み監視だけでは届かない壊れたスクリーンショットです。Unit 4 の判断と同じく
  config/シナリオのスイッチはありません。showcase の fixture（`push.yaml`）には、新しい
  SwiftUI 専用の `UNUserNotificationCenterDelegate`（fixture 自身の launch env で切り替えるため、
  同じファイルの既存の最初のシナリオには影響しません）で本物のフォアグラウンド通知バナーを発生させ、
  通知バナーの実測した枠の内側にタップ先を置いた専用のフラット画面
  （`SHOWCASE_NOTIFICATION_BANNER`）を使う 2 つ目のシナリオを追加しました。専用の Simulator での
  実機検証では、許可のフロー、デリゲートのタイミングシグナル、タップ先の画面上の位置を確認しました。
  通知バナー自身の描画は本セッションのホストでは現れず、実際の push とローカル通知の両方で確認した
  とおり、ローカルの Simulator の通知権限のギャップに切り分けられます。本物のバナーがタップを妨げず
  生き残らないことの実地確認は、そのため CI の `actuation` ジョブに委ねます。バナーの出現とタップの
  あいだにステップの境界が挟まるため、この fixture は割り込み監視と能動的なポーリングのどちらが
  実際に消したのかを特定できません。スワイプ自身は、割り込み監視自身の 20 ポイントのスワイプに満たない
  距離しか進めない描画途中の枠には手を出しません。下方向への反転はその極端な一例にすぎません。
  ジェスチャの直前にも存在を再確認します（2 回の読み取りのあいだにバナーが自動的に消えることが
  あるためです）。返す前にはバナーが消えたことを上限付きで再確認します。割り込み監視自身が確認して
  から引き受けるという流儀と同じです。

## 参考

- [BE-0314](../BE-0314-scenario-interrupt-handlers/BE-0314-scenario-interrupt-handlers-ja.md) —
  `interrupts` フィールドと、その in-tree の条件がシステム側のオーバーレイに届かない理由。
- [BE-0315](../BE-0315-ios-native-system-alert-handling/BE-0315-ios-native-system-alert-handling-ja.md) —
  本提案が、アラートではなく通知バナー向けに再利用する、ネイティブな存在照会とリアクティブガードの形。
- [BE-0399](../BE-0399-ios-system-alert-interruption-policy/BE-0399-ios-system-alert-interruption-policy-ja.md) —
  interruption monitor とその順序。Unit 4 がこれを再利用できるかどうかは、Unit 1 が通知バナーに
  ついて測定して初めて決まります。
- [BE-0406](../BE-0406-system-alert-declared-prompts/BE-0406-system-alert-declared-prompts-ja.md) —
  プロンプトごとの宣言。通知バナーには宣言すべき別々のプロンプトがないため、本項目の単一の config
  スイッチはこれより単純です。
- [BE-0177](../BE-0177-run-behavior-target-config/BE-0177-run-behavior-target-config-ja.md) —
  Unit 4 のスイッチが従う、config からシナリオへ、フラグで上書きできる優先順位。
- [`docs/scenarios.md`](../../docs/reference/scenario/README.md) — Unit 3 が座標計算を再利用する既存の `swipe`
  ステップと、Unit 5 の fixture が通知バナーを決定論的に発生させるために使う `push` ステップ。
- Apple、[`XCTestCase.addUIInterruptionMonitor(withDescription:handler:)`](https://developer.apple.com/documentation/xctest/xctestcase/adduiinterruptionmonitor(withdescription:handler:)) —
  Unit 4 の interruption 経路が再利用することになる monitor。[BE-0314](../BE-0314-scenario-interrupt-handlers/BE-0314-scenario-interrupt-handlers-ja.md) と [BE-0399](../BE-0399-ios-system-alert-interruption-policy/BE-0399-ios-system-alert-interruption-policy-ja.md) も同じ先行事例として
  引用しています。
