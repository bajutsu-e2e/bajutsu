[English](BE-0547-rendered-screen-settle-signal.md) · **日本語**

# BE-0547 — 描画された画面の変化を静止の信号に使う

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0547](BE-0547-rendered-screen-settle-signal-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0547") |
| 実装 PR | [#2691](https://github.com/bajutsu-e2e/bajutsu/pull/2691)（作業単位2）、[#2704](https://github.com/bajutsu-e2e/bajutsu/pull/2704)（作業単位1）、[#2705](https://github.com/bajutsu-e2e/bajutsu/pull/2705)（作業単位3–10） |
| トピック | Driver & backend architecture |
| 関連 | [BE-0029](../BE-0029-visual-regression-assertions/BE-0029-visual-regression-assertions-ja.md)、[BE-0310](../BE-0310-ios-accessibility-screen-change-readiness/BE-0310-ios-accessibility-screen-change-readiness-ja.md)、[BE-0329](../BE-0329-scroll-observed-motion-decisions/BE-0329-scroll-observed-motion-decisions-ja.md)、[BE-0332](../BE-0332-read-lag-barrier/BE-0332-read-lag-barrier-ja.md)、[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md)、[BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md)、[BE-0505](../BE-0505-adb-read-lag-attempt-bound/BE-0505-adb-read-lag-attempt-bound-ja.md) |
<!-- /BE-METADATA -->

## はじめに

Bajutsu は、画面が静止したかどうかをアクセシビリティツリーだけから判断しています。ツリーは、利用者に見える動きの一部を取りこぼします。逆に、利用者には見えない変化を報告することもあります。この項目は、2つ目の信号を加えます。2回のキャプチャのあいだに、描画された画面のどれだけが変わったかという信号です。

バックエンドは、画面全体のスクリーンショットの代わりに、小さな輝度グリッドを返します。グリッドの1バイトは1つのセルの平均輝度で、セルの大きさはデフォルトで4×4ポイントです。Bajutsu は2つのグリッドを比べ、変化した面積を画面に対する割合として測ります。新しい厳格な条件待ち `until: renderSettled` は、次の2段階で進みます。

| 段階 | 待つもの |
|---|---|
| 変化の開始 | 短い上限時間のうちに起きる、小さな面積を超える最初の変化か、画面遷移のイベント |
| 静止 | 2つ目の、より大きな面積を超える変化が一定時間起きなくなること |

しきい値は、Bajutsu 自身が showcase アプリで測った値から決め、ターゲットの設定に置きます。決定性監査は、しきい値を使うすべての待ちを列挙します。静止に至らない待ちはステップを失敗させます。そのため、広い面積の変化が続く画面は、静止したものとして合格しません。同じグリッドは、`scroll` アクションが現在使っている、スクリーンショットの完全一致チェックサムも置き換えます。グリッドを使えば、`scroll` アクションは、点滅するキャレットやスピナーを含む画面でも判定できます。

## 動機

現在「画面が静止した」と判断する信号は2つあり、どちらもアクセシビリティツリーを観測しています。

1つ目はツリーの比較です。[`waits/_functions.py`](../../bajutsu/common/orchestrator/waits/_functions.py) の `_wait_settled` と、adb ドライバが操作の前に呼ぶ `_settle` は、連続する読み取りを比べます。`_settle` が比べるのは、各要素の識別子とフレームだけです。

2つ目は遷移のイベントです。iOS では、[BE-0310](../BE-0310-ios-accessibility-screen-change-readiness/BE-0310-ios-accessibility-screen-change-readiness-ja.md) が、ビューコントローラの表示の完了を1回ずつ報告します。Android では、[BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) が、常駐サーバーのアクセシビリティイベントの流れから `settled` を判断する案を出しています。

どちらの信号にも、描画された画面にはない死角があります。

| 場面 | ツリーの信号の振る舞い | 描画された画面に現れるもの |
|---|---|---|
| 時刻やカウンター、ティッカーのように刻々と変わるラベル | イベントの流れは刻むたびに更新を受け取るので、静かな期間が来ません | 数個のセルが変わるだけで、画面全体の水準の面積には遠く届きません |
| 1つの画面の中のスクロール | ビューコントローラの表示もウィンドウの状態の変化も起きないので、遷移のイベントが発生しません | 画面の大半が変わり、やがて止まります |
| アクセシビリティのノードを持たずに描かれる内容（グラフ、地図、動画、キャンバス） | ツリーは何も変わりません | 描かれた領域が変わります |
| 静的なレイアウトの上でのフェードや色味の変化 | フレームも識別子も変わりません | フェードした領域の明るさが変わります |

表の最初の2行は、Bajutsu にとって仮定の話ではありません。adb ドライバの `_settle` が要素の値を比較から外しているのは、静的な画面でのデータの変化に待たされないためです。イベントで静止を判断すると、この選別が失われます。アクセシビリティイベントは、目に見えるものが動いたかどうかを伝えないからです。iOS では、[BE-0310](../BE-0310-ios-accessibility-screen-change-readiness/BE-0310-ios-accessibility-screen-change-readiness-ja.md) の信号はコンテナの遷移ごとに発生し、画面の中の変化については、`_wait_settled` はすべてツリーの比較に戻ります。

`scroll` アクションは、すでに一度、描画された画面に頼っています。[BE-0329](../BE-0329-scroll-observed-motion-decisions/BE-0329-scroll-observed-motion-decisions-ja.md) が、[`scroll.py`](../../bajutsu/common/orchestrator/actions/handlers/scroll.py) に `_settled_render` を加えました。この関数は、スクリーンショット全体のハッシュを取ります。そして、2回のキャプチャが一致するまで待ちます。完全一致のハッシュはスクロールとキャレットを区別できません。そのため、画面が自分で少しでも動いていると、ハンドラは `_RENDER_SETTLE_S` で諦め、そのステップを判定しません。さらに、キャプチャのたびにスクリーンショット1枚分のコストがかかります。[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md) は、スクリーンショット1枚に iOS Simulator で 90 ミリ秒、Android エミュレータで 103 ミリ秒かかると計測しました。計測の記録は [`misc/step-performance/`](../BE-0407-step-latency-driver-internal-tuning/misc/step-performance/README.md) にあります。

計測に基づく面積のしきい値は、2つの問題の両方に答えます。キャレット、スピナー、ステータスバーの時計は、どれも少数の決まった数のセルしか変えません。画面遷移やスクロールは画面の大半を変えます。端末の上で縮小して計算したグリッドは、画像全体よりはるかに小さくなります。グリッドのキャプチャにかかるコストは、ステップ遅延のベンチマークが計測するまでは見積もりです。

この項目が実装されたあと、読者は showcase アプリで次の3点を確かめられます。

| 確かめる点 | 期待する結果 |
|---|---|
| テキストフィールドにフォーカスがある画面で、ツリーでは判定できない `scroll` ステップ | 描画された画面から領域の終わりを判断します。現在は先に `maxScrolls` を使い切ります |
| 画面遷移のあとの `renderSettled` の待ち | 遷移が終わった時点で戻ります。画面全体が動き続ける画面では、変化した面積を示すタイムアウトで失敗します |
| 決定性監査の出力 | `renderSettled` の待ちごとに、適用されるしきい値と変化の開始の上限時間を表示します |

## 詳細設計

### 範囲

この項目は、輝度グリッド、`renderSettled` の待ち、ターゲットの設定、監査の指摘、`scroll` ハンドラでのグリッドの利用を加えます。対象は iOS Simulator（XCUITest バックエンド）と Android（常駐サーバーを持つ adb バックエンド）です。

この項目は、`until: settled` も、adb ドライバが操作の前に行う `_settle` も変えません。どちらも現在はベストエフォートであり、タイムアウトしてもステップを失敗させず、そのときの画面で先へ進みます。どちらかを厳格にしたり、すべてのステップにキャプチャを加えたりすると、既存の合格が失敗に変わり、求めていないステップにもコストがかかります。この選択は、下の計測がそろったあとに別の項目で見直せます。Web バックエンドと、ビジュアルアサーション（[BE-0029](../BE-0029-visual-regression-assertions/BE-0029-visual-regression-assertions-ja.md)）の前の静止待ちも範囲外です。

### 輝度グリッド

この信号に対応するドライバは、新しいケイパビリティ `Capability.RENDER_GRID` を公開し、メソッドを1つ実装します。

```python
def render_grid(self, cell_points: int) -> RenderGrid: ...
```

`RenderGrid` は4つのフィールドを持ちます。

| フィールド | 意味 |
|---|---|
| `cell_points` | セルの一辺の長さで、表示密度に依存しない単位（iOS ではポイント、Android では dp） |
| `columns`、`rows` | グリッドの大きさで、その単位で測った画面をセルで割って切り上げたもの |
| `luma` | 行の順に並んだ `columns × rows` バイトで、それぞれ1つのセルの平均輝度 |
| `captured_at` | キャプチャした時点の端末の単調時計の値で、単位はミリ秒 |

セルは、ピクセルではなく、表示密度から独立した単位で測ります。iOS ではポイント、Android では dp を使います。adb ドライバは、すでに求めている `wm density` の倍率（`DisplayScaleProvider`）を使って dp を換算します。そのため、1つの設定は、どの表示密度でも同じ面積を意味します。グリッドは端末の側で計算し、通信路を渡るのはグリッドだけです。

Android では、常駐サーバーに `GET /render-grid?cell=<pixels>` を加えます。adb ドライバは、要求の前にセルの大きさを dp からピクセルへ換算します。そのため、サーバーはピクセルで処理します。ハンドラは `UiAutomation.takeScreenshot()` でビットマップを取り、セルごとに平均を取ります。サーバーはすでに `UiAutomation` を保持しているので、新しい権限は要りません。画像の符号化も、`screencap` のサブプロセスも発生しません。

iOS では、XCUITest ランナーに同じルートを加えます。ランナーは `XCUIScreen.main.screenshot()` で画像を取り、自身のプロセスの中でセルごとに平均を取ります。

Bajutsu は、1つの純粋関数で2つのグリッドを比べます。

```python
def changed_area(a: RenderGrid, b: RenderGrid, tolerance: int) -> ChangedArea: ...
```

輝度の差が `tolerance` を超えたセルを、変化したセルとして数えます。`ChangedArea` は、全セルに対する変化したセルの割合を報告します。あわせて、変化したセルを囲む矩形をセルの単位で報告します。待ちは、グリッドの `cell_points` とドライバの `DisplayScaleProvider` でこの矩形を換算します。換算後の単位は、バックエンドの要素のフレームと同じです（iOS ではポイント、Android ではピクセル）。この関数はバイト列の上の算術なので、`run` の経路にモデルが入ることはありません。大きさの違うグリッド（キャプチャのあいだに画面が回転した場合）は、画面全体の変化として扱います。

### 2段階の待ち

`until: renderSettled` は、`Wait` のスキーマ（[`wait.py`](../../bajutsu/common/scenario/models/assertions/wait.py)）で `screenChanged` と `settled` に並びます。ほかの条件と同じく、ステップの `timeout` を使います。

**第1段階（変化の開始）**：`wait` ステップは自分では操作しないので、変化の開始を待つ時間枠は、それより前のステップの最後の操作の時点から始まります。ランナーは、その時点を端末の時計の上の目印として待ちに渡します。それより前に操作がなければ、待ちを始めた時点から始まります。待ちを始めた時点で時間枠がすでに `onsetTimeout` を過ぎていれば、第1段階はすぐに終わります。

2つの時間枠は、どちらも `captured_at` と同じ端末の単調時計で測ります。そのため、グリッドは届いた時点ではなく、キャプチャした時点で時間枠に入ります。Android では、操作のあとに常駐サーバーの `GET /clock` が返す端末の時刻を目印にします。[BE-0332](../BE-0332-read-lag-barrier/BE-0332-read-lag-barrier-ja.md) のバリアも、同じ時刻を読んでいます。iOS Simulator はランナーと同じマシンで動くので、ランナーは目印と `captured_at` の両方を、そのマシンの単調時計で報告します。
第1段階は、次の3つの終わり方のうち、最初に起きたもので終わります。

| 終わり方 | 条件 |
|---|---|
| 変化 | あるグリッドと、待ちの最初のグリッドとの変化面積が `onsetArea` 以上になります |
| 遷移 | 時間枠が始まったあとに画面遷移のイベントが届きます |
| 上限 | どちらも起きないまま `onsetTimeout` が過ぎます |

遷移による終わり方は iOS に当てはまり、[BE-0310](../BE-0310-ios-accessibility-screen-change-readiness/BE-0310-ios-accessibility-screen-change-readiness-ja.md) の報告がイベントを届けます。Android には、現在そのようなイベントを Bajutsu 側へ届ける仕組みがありません。そのため、Android の第1段階は、変化か上限で終わります。[BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor-ja.md) が提案するイベントの流れが実装されれば、Android にも遷移による終わり方を加えられます。

第1段階を置くのは、操作の直後に取ったキャプチャが、まだ操作の前の画面を写していることがあるからです。静止だけを待つと、変わり始める前の画面で合格してしまいます。[BE-0332](../BE-0332-read-lag-barrier/BE-0332-read-lag-barrier-ja.md) は、ツリーの読み取りについて同じ種類の競合を直しました。上限による終わり方は失敗ではありません。見た目に何も起こさない操作は正当であり、待ちはそのまま第2段階へ進みます。どの終わり方が起きたかは、待ちのトレースに記録します。

**第2段階（静止）**：第2段階は、次の2つの条件が同時に成り立ったときに合格します。

| 条件 | 内容 |
|---|---|
| 変化の大きさ | 直近の `quietWindow` のあいだ、どのグリッドも、その期間の最初のグリッドとの変化面積が `quietArea` 未満にとどまります |
| 比較の回数 | 最後の変化のあと、少なくとも `minSamples` 回グリッドを比べています |

各グリッドは、隣のグリッドではなく期間の最初のグリッドと比べます。そのため、ゆっくりしたフェードも期間のなかで積み重なり、`tolerance` の下に隠れません。

第2段階は、第1段階がすでに取ったグリッドも、最後の変化よりあとのものであれば数えます。第1段階が上限で終わった場合、そのあいだのグリッドはすべて静かです。このとき第2段階はすぐに合格できます。そのため、ステップの `timeout` が `onsetTimeout` と `quietWindow` の合計より短くても、見た目に何も起こさない操作で待ちが失敗することはありません。

そのため、第2段階は2つの時点のうち遅いほうで終わります。`quietWindow` が過ぎた時点と、`minSamples` 回の比較を終えた時点です。比較の回数の下限は、遅いマシンでも判定を誤らせないためのものです。キャプチャの間隔が長いマシンでは、この下限がないと、比較が1回しか入らない期間を静止と見なしかねません。時間枠は、下限を満たすまで延びます。そのため、キャプチャが遅くても第2段階が遅れるだけで、条件に届かなくなることはありません。adb の `_settle` も、期限と完了した読み取りの回数の下限のうち、遅いほうでポーリングを終えます（[BE-0505](../BE-0505-adb-read-lag-attempt-bound/BE-0505-adb-read-lag-attempt-bound-ja.md)）。ステップの `timeout` が先に過ぎた場合、待ちは失敗します。失敗の理由には、直近の `quietWindow` で見た最大の変化面積と、その面積を囲む矩形を書きます。理由の例を次に示します。

```text
wait timeout: renderSettled (5s): 41% of the screen still changing in (0,88)–(402,760)
```

`onsetArea` はスイッチの切り替えに気付けるよう小さくします。ただし、静止した画面が自分で示す最大の動きよりは大きくし、キャレットだけで第1段階が終わらないようにします。その動きは作業単位1で計測しました。ボタン型のトグルのように変化がより小さい場合は、第1段階が上限時間で終わることがあります。`quietArea` はキャレット、スピナー、時計を許容できるよう大きくします。そのため、第2段階は、画面が自分で続ける小さな動きを受け入れます。この許容こそがしきい値を置く目的であり、その大きさは監査が見える形にします。

### ターゲットの設定

`targets.<name>.renderSettle` にパラメータを置きます。それぞれのデフォルト値は、作業単位1の計測から決めます。

| キー | デフォルト値 | 意味 |
|---|---|---|
| `cellSize` | 4 | セルの一辺で、iOS ではポイント、Android では dp で測ります |
| `tolerance` | 4 | 変化として数える、セルごとの輝度の差 |
| `onsetArea` | 0.0025 | 第1段階を終わらせる変化の割合 |
| `quietArea` | 0.01 | 第2段階で下回り続ける必要がある変化の割合 |
| `quietWindow` | 0.5 | 第2段階を終わらせる、該当する変化が起きない秒数 |
| `minSamples` | 3 | 第2段階が最後の変化のあとに求めるグリッドの比較回数 |
| `onsetTimeout` | 2 | 第1段階に使える秒数で、スキーマが上限を設けます |
| `regionOnsetArea` | 0.01 | `scroll` ハンドラの変化の開始のしきい値で、スクロールする領域に対する割合 |
| `regionQuietArea` | 0.01 | `scroll` ハンドラの静止のしきい値で、スクロールする領域に対する割合 |

それぞれのデフォルト値の根拠と限界は、[作業単位1の計測報告](misc/render-settle/README.md)（英語）に記録しています。

スキーマは、`sleep` ステップと同じように `onsetTimeout` に上限を設けます。見た目に何も起こさない操作では、上限による終わり方が時間枠を丸ごと使うからです。ステップの側では、これらの値を上書きできません。しきい値がステップに散らばると、ターゲットという1つの記録場所から見えなくなるからです。アプリごとの違いは設定に置くので、ツール、ドライバ、ランナーはターゲットが変わっても同じままです。

### 決定性

この待ちは条件待ちです。条件が成り立った瞬間に戻り、タイムアウトが過ぎれば失敗します。判定は、キャプチャしたバイト列と設定された数値の算術から出します。モデルは判定に加わりません。2つの点について補足します。

1つ目は変化の開始の上限です。見た目に何も起こさない操作では、第1段階が `onsetTimeout` を使い切ります。つまり、この上限は時間の決まった一時停止になります。そのため、上限は `sleep` ステップの規則のうち2つに従います。スキーマが上限を設け、上限で終わるたびにトレースが記録します。監査は、この上限をシナリオの固定の一時停止の合計に数えます。

2つ目は描画のノイズです。エミュレータのソフトウェアレンダラでは、同じフレームどうしでも、セルの輝度は揺れる場合があります。拡大縮小した Simulator のウィンドウでも同様です。このノイズは `tolerance` が吸収します。作業単位1では、両方のバックエンドの静止した画面でノイズを計測します。そのため、デフォルト値は推測ではなくデータに基づきます。

[`analysis/audit/_functions.py`](../../bajutsu/analysis/audit/_functions.py) の監査に、`render-wait` という指摘を加えます。この指摘は、`renderSettled` の待ちごとに、実際に適用されるしきい値と変化の開始の上限時間を示します。`RENDER_GRID` を持たないバックエンドでは、ケイパビリティのプリフライトでシナリオが失敗し、どのステップも実行されません。待ちが、より弱い信号へ黙って切り替わることはありません。

### `scroll` ハンドラ

`_settled_render` は、役割も `_RENDER_SETTLE_S` の上限もそのまま保ちます。ドライバが `RENDER_GRID` を持つ場合、ハンドラは1回のポーリング間隔をあけて2つのグリッドを取ります。変化した面積が `regionQuietArea` を下回れば画面は静止したと見なし、静止したグリッドを前のステップのグリッドと `regionOnsetArea` で比べます。どちらの比較も、スクロールする領域（`within` のコンテナ、または画面）の内側のセルだけを数え、面積はその領域に対する割合として測ります。そのため、小さなコンテナが動いたのに内容の終わりと読まれることはありません。ハンドラが専用の2つのしきい値を持つのは、1つの数値で2種類の分母を兼ねられないからです。キャレットが小さなコンテナに占める割合は、画面全体に占める割合よりずっと大きくなります。画面全体に合わせた `quietArea` では、そのコンテナの中の判定がすべて止まってしまいます。これで、キャレットやスピナーがあっても判定できるようになります。このケイパビリティを持たないドライバは、現在の完全一致のチェックサムを変えずに使い続けます。

### 作業の分解

| # | 作業 | 内容 |
|---|---|---|
| 1 | showcase アプリの計測 | 製品のコードは変えず、スクリーンショット全体からグリッドを作る試作で計測します。キャレット、スピナー、トグル、画面遷移、スクロール、静止した画面について、両方のバックエンドで変化面積の分布を記録します。分布は、画面全体に対する割合と、小さなスクロール領域に対する割合の2通りで記録します。結果はこの項目の `misc/render-settle/` に置き、設定の表のすべてのデフォルト値をそこから決めます。`onsetArea` は、静止した画面の動きより大きくします |
| 2 | グリッドの型と比較 | `RenderGrid`、`ChangedArea`、`Capability.RENDER_GRID`、`changed_area` を加え、合成したグリッドでユニットテストを書きます |
| 3 | Android のエンドポイント | 常駐サーバーに `GET /render-grid` を、adb ドライバに `render_grid` を加えます |
| 4 | iOS のエンドポイント | XCUITest ランナーに同じルートを、そのドライバに `render_grid` を加えます |
| 5 | 設定 | 作業単位1のデフォルト値と `onsetTimeout` の上限を持つ `renderSettle` のスキーマを加えます |
| 6 | 待ち | 2つの段階、失敗の理由、待ちのトレースのフィールド、ケイパビリティのプリフライトの規則を持つ `until: renderSettled` を加えます。ランナーから操作の目印を渡し、グリッドを再生する偽のドライバでテストします |
| 7 | 監査 | `render-wait` の指摘を加え、変化の開始の上限を固定の一時停止の合計に数えます。両方が実際に適用される値を使えるよう、`audit_scenario` に解決済みのターゲットの `renderSettle` を渡します。コマンドラインとサーバーの呼び出し元からターゲットを渡します。ターゲットがなければスキーマのデフォルト値を使い、そのことを指摘に書きます |
| 8 | `scroll` ハンドラ | ドライバがケイパビリティを持つとき、`_settled_render` をグリッドに切り替えます |
| 9 | 実機での確認 | 動機の節で挙げた3つの結果を、両方のバックエンドで確かめる実機テストを加えます |
| 10 | ドキュメント | `docs/scenarios.md`、`docs/dsl-grammar.md`、`docs/architecture.md`、設定のリファレンスと、それぞれの `docs/ja/` の対訳を更新します |

## 検討した代替案

| 案 | 採らなかった理由 |
|---|---|
| スクリーンショット全体のハッシュの完全一致を使い続ける | キャレットのように画面が自分で少しでも動くと、一致しません。キャプチャのたびに画像1枚分のコストもかかります |
| 画像全体の知覚的な類似度を使う | 0 から 1 のあいだのスコアには、キャレットやスピナーと結び付けて読める単位がありません。ホストに画像全体も必要になります |
| 画面録画の流れからフレームの差分を取る | エンコーダの圧縮による乱れがノイズを増やします。流れの開始と解析が、すべての待ちに遅延を加えます |
| `until: settled` をグリッドに切り替え、タイムアウトで失敗させる | 既存のシナリオはベストエフォートという意味に頼っています。シナリオを変えていないのに、合格が失敗に変わります |
| アクセシビリティイベントだけで静止を判断する | 動機の節の表のとおり、見えない更新にもイベントが発生し、描かれる内容には発生しません |
| 変化の開始の段階を置かず、静止だけを待つ | 操作の直後のキャプチャが、操作による最初のフレームより前の画面を写すことがあり、古い画面で合格しかねません |
| しきい値をステップごとのフィールドにする | ステップに散らばったしきい値は、ターゲットという1つの記録場所から外れます。アプリごとの違いはすでにターゲットの設定が持っています |

## 進捗

> 作業の進行に合わせて更新します。チェックリストは「詳細設計」の MECE な作業分解に対応します（作業単位ごとに1項目）。ログには、何がいつ変わったかを古い順に記録し、PR へのリンクを添えます。

- [x] 作業単位1：showcase アプリを計測し、デフォルト値を決める
- [x] 作業単位2：グリッドの型、ケイパビリティ、`changed_area`
- [x] 作業単位3：Android の `GET /render-grid`
- [x] 作業単位4：iOS の `GET /render-grid`
- [x] 作業単位5：`renderSettle` のターゲット設定
- [x] 作業単位6：`until: renderSettled`
- [x] 作業単位7：`render-wait` の監査の指摘
- [x] 作業単位8：グリッドを使う `scroll` ハンドラ
- [x] 作業単位9：実機での確認
- [x] 作業単位10：両言語のドキュメント

ログは次のとおりです。

**2026-12-01、[#2691](https://github.com/bajutsu-e2e/bajutsu/pull/2691)。** 作業単位2を実装しました。追加した型と関数は `RenderGrid`、`ChangedArea`、`changed_area` です。`Capability.RENDER_GRID` と `RenderGridProvider` プロトコルも追加しました。テストには合成したグリッドを使います。このケイパビリティを宣言するバックエンドは、まだありません。設計の記述で決まっていなかった点は、次の2つです。`changed_area` は、セルの大きさが違うグリッドも、形が違うグリッドと同じく全面の変化として扱います。`docs/drivers.md` と `docs/platform-parity.md` の能力の表には、この時点で行を追加しました。テストが、すべてのケイパビリティのトークンに行を要求するためです。

**2026-12-01、[#2704](https://github.com/bajutsu-e2e/bajutsu/pull/2704)。** 作業単位1を実施しました。iOS Simulator と Android のエミュレータで showcase アプリを計測し、すべてのデフォルト値を決めました。計測の限界は `misc/render-settle/` の報告に記録しています。Android のボタン型トグルの変化は iOS の時刻表示の更新より小さいため、`onsetArea` の説明はスイッチの切り替えを対象にする記述へ改めました。

- [#2705](https://github.com/bajutsu-e2e/bajutsu/pull/2705)、2026-12-01：作業単位3から10を実装しました。実施した内容は次のとおりです。

  `renderSettle` のデフォルト値は、#2704 の作業単位1の計測結果から採りました。

  Android の常駐サーバーと XCUITest ランナーに `/render-grid` を追加しました。iOS の計算には Accelerate を使います。Debug ビルドのランナーでは、Swift のループに約 1 秒かかったためです。

  `renderSettle`、`until: renderSettled`、監査の `render-wait`、`scroll` でのグリッド利用も追加しました。コード生成は、この待ちを `TODO` として残します。両バックエンドの実機テストも追加しました。CI ではまだ実行しません。

  設計の記述と実装が異なる点は、次の表のとおりです。

  | 項目 | 実装 |
  |---|---|
  | 時計 | `RenderGridProvider` に `render_clock_ms()` を追加し、ランナーが `/clock` を提供する |
  | 待機中のガード | 要素ツリーを読まないため、システムアラートのガードと `interrupts` は働かない |
  | iOS 実機 | 未計測のため `renderGrid` を宣言しない |
  | 取得の失敗 | `scroll` はスクリーンショットのチェックサムの完全一致に戻る |
  | 作業単位9 | 失敗する待ちは、点滅するカーソルと厳しい閾値で代用した |
  | `scroll` の実機確認 | ステップ全体ではなく、描画の判定だけを確認した |

## 参考

- [`bajutsu/common/orchestrator/waits/_functions.py`](../../bajutsu/common/orchestrator/waits/_functions.py)：静止待ちの `_wait_settled` と `_wait_settled_by_signal`
- [`bajutsu/common/drivers/adb/adb_driver.py`](../../bajutsu/common/drivers/adb/adb_driver.py)：識別子とフレームの安定を確かめる `_settle`
- [`bajutsu/common/orchestrator/actions/handlers/scroll.py`](../../bajutsu/common/orchestrator/actions/handlers/scroll.py)：チェックサムを使う `_render_digest` と `_settled_render`
- [`bajutsu/analysis/audit/_functions.py`](../../bajutsu/analysis/audit/_functions.py)：決定性監査
- [BE-0407 の `misc/step-performance/`](../BE-0407-step-latency-driver-internal-tuning/misc/step-performance/README.md)：両バックエンドで計測した、呼び出し1回あたりのスクリーンショットのコスト
- Android Developers：[`UiAutomation.takeScreenshot()`](https://developer.android.com/reference/android/app/UiAutomation#takeScreenshot()) と [`AccessibilityEvent`](https://developer.android.com/reference/android/view/accessibility/AccessibilityEvent)
- Apple Developer：[`XCUIScreen`](https://developer.apple.com/documentation/xctest/xcuiscreen) と [`UIViewController.viewDidAppear(_:)`](https://developer.apple.com/documentation/uikit/uiviewcontroller/viewdidappear(_:))
