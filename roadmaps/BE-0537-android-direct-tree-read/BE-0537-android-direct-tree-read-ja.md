[English](BE-0537-android-direct-tree-read.md) · **日本語**

# BE-0537 — 常駐サーバーでの Android 要素ツリーの直接走査

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0537](BE-0537-android-direct-tree-read-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0537") |
| 実装 PR | [#2709](https://github.com/bajutsu-e2e/bajutsu/pull/2709), [#2739](https://github.com/bajutsu-e2e/bajutsu/pull/2739), [#2767](https://github.com/bajutsu-e2e/bajutsu/pull/2767)（単位 1、ツール）、[#2825](https://github.com/bajutsu-e2e/bajutsu/pull/2825)（単位 1、4〜7） |
| トピック | プラットフォーム対応 |
| 関連 | [BE-0114](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite-ja.md), [BE-0245](../BE-0245-adb-resident-uiautomator-server/BE-0245-adb-resident-uiautomator-server-ja.md), [BE-0332](../BE-0332-read-lag-barrier/BE-0332-read-lag-barrier-ja.md), [BE-0355](../BE-0355-native-z-position/BE-0355-native-z-position-ja.md), [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md), [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) |
<!-- /BE-METADATA -->

## はじめに

この項目は、Android の常駐サーバーが要素ツリーを読む方法を置き換えます。現在のサーバーは `UiDevice.dumpWindowHierarchy` を呼んでいます。この呼び出しは、アクセシビリティイベントの流れが静まるのを待ってから、ツリーを XML に書き出します。新しい読み取りは `AccessibilityNodeInfo` を直接たどります。アイドル待ちを省きつつ、同じ XML を書き出します。対象は、ツリーを返す2つの読み取りです。1つは `GET /source` です。もう1つは、ジェスチャーのあとに `POST /act` が返すツリーです。形式は変わらないので、ドライバーの XML パーサーは変わりません。

直接の読み取りは、すでにロードマップ上にあります。Android の端末側実行器である [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) の作業単位の1つです。ただし [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) は、[BE-0409](../BE-0409-step-latency-ios-device-executor/BE-0409-step-latency-ios-device-executor-ja.md) の iOS 実行器が完成するまで着手できません。この項目は、直接の読み取りをその順番待ちから切り出して先に進めます。いま動いているリクエストと応答の経路に、直接の読み取りを入れます。[BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) は、計測済みで出荷済みの読み取りを土台にできます。

この項目には既知のリスクが1つあり、設計全体がそのリスクに合わせて組まれています。以前の変更で、確認のための2回目のダンプがアクセシビリティイベントを流し続けていることがわかりました。読み取り遅延バリアは、このイベントの流れに依存しています。そこで、リスクのある2つの単位の最後に計測による関門を設け、関門を通るまで後続の単位を始めません。

## 動機

常駐サーバー（[BE-0245](../BE-0245-adb-resident-uiautomator-server/BE-0245-adb-resident-uiautomator-server-ja.md)）は、`GET /source` に3つの段階で応えます。どの段階でも待ちが起こりえます。

| 段階 | 処理 | 待つ対象 |
|---|---|---|
| アイドル | 読み取りの前に `waitForIdle` を呼ぶ | アクセシビリティイベントの静まり |
| マーク | `since` があれば、ジェスチャーより新しいイベントを待つ（[BE-0332](../BE-0332-read-lag-barrier/BE-0332-read-lag-barrier-ja.md)） | 次のアクセシビリティイベント |
| セトル | 2回のダンプが一致するまでツリーをダンプする | 各ダンプと、その内部の2回のアイドル待ち |

セトルの段階だけでも、ツリーを少なくとも2回読みます。サーバーのコメントによると、`dumpWindowHierarchy` は内部でアイドル待ちを2回実行します。この待ちには引数が届きません。サーバーは、プロセス全体に効く `Configurator` の設定で上限をかけています。イベントを出し続ける画面では、すべてのアイドル待ちが上限まで続きます。上限を入れる前は、10 Hz のストップウォッチ画面で1回の読み取りに120.9秒かかっていました。

画面が落ち着いたかどうかは、すでに Python 側のドライバーが判断しています。adb ドライバーの `_settle` は、すべての要素の識別子と位置が変わらなくなるまでポーリングします（[BE-0351](../BE-0351-adb-settle-proven-key/BE-0351-adb-settle-proven-key-ja.md)）。サーバー側のセトルも、同じ目的でダンプを比べています。アイドル待ちは、この2つの明示的な判断の上に、3つ目の暗黙の判断を重ねています。3つ目の判断は、読み取りのたびに時間を使います。シナリオから見える条件も持ちません。

`dumpWindowHierarchy` の内部のツリー走査にも、速くする余地があります。Android 13 は、各ノードの `getChild` メソッドにプリフェッチのフラグを加えました。フラグは Application Programming Interface（API）レベル33以降で使えます。フラグを付けると、1回の binder 呼び出しで部分木のノードが深さ優先の順にまとめて返ってきます。1回で返るのは最大50個（`MAX_NUMBER_OF_PREFETCHED_NODES`）です。付けなければ、少数のノードを読むたびに binder 呼び出しが1回発生します。`dumpWindowHierarchy` は、このフラグを渡していません。

各段階が読み取り時間のどれだけを占めるかは、まだ誰も計測していません。[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md) は HTTP の呼び出し全体を計測しました。サーバーは段階ごとの経過時間をログに出していますが、そのログを集めた人はいません。この項目の最初の作業単位がそれを集めます。その報告が出るまで、見込みの効果は仮説にとどまります。

成果は2つの観点で確かめられます。1つ目は、ショーケースのシナリオとアニメーションのある画面で、`GET /source` の中央値が下がることです。2つ目は、`scroll` ステップの中央値が変わらないことです。読み取りマークが止まれば `scroll` ステップは遅くなるので、2つ目の観点がバリアの健全さを確かめます。

## 詳細設計

作業は7つの単位に分かれます。単位4と単位5は、それぞれ関門で終わります。関門のあとの単位は、関門を通るまで始めません。

### 1. 段階ごとの基準値

サーバーが `GET /source` の段階ごとに出している経過時間のログを集めます。ショーケースの `controls.yaml` と、アニメーションが動き続ける画面を1つ使います。段階ごとの中央値を記録します。変種を1つ加えます。`Configurator` のアイドル待ちの上限を0にして、`dumpWindowHierarchy` はそのまま使う変種です。この変種で、待ちのコストと走査のコストを切り分けます。

計測の方法は、この項目と同時に提案するステップ所要時間のベンチマークを使います。ベンチマークがまだないうちも、変更の前後で3回ずつ実行してログを見れば、この単位に限って大まかな見当はつきます。単位4と単位5の関門にはベンチマークの信頼区間が要るので、関門はベンチマークの完成を待ちます。

### 2. 同じ XML を書く走査

常駐サーバーにツリーの書き出し処理を加えます。書き出し処理は、`dumpWindowHierarchy` と同じ順に `UiAutomation.getWindows()` をたどります。各ノードについて、ダンプが書くのと同じ名前で同じ属性を書きます。`nativeZ` の読み取り（[BE-0355](../BE-0355-native-z-position/BE-0355-native-z-position-ja.md)）の走査は、そのままでは使えません。この走査はアクティブなウィンドウだけを起点にし、境界も画面の端でしか切り詰めないからです。書き出し処理はすべてのウィンドウをたどり、ダンプと同じ境界の切り詰めを再現します。`nativeZ` の走査は、あとからこの書き出し処理を再利用できます。`read=traverse` というリクエストのパラメーターで新しい書き出し処理を選びます。パラメーターがなければ、サーバーは現在と同じ方法で読みます。パラメーターは、2つの経路のツリー読み取りをすべて切り替えます。1つは `GET /source` です。もう1つは `POST /act` で、その境界の読み取りと返すツリー（[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md) の作業単位19）は同じダンプを使っています。ドライバー側では、常駐サーバーのクライアントが、オプトインの設定があるときだけ `read=traverse` を送ります。設定には、ベンチマークの変種から指定できる環境変数などを使います。単位6までは、ドライバー側でほかに変わるものはありません。

切り替えは、同等性のテストで守ります。テストは、ショーケースアプリの固定の画面を2つの方法で読みます。両方の本文を `narrowed_root` でアプリのウィンドウに絞り込み、ステータスバーの時計の差を除きます。そのうえで、ドライバーと同じく `_elements_from_nodes` で要素の一覧を作り、2つの一覧が一致することを確かめます。サーバーのコードは Android の E2E ジョブでしかビルドされないので、テストもそのジョブで動かします。同じジョブで、`read=traverse` の経路に対してドライバーの適合性テスト（[BE-0114](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite-ja.md)）も実行します。

### 3. プリフェッチとキャッシュの扱い

API レベル33以降では、書き出し処理は `getChild` と `AccessibilityWindowInfo.getRoot` に次の2つのフラグを渡します。

| フラグ | 役割 |
|---|---|
| `FLAG_PREFETCH_DESCENDANTS_DEPTH_FIRST` | 部分木のノードを1回の binder 呼び出しで最大50個返させる |
| `FLAG_PREFETCH_UNINTERRUPTIBLE` | 次の `getChild` が実行中のプリフェッチを打ち切らないようにする |

API レベル34以降では、セトルが再読み取りの前ごとに `clearAccessibilityCache()` でノードのキャッシュを消しています（[BE-0490](../BE-0490-adb-accessibility-cache-drop/BE-0490-adb-accessibility-cache-drop-ja.md)）。書き出し処理はこの関数を再利用し、最初の読み取りの前にも1回消します。こうして API レベル34以降では、直前の変更より古いノードを返す読み取りをなくします。API レベル34未満では、現在のダンプと同じく、この関数は何もしません。API レベル33未満では、書き出し処理はフラグなしの `getChild` でたどります。Android の E2E ジョブは、現在は API レベル34だけで動いています。この単位で、33未満のレベルを1つと33を加えます。これで、単位2の同等性のテストが書き出し処理のすべての分岐を通ります。

### 4. 読み取りマークの関門

[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md) では、以前にセトル段階の2回目の確認用ダンプを省いたことがあります。そのとき読み取りマークが止まりました。バリアは毎回の待ちで予算を使い切りました。エミュレーター上の `scroll` ステップは、約6秒から7.5〜10秒に延びました。[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md) は、マークを動かし続けられる軽いプラットフォームの呼び出しを見つけられませんでした。

直接の走査は、サーバーがアクセシビリティサービスに求める内容を変えます。そのため、イベントの流れも同じように変わる可能性を否定できません。`read=traverse` を使って、その `scroll` の計測をやり直します。方法は単位1と同じです。基準値は、同じ交互実行のベンチマークの中で `read=dump` の変種として測ります。2つの変種のステップ中央値の信頼区間が重なれば、関門を通ったとみなします。通らなければ、この項目はここで止まり、わかったことを記録します。デフォルトの読み取りは `dumpWindowHierarchy` のまま残します。

### 5. アイドル待ちを外す関門

`read=traverse` のとき、`GET /source` と `POST /act` の処理がセトルの前に呼ぶ `awaitIdle` を省きます。セトルの2回の読み取りのあいだにあるアイドル待ちは残すので、セトルの規則は変わりません。マークのバリアとセトルの比較は残します。どちらも、外から観察できる明示的な条件待ちです。単位4の関門をやり直し、単位1のアニメーション画面も計測し直します。判定の基準は単位4と同じです。

読み取りマークを動かし続けているのが、実はアイドル待ちである可能性もあります。その場合に失敗するのは単位5です。単位5の関門が、その状態のまま出荷されることを防ぎます。

### 6. デフォルトの切り替えとフォールバック

2つの関門を通ったら、`read=traverse` をデフォルトにします。`read=dump` は、比較の基準とメンテナ向けのフォールバックとして1リリースの間残します。切り替えは単位2の環境変数だけです。ダンプの経路は後続の変更で削除するので、`targets.<name>` の利用者向けの設定にはしません。その変更では、不要になる `Configurator` の上限も外します。

### 7. ドキュメントと相互リンク

`docs/architecture.md` の Android の節と、`docs/ja/` のミラーを更新します。節には、出荷される読み取りの方法を書きます。計測した段階ごとの中央値は、この項目の進捗ログに記録します。`roadmap-id` ワークフローがこの項目の ID を割り当てたあと、[BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) の最初の作業単位のうち、直接の走査の部分を「この項目で実現済み」と記します。XML の往復をなくす部分は [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) に残ります。[BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) と [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md) へは、相互の「関連」リンクを加えます。

### この項目で扱わないもの

**セトルの判定規則は変えません。** イベント駆動のセトルへの移行は [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) が受け持ちます。セトルの2回の読み取りのあいだのアイドル待ちも、その移行までは残します。この項目は「2回の読み取りが一致したら落ち着いた」という規則を保ちます。比べる対象が、2回のダンプから2回の走査に替わるだけです。

**通信の形式は変えません。** 本文は XML のままなので、`parse_hierarchy` も変わりません。ドライバーと端末のあいだの新しい形式は、[BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol-ja.md) が受け持ちます。

**スクリーンショットと入力は変えません。** どちらも現在の経路のままです。

**文字入力とピッカーの待ちは変えません。** これらのアイドル待ちは、入力のフォーカスとピッカーの行を守るためのものです。文字入力はツリーを返さないので、切り替える対象がありません。ピッカーの応答はツリーを返します。実行中のすべての本文を1つの書き出し処理から出すため、このツリーは `read=traverse` に従います。ピッカー自身の bounds の読み取りは、ダンプのままです。

## 検討した代替案

**[BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) を待つ。** 採りません。[BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) は、[BE-0409](../BE-0409-step-latency-ios-device-executor/BE-0409-step-latency-ios-device-executor-ja.md) が完成するまで着手できません。直接の読み取りは単独で成り立ち、[BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) 自身も独立した作業単位として挙げています。いま入れれば、効果を早く届けられます。より大きな実行器がこの読み取りを使い始める前に、読み取りマークのリスクも確かめられます。

**アイドル待ちの上限を0にして、`dumpWindowHierarchy` を使い続ける。** 最終形としては採りません。この案は待ちを消しますが、フラグなしの走査は残ります。[BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) に同じ作業も残ります。ただし、2つのコストを切り分けられるので、単位1ではこの案も計測します。

**XML ではなく JSON を出力する。** この項目では採りません。新しい形式には、ドライバー側の新しいパーサーが要ります。2つのパーサーを揃え続ける手間も生まれます。ドライバーと端末のあいだの形式は [BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol-ja.md) が受け持ちます。

## 進捗

> 作業が進むたびに更新してください。チェックリストは「詳細設計」の MECE な作業分解（作業単位ごとに1項目）に対応し、ログには変更内容と時期を（古い順に）PR へのリンク付きで記録します。

- [x] 単位 1：アイドル待ちの上限を0にする変種を含む、段階ごとの基準値
- [x] 単位 2：2つの経路での走査の書き出し処理、ドライバー側のオプトイン、同等性のテスト
- [x] 単位 3：API レベル33以降のプリフェッチのフラグ、キャッシュの消去、追加の API レベル
- [x] 単位 4：`scroll` ステップでの読み取りマークの関門
- [x] ~~単位 5：走査の経路でアイドル待ちを外すことと、同じ関門~~
  - 計測したうえで、2026年12月7日のメンテナーの判断により取り込まなかった。ステップ中央値の区間が重なったため、ルール上の関門は合格だった。ただし同じ計測で、ツリーの読み取りは短くならず、一部の `wait` ステップは遅くなった
- [x] ~~単位 6：デフォルトの切り替えと、1リリースの間残す `read=dump`~~
  - 同じ判断で実施しなかった。2つの関門を通れば切り替えるという設計からは外れる。走査はノイズを超える読み取り時間の短縮を示さず、切り替えても「動機」の節が挙げる結果は得られない。デフォルトはプラットフォームのダンプのままで、`read=traverse` はオプトインのまま残す
- [x] 単位 7：`docs/architecture.md` とそのミラー、[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md) と [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) への相互リンク
  - この単位の指示のうち1つは実施していない。指示は、[BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) の最初の作業単位のうち走査の部分を、この項目で達成済みにすることを求めている。単位 6 の切り替えがないため、走査は主たる読み取りではない。走査の部分は未完了のまま残し、[BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) にその旨を書き添えた

ログは次のとおりです。

[#2709](https://github.com/bajutsu-e2e/bajutsu/pull/2709) — 単位 2。常駐サーバーに走査の書き出し処理を加えました。`GET /source` と `POST /act` で、リクエストごとに
`read=traverse` で選びます（ピッカーの経路はダンプのままです）。ドライバーは `BAJUTSU_ADB_TREE_READ=traverse` を
設定したときだけ、このパラメーターを送ります。端末上のテストは、固定した2つの画面を両方の方法で読み、
ノードの属性、要素、ウィンドウの順序がすべて等しいことを求めます。このテストで、プラットフォームのダンプが
すべてのウィンドウのルートを `index` 0 で書くという差を見つけ、直しました。適合性テストの Make ターゲットは、
走査の経路でもう一度実行するようにしました。この手順は、まだ新しいエミュレーターでは実行していません。

[#2739](https://github.com/bajutsu-e2e/bajutsu/pull/2739) — 単位 3。API レベル33以降では、走査が `getChild` と各ウィンドウの `getRoot` に
2つのプリフェッチのフラグを渡します。それより下では、フラグを渡さない `getChild` で歩きます。
この経路では、読み取りのたびに、その直前でノードキャッシュを消します。消す処理はセトルと同じ関数です。セトル自身の再読み取り前の消去は、ここでは重複します。
API レベル34未満では何もしません。`conformance (adb)` ジョブは API レベル34、33、32で動かします。
これで `read=traverse` での再実行が、書き出し処理の各分岐に届きます。書き出し処理は
Android の end-to-end ジョブでしかビルドされないため、そのジョブの最初の実行が最初のビルドです。

[#2767](https://github.com/bajutsu-e2e/bajutsu/pull/2767) — 単位 1、ツールのみ。サーバーが `idle=0` を受け付け、読み取りのアイドル待ちをすべて0にして `dumpWindowHierarchy` はそのまま使います。ドライバーは `BAJUTSU_ADB_IDLE_WAIT=0` のときにこれを送ります。`scripts/resident_laps.py` は、logcat のダンプから段階ごとの lap を集計します。当時は計測できませんでした。ホストの負荷平均が200近くあり、借りたエミュレーター2台とも `system_server` が落ちたためです。3つの変種（デフォルト、`idle=0`、`read=traverse`）を負荷の低いマシンで計測するまで、チェックは外したままにしていました。

[#2825](https://github.com/bajutsu-e2e/bajutsu/pull/2825) — 単位 1、4〜7。Android 14 の Pixel 8 エミュレーターで計測しました。計測の条件、レポート、再実行のスクリプトは [`misc/`](misc/README.md) にあります。

単位 1 では、読み取りの手前のアイドル待ちは1〜2ミリ秒でした。プラットフォームのダンプ内部の待ちは、`POST /act` が返すツリーに約400ミリ秒をかけていました。読み取り段階の中央値は、`controls.yaml` ではダンプが69ミリ秒、走査が150ミリ秒でした。動き続ける画面では、ダンプが324ミリ秒、走査が288ミリ秒でした。変種ごとに3回の実行なので、信頼区間ではなく粗い目安です。

単位 4 の関門は通りました。`scroll` の中央値は、ダンプで5.530秒、走査で5.241秒でした。区間は重なり、比では走査がわずかに速い結果でした。

単位 5 の関門は、区間が重なったため、2つの画面とも合格でした。`GET /source` にかかる時間は、どのステップでも減りませんでした。`controls.yaml` の最初の2ステップでは増えました。動き続ける画面の最後の `wait` は、中央値が1.1秒から3.5秒になりました。

単位 6 は、切り替えずに閉じました。`docs/architecture.md` とそのミラーは、オプトインの読み取りを説明するようにしました。[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md) と [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) からこの項目へのリンクを加えました。走査は主たる読み取りになりませんでした。そのため [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) の最初の作業単位のうち走査の部分は、そちらで未完了のまま残します。

## 参考

- [BE-0245](../BE-0245-adb-resident-uiautomator-server/BE-0245-adb-resident-uiautomator-server-ja.md)：この項目が変更する、常駐 UI Automator サーバー
- [BE-0332](../BE-0332-read-lag-barrier/BE-0332-read-lag-barrier-ja.md)：読み取り遅延バリアと、その読み取りマーク
- [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md)：読み取りマークが止まった計測を記録した、作業単位17
- [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md)：直接の読み取りを作業単位の1つとして挙げる、端末側実行器
- Android の API リファレンスの、`getChild(int, int)` とプリフェッチのフラグと `clearCache()` の項
