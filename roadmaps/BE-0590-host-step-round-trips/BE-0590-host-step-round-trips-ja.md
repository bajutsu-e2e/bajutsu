[English](BE-0590-host-step-round-trips.md) · **日本語**

# BE-0590 — ホストモードの iOS ステップで往復と同期的な証跡処理を減らす

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0590](BE-0590-host-step-round-trips-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装中** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0590%22) |
| 実装 PR | [#3277](https://github.com/bajutsu-e2e/bajutsu/pull/3277)（単位 1 の計測コード） |
| トピック | プラットフォーム対応 |
| 関連 | [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md), [BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol.md), [BE-0409](../BE-0409-step-latency-ios-device-executor/BE-0409-step-latency-ios-device-executor.md), [BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md), [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md) |
<!-- /BE-METADATA -->

## はじめに

`stepExecution: host` では、iOS バックエンドはステップの大半を2種類のデバイス読み取りに使います。読み取りは、スクリーンショットと要素ツリーです。周りの証跡処理にも時間を使います。この項目は、各読み取りの費用を測り、[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) の後に残る削減策を順位付けして、計測が裏付けたものを実装します。対象は `stepExecution: host` に限ります。[BE-0409](../BE-0409-step-latency-ios-device-executor/BE-0409-step-latency-ios-device-executor.md) のデバイス側エグゼキューターには手を付けません。

## 動機

ショーケースのスイートをトレース付きで実行しました。環境は iPhone 17 Pro Simulator と iOS 27.3 で、66 ステップです。`--trace-driver` は、シナリオごとに1つの `driver_trace.json` を書きます。ランナーチャネルの合計は次のとおりです。

| 呼び出し | 回数 | 合計 | 平均 |
|---|---|---|---|
| `GET /screenshot` | 143 | 13.0 秒 | 91 ミリ秒 |
| `GET /elements`（`resolveAlerts` の有無を問わない） | 134 | 20.2 秒 | 150 ミリ秒 |
| `POST /notificationBanner/query` | 32 | 0.63 秒 | 20 ミリ秒 |
| `POST /interruptionPolicy/drain` | 38 | 0.02 秒 | 1 ミリ秒 |

`GET /elements` の合計には、各シナリオの最初の読み取り（1.8 秒）が含まれます。この分はシナリオ切り替えの項目の守備範囲です。ステップ自身のツリー読み取りは、tap、assert、back で 35〜50 ミリ秒、wait と scroll のポーリングで 46〜83 ミリ秒です。ホストは1ステップあたり平均 2.17 回スクリーンショットを撮ります。wait と assert のステップは平均 0.23 秒と 0.22 秒で、そのほぼ全部がこの2つの読み取りです。あるステップの終わりから次のステップの始まりまでの間隔は、wait と assert の後で 0.10〜0.12 秒、tap の後で 0.18〜0.27 秒、1回の実行で 8〜10 秒になります。トレースしたステップの区間では、ランナー呼び出しの外に残る時間が 12 ミリ秒未満です。したがって間隔の正体は、ステップ後の証跡処理、つまり `after.png` の撮影、ステップ後のツリー読み取り、証跡の書き込みです。

[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) はすでに大きな削減を済ませています。前のステップの `after.png` を次の `before.png` に再利用します。drain は `/tap` に畳み込み済みです。接続を維持し、ハンドル解決の読み取りでは `/zorder` を省きます。同項目が決定により閉じた単位は、ここでも閉じたままです。該当するのは、単位 8（Safari 以外への座標 tap）、単位 14 の再利用上限の半分、単位 15、17、20、24 です。同項目の単位 2 は、`elements.json` の書き込みを 0.36 ミリ秒と測って移さないと決めました。同項目は、XCUITest のランナーが処理中の呼び出しの途中で2つ目を受けられないことも記録しています。このためスクリーンショットは、ツリー読み取りに重ねられません。

トレースには、まだ説明のない3つの点があります。それぞれが、削減策を作る価値を決めます。

- ステップのスクリーンショットは 91 ミリ秒だが、ピクセルの取得、PNG のエンコード、バイト列の転送の内訳はわからない。内訳がわかって初めて、エンコードを重要経路から外す価値を判断できる。
- `GET /zorder` はアプリ本体への直接の要求なので、ドライバートレースに transport 記録が残らない。証跡のツリー読み取りに掛かる費用は未計測である。
- `POST /tap` は平均 172 ミリ秒である。アプリ内 tap モードでは、tap ステップが actuation 記録の 0.217 秒後に終わる。[BE-0409](../BE-0409-step-latency-ios-device-executor/BE-0409-step-latency-ios-device-executor.md) 自身の計測では中央値が 107 ミリ秒だった。tap 1回あたり 80〜110 ミリ秒の差には、担当する項目がない。

## 詳細設計

単位 1 を最初に置きます。3つの推測を数値に変えるからです。以降の単位は、すべて単位 1 の結果で着手を判断します。計測した削減がステップの 2 パーセント未満なら、その単位はコードを書かず、決定として記録して閉じます。[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) が `elements.json` の単位でそうしたのと同じです。どの単位も、シナリオの YAML、`Driver` プロトコル、条件待ちが何をポーリングするかを変えません。撮影の時点は「ステップの後」のまま動かしません。

### 単位 1：説明のない費用を見えるようにする

上の3つの費用を、既存のドライバートレース（[BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md)）に記録します。`--trace-driver` を付けない実行は変えません。

1. アプリ内の `/zorder` レスポンダーの呼び出しを包み、transport 記録として現れるようにする。
2. ランナー自身の区間の所要時間を、`GET /screenshot` と `POST /tap` の返答のヘッダーに載せる。本文は変えない。スクリーンショットの区間は、ピクセル取得、PNG エンコード、`app.state` である。tap の区間は、解決、タッチマーカーの描画、合成である。トレースは、これを呼び出しの隣に保存する。
3. 実行ループ自身の証跡処理を、ステップごとに計測する。対象は、PNG ファイルの書き込み、`elements.json` のマスクと書き込み、ステップの連鎖ハッシュである。

この単位は、ショーケースのスイートを1回実行し、結果の表をこの項目の進捗ログに書きます。その表が単位 2〜6 の着手を決めます。

### 単位 2：撮影時のアプリのフレームの無効化をやめる

[`XcuitestElementProvider.swift`](../../BajutsuKit/Runner/Sources/XcuitestElementProvider.swift) の `screenshot()` は、撮影のたびにキャッシュしたアプリのフレームを消し、`app.state` とフレームをもう一度読みます。どちらもプロセス間の往復です。`app.state` の読み取りは、撮影元の選択も決めます。前面にないアプリは画面から撮影します（[BE-0447](../BE-0447-install-app-step/BE-0447-install-app-step.md) が `AppNotInFront` の失敗でこれに頼ります）。無効化は、`/orientation` を呼ばずに自分で回転するアプリのために入れたものです（[BE-0585](../BE-0585-simulator-orientation-step/BE-0585-simulator-orientation-step.md) が切り抜きを直した経緯があります）。

この単位は、撮影ごとの `app.state` の読み取りを残します。撮影元の選択に、新しい値が必要だからです。回転の保証も残し、落とすのはウィンドウのフレームの繰り返しの読み取りだけです。ランナーがフレームを読むのは、キャッシュが古くなりうるときだけにします。具体的には、アプリを回転させうるステップ（tap、type、back、launch）の後、割り込みの後、直前の撮影のビットマップの形がキャッシュしたフレームと食い違うときです。変化のない画面をポーリングする wait や assert は、フレームを読みません。アプリが前面から外れても、トリガーは要りません。`app.state` を撮影のたびに読むので、その撮影は画面からの撮影に切り替わります。

削減量はフレームの読み取りだけで、単位 1 がその時間を示します。ステップの 2 パーセント未満なら、この単位は決定として閉じます。

### 単位 3：PNG のエンコードをメインスレッドから外す

現状の `GET /screenshot` は、ピクセルの取得とエンコードの間、ランナーのメインスレッドを占有し、ホストは両方を待ってから次の呼び出しを送ります。この単位は返答を2つに分けます。

1. `GET /screenshot?deferred=1` は、メインスレッドでピクセルを取得する。ビットマップはバックグラウンドのキューへ渡してエンコードさせ、撮影 ID をすぐに返す。
2. `GET /screenshot/<id>` は、エンコード済みのバイト列をメモリから返す。XCUITest には触れないので、メインスレッドの直列化の外で応答できる。[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) の単位 2 が重ねられなかった再入不可の制約を、これで避ける。
3. XCUITest ドライバーは `base.BackgroundScreenshotProvider` を宣言する。その join が、バイト列を取得し、実行ループが予約したパスへ書き込む。既存の `finally` が、ステップが戻る前に join を待つ。シナリオの境界で待たされることはなく、書き込み前のファイルをレポートが読むこともない。

この単位は、[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) の単位 2 が作った仕組みの中に入ります。実行ループの遅延経路は1本のままなので、シャッター順序の保証と [BE-0131](../BE-0131-run-artifact-permissions/BE-0131-run-artifact-permissions.md) の所有者限定の書き込み規約は、1か所で守れます。XCUITest は現在このプロトコルを宣言していません。その理由を、`?deferred=1` が取り除きます。

撮影の時点は動きません。ピクセルは今と同じくステップの後に取ります。ランナーが保持するエンコード済みの撮影は少数に限り、取得されたとき、またはリースが終わったときに捨てます。この単位を作るのは、単位 1 が、エンコードと転送の割合が無視できないと示したときだけです。見積もりは、状態を変えるステップ1回あたり 20〜60 ミリ秒です。ビジュアルアサーションの画像のように、ホストが同期で求める撮影は、従来の要求のままにします。

スクリーンショットとツリーを1回の要求で返す案は、下の代替案で退けています。

### 単位 4：`nativeZ` をターゲットのキーで制御する

iOS ドライバーは、公開の `query()` のたびに `/zorder` を要求します。レスポンダーは、実行がデフォルトで割り当てます（[`pool.py`](../../bajutsu/common/runner/pool.py)）。実行経路には、`nativeZ` から何かを決めるコードがありません。セレクターの解決は意図して除外し、ゴールデン比較は診断用のフィールドとして落とします。読むのは `elements.json` の証跡と serve の要素インスペクターだけです。つまり、誰も調べない実行でも、証跡のツリー読み取りごとにこの費用を払っています。

[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) の単位 10 は、証跡が使うため、公開のクエリ経路では要求を残しました。この単位が問うのは、読み取りを誰が有効にするかという、より狭い点です。

答えは、Android にすでにあるターゲットのキーです。[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) の単位 18 が、別名 `nativeZ`、デフォルト値 `false` の `driver.nativeZ` を足しました。iOS の読み取りも同じキーに従うので、証跡の1つのフィールドは、両バックエンドで1つの名前と1つの条件を持ちます。

キーが条件のすべてです。未設定の `run` は `/zorder` を要求しません。`elements.json` のフィールドは、証跡のポリシーが何を残すかにかかわらず `None` のままです。これは、レスポンダーが使えないときに今も取る値です。serve と record のセッションは、そのリースに限って同じキーを有効にします。これで `elements.json` の証跡から、フィールドを生んだ規則がわかります。

[BE-0355](../BE-0355-native-z-position/BE-0355-native-z-position.md) のレスポンダーの割り当ては残すので、キーを有効にしたリースは要求に答えられます。[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) の単位 10 に対してこの単位が足すのは、呼び出し経路ではなくターゲットのキーで決めることです。削減量は変更の前に単位 1 で測ります。上限は、トレースした実行の公開クエリ 49 回に対して、1回あたり 5〜30 ミリ秒です。

### 単位 5：フォーカス済みなら type ステップの tap を省く

トレースにあった type ステップは1つだけで、フォーカス用の `POST /tap` に 231 ミリ秒、`POST /type` に 502 ミリ秒を使いました。public と inApp の tap モードでは、フォーカス用の tap がキーボードのアニメーションを待つ場合があります。3回の実行では約 0.5 秒で、`hid` では約 0.07 秒でした。この単位はまず、待ちがキーボードによるものかを、単位 1 の区間計測で確かめます。そうであれば、ドライバーは対象がすでにキーボードフォーカスを持つかをランナーに尋ねます（セレクターを解決したのと同じスナップショットの `hasKeyboardFocus` 属性）。持っていれば `POST /type` だけを送ります。フォーカスがない、または不明なときは tap を残します。tap 自体の効果に依存するシナリオ、たとえば tap でテキストを選択するフィールドは変わりません。この単位が効くのは、ステップの対象がフォーカス済みの要素そのもので、プラットフォームの報告でも tap が何も起こさないときに限ります。

### 単位 6：tap の残りの時間の帰属を調べる

単位 1 のランナーの区間計測を使い、actuation 記録からステップ終了までの 80〜110 ミリ秒を分けます。有力な容疑者は、tap の返答の中でメインスレッドが描くタッチマーカーです。この単位の成果物は帰属そのものです。マーカーが原因なら、返答を送った後に描くよう直します。変わるのはオーバーレイが現れる時点だけで、tap する対象は変わりません。別の区間が原因なら、記録して後続の作業を起票します。説明すべき数値は、inApp での 0.217 秒と、[BE-0409](../BE-0409-step-latency-ios-device-executor/BE-0409-step-latency-ios-device-executor.md) の中央値 107 ミリ秒です。

### 計測により作らないもの

次の4つは、トレースで結論が出たので単位を作りません。

- **drain の畳み込み**：トレースした実行の `drain_interruptions` は 77 回で、38 回が回線に出た。1回 1 ミリ秒で、94 秒のうち合計 0.02 秒である。効く部分は、[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) の単位 6 がすでに取り除いた。
- **通知バナーの掃引**：掃引は約 1 秒に1回、20 ミリ秒の呼び出しで、1回の実行で 0.63 秒、1 パーセント未満である。バナーはどの発生源からも届きうる。掃引は、次のスクリーンショットへの映り込みを防いでいる。設定で絞ると、1 パーセント未満の削減と引き換えに、目に見える失敗を招く。
- **`elements.json` のマスクと書き込みのスレッド化**：[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) の単位 2 が、書き込みを 0.36 ミリ秒と測っている。単位 1 が連鎖ハッシュも計測する。ハッシュも軽ければ、閉じたままにする。
- **スクリーンショットとツリーを1回の要求で返す案**：下の代替案を参照。

### デバイス側エグゼキューターとの関係

[BE-0409](../BE-0409-step-latency-ios-device-executor/BE-0409-step-latency-ios-device-executor.md) は「スクリーンショットとツリーの撮影を重要経路から外す」を未完として挙げています。その単位は、エグゼキューターがデバイス上で実行するステップの話です。この項目は、ホストモードでホストが求める撮影の話です。単位 2、4、5 は共有のコードで、ランナーの `screenshot()` とドライバーのツリー読み取りを変えるので、エグゼキューターの撮影も恩恵を受けます。単位 3 はホストの転送で、エグゼキューターが撮影をステップ結果と一緒に返す以上、エグゼキューターが走らせるステップでは吸収されます。ホストモードにとどまる場合と、エグゼキューターが受け付けないシナリオでは、効果が残ります。

この項目は、シナリオ切り替えの [#3091](https://github.com/bajutsu-e2e/bajutsu/issues/3091) から [#3094](https://github.com/bajutsu-e2e/bajutsu/issues/3094)、ウォーム再利用の上限の [#3102](https://github.com/bajutsu-e2e/bajutsu/pull/3102)、iOS の動画の先行開始の [#3099](https://github.com/bajutsu-e2e/bajutsu/pull/3099)、スクロールのドラッグ速度の [#3101](https://github.com/bajutsu-e2e/bajutsu/pull/3101) と重複しません。割り込みがあるときの前画像の再利用 [#3098](https://github.com/bajutsu-e2e/bajutsu/pull/3098) は、同じステップランナー（[`_step_runner.py`](../../bajutsu/common/orchestrator/loop/_step_runner.py)）に触れ、1ステップあたり 2.17 回のスクリーンショットの1回を取り除きます。ここの単位は、それが先に入ることを前提にします。入れば1ステップあたりの回数は 1 に近づき、削る対象は撮影1回ごとの所要時間です。単位 3 は、その前後どちらでも働くように書きます。

## 検討した代替案

- **スクリーンショットとツリーを返す1つの要求**：統合した返答が省くのは HTTP の往復1回である。[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) の単位 11 が入れた keep-alive 接続では、その費用は 1〜3 ミリ秒だ。2つの読み取りは依然としてメインスレッドで順に走るので、ピクセルの取得とツリーの走査の時間は変わらない。ツリーだけを求めるポーリングにも、不要なバイト列が付く。退けた。
- **スクリーンショットとツリー読み取りの重ね合わせ**：[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) の単位 2 が退けている。ランナーが XCUITest を1本のスレッドに直列化するからである。単位 3 は、XCUITest に触れない作業だけを移して、この問題を避ける。
- **wait と assert の `after.png` の省略**：退けた。撮影は、ステップが終わった状態の証跡である。レポートと動画の索引は、ステップごとに1枚あることを前提にする。
- **アプリのフレームのリース全体でのキャッシュ**：単位 2 では退けた。自分で回転するアプリは、再び誤った切り抜きになる（[BE-0585](../BE-0585-simulator-orientation-step/BE-0585-simulator-orientation-step.md)）。

## 進捗

> 作業が進むたびに更新してください。チェックリストは「詳細設計」の MECE な作業分解（作業単位ごとに1項目）に対応し、ログには変更内容と時期を（古い順に）PR へのリンク付きで記録します。

- [ ] 単位 1：`/zorder`、ランナーの区間計測、ホストの証跡処理をトレースに記録する。
- [ ] 単位 2：撮影時のアプリのフレームの無効化をやめ、`app.state` の読み取りは残す。
- [ ] 単位 3：PNG のエンコードを、遅延取得でメインスレッドから外す。
- [ ] 単位 4：`nativeZ` をターゲットのキーで制御する。
- [ ] 単位 5：フォーカス済みなら type ステップのフォーカス用 tap を省く。
- [ ] 単位 6：tap 1回あたりの残りの時間の帰属を調べる。

ログは次のとおりです。

- 2026-12-15：トレース付きのショーケース実行（66 ステップ、iPhone 17 Pro Simulator、iOS 27.3）から提案した。
- 2026-12-21：単位 1 の計測コードを入れた。ショーケースの実行と結果の表には Simulator が必要なので、チェックは未完のままにする。ランナーの `ledger_log` 区間が測るのは統合ログへの出力であり、アプリが描く `--touch-markers` の重ね表示ではない。単位 6 では、このフラグの有無で実行を比較する（[#3277](https://github.com/bajutsu-e2e/bajutsu/pull/3277)）。

## 参考

- [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md)：入った証跡読み取りとドライバー内部の削減、および決定により閉じた単位。
- [BE-0409](../BE-0409-step-latency-ios-device-executor/BE-0409-step-latency-ios-device-executor.md)：デバイス側エグゼキューターと、その未完の項目。
- [BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md)：単位 1 が拡張するドライバーの呼び出しトレース。
- [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md)：各単位を検証する、繰り返し可能なステップ所要時間のベンチマーク。
