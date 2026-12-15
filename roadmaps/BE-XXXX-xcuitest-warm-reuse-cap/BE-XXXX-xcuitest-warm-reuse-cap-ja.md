[English](BE-XXXX-xcuitest-warm-reuse-cap.md) · **日本語**

# BE-XXXX — ソークの実測にもとづき XCUITest ランナーのウォーム再利用上限を引き上げる

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-XXXX](BE-XXXX-xcuitest-warm-reuse-cap-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| 実装 PR | [#3102](https://github.com/bajutsu-e2e/bajutsu/pull/3102) |
| トピック | プラットフォーム対応 |
| 関連 | [BE-0291](../BE-0291-xcuitest-runner-reuse-across-scenarios/BE-0291-xcuitest-runner-reuse-across-scenarios-ja.md), [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md), [BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario-ja.md), [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark-ja.md) |
<!-- /BE-METADATA -->

## はじめに

この項目は、iOS の XCUITest ランナーが持つウォーム再利用の予算を、デフォルトで 3 から 25 に引き上げます。ランナーは、Simulator 上でアプリを操作する常駐プロセスです。現状では、1 回の実行のなかで 4 シナリオごとにランナーをコールドで起動し直し、そのたびにウォームの境界より約 3.5 秒余分にかかります。リースした Simulator でのソークでは、1 プロセスで 57 回連続のウォーム再利用をクラッシュなしで通しました。上限 3 は、デバイスが耐える回数をはるかに下回っています。環境変数 `BAJUTSU_XCUITEST_MAX_WARM_REUSES` は、逃げ道としてそのまま残します。

## 動機

[BE-0291](../BE-0291-xcuitest-runner-reuse-across-scenarios/BE-0291-xcuitest-runner-reuse-across-scenarios-ja.md) は、シナリオをまたいで 1 つのランナーを常駐させます。ウォーム再利用のたびに、同じ XCTest 自動化セッションの下でアプリを起動し直します。遅い、または競合の激しいホストでは、`app.launch()` を繰り返すうちにセッションが不安定になることがあります。そこで [BE-0291](../BE-0291-xcuitest-runner-reuse-across-scenarios/BE-0291-xcuitest-runner-reuse-across-scenarios-ja.md) は再利用を 3 回に制限し、次のリースでランナーをコールドで起動し直します（`_MAX_WARM_REUSES`）。この数字は、競合したホストでの観察から決めたもので、計測した限界ではありません。

この上限は、いまや通常の実行のクリティカルパスに載っています。iPhone 17 Pro の Simulator（iOS 27.3）で showcase の 11 シナリオを測ったところ、シナリオ間の境界が 94 秒中 56 秒を占めました。ランナーをコールドで起動し直した 2 つの境界（シナリオ 5 と 9 の手前）は、それぞれ 8.4 秒かかりました。ほかの境界は 4.9 秒でした。上限を 50 にすると、10 個の境界はすべて 4.7〜5.1 秒に収まり、境界の合計は 48.7 秒に縮みました。実行は 11 シナリオすべてが通りました。シナリオ数が増えるほど、この差は 4 シナリオごとに積み重なります。

[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md) の作業単位 14 は同じ変更を検討し、その半分を「見送り」として閉じました（[#1944](https://github.com/bajutsu-e2e/bajutsu/pull/1944)）。理由は、3 回を超える再利用に耐えるデバイスを示す計測が、その作業のなかになかったことです。この項目が、その計測を補います。

後から確かめられる結果は、長い実行の境界時間です。変更後は、1 台の Simulator で 11 シナリオ以上を実行しても 8 秒級の境界が現れず、境界はおよそ 5 秒にそろいます。

## 詳細設計

### 単位 1：ソークによる実測

リースした iPhone 17 Pro の Simulator（iOS 27.3）で、1 つの `bajutsu run` プロセスに多数のシナリオを流しました。`--touch-markers` とデフォルトの証跡キャプチャを有効にしました。計画的なコールド起動が割り込まないよう、`BAJUTSU_XCUITEST_MAX_WARM_REUSES=100` も設定しました。シナリオは showcase の 17 ファイルです。1 回目は 1 周、2 回目は同じ一式を 2 周させました。

| showcase のファイル |
|---|
| modals、components、notices、navigation、controls、gestures、alert、evidence、foreach |
| data_driven、extract、firstlook、app、interrupts、paste、open_url、device |

| 回 | シナリオ数 | 1 つのランナーでのウォーム再利用 | 成功 | ランナーのクラッシュ | 書き出されたクラッシュ診断 |
|---|---|---|---|---|---|
| 1 | 29 | 28 | 29 | 0 | 0 |
| 2 | 58 | 57 | 58 | 0 | 0 |

どちらの回も、ランナーの終了、ヘルスプローブの失敗、復旧のいずれも記録されませんでした。ホストは、Simulator に他の負荷がない手元の Mac 1 台です。この結果は、競合した CI ホストが 57 回に耐えることを示しません。静かなホストが少なくとも 57 回、つまり現在の上限の 19 倍に耐えることを示します。

### 単位 2：新しいデフォルト値

デフォルトの `_MAX_WARM_REUSES` を 25 にします。最長の無事故ソークの半分に満たない値なので、計測したホストより多少遅いホストでも余裕が残ります。26 シナリオ以下の実行は、先回りのコールド起動を一度も払いません。それより長い実行でも、払うのは 4 シナリオごとではなく 26 シナリオごとになります。

環境変数 `BAJUTSU_XCUITEST_MAX_WARM_REUSES` は意味も、デフォルト値に対する優先も変わりません。クラッシュが出るレーンは値を下げ、`0` ならウォーム再利用を無効にします。iOS のエンドツーエンドのワークフローは、競合する CI マシン向けにすでにこの値を 1 に固定しているため、そのレーンは変わりません。

### 単位 3：推測が外れたときの代償

シナリオの途中でランナーがクラッシュすると、バックエンドのクラッシュエラーが上がります。実行パイプラインはこれを、判定ではなくインフラの問題として扱います。死んだリースを破棄し、新しいデバイスをリースして（コールドな再起動）、シナリオ全体を 1 回やり直します（`crash_retries` のデフォルトは 1）。デフォルト値が外れた場合の代償は、コールド起動 1 回とシナリオ 1 回分の再実行です。クラッシュ地点より前に永続的な副作用を残すシナリオは、再実行で失敗することがあります。クラッシュが繰り返されれば、そのシナリオは明示的に失敗します。ウォーム再利用には [BE-0291](../BE-0291-xcuitest-runner-reuse-across-scenarios/BE-0291-xcuitest-runner-reuse-across-scenarios-ja.md) のヘルスプローブも残ります。すでに死んだランナーは次のシナリオが始まる前に検出され、代償はコールド起動だけです。

### 単位 4：テストとドキュメント

環境変数のパーサ経由で新しいデフォルト値を検証するユニットテストを追加し、既存の予算テストは定数に追従させます。iOS 入門のページに、この環境変数と新しいデフォルト値を説明する節を加えます。

## 検討した代替案

- **上限をなくす。** ソークが測ったのは、静かなホストでの 57 回までである。競合したホストの挙動は測っていない。上限は、シナリオ途中のクラッシュによる再実行に対する安価な保険なので、残す。
- **最初のヘルスプローブ失敗でだけ起動し直す。** [BE-0291](../BE-0291-xcuitest-runner-reuse-across-scenarios/BE-0291-xcuitest-runner-reuse-across-scenarios-ja.md) のプローブがすでにこの働きをしており、残す。上限の代わりにはならない。プローブが検出するのはシナリオの合間に終了したランナーであり、シナリオの最中に終了するランナーではない。シナリオ途中のクラッシュは再実行を伴うので、計画的なコールド起動より高くつく。
- **3 のまま環境変数に任せる。** デフォルトのままの利用者は、4 シナリオごとにコールド起動を払い続ける。時間を取り戻せるのは、この設定を知っているレーンだけである。
- **50 のようにもっと大きなデフォルト値にする。** 50 は 11 シナリオの実行を通したが、ソークが裏づけるのは 1 台のホストでの 57 回までである。デフォルト値 25 なら、その実測の 2 倍以上の余裕が残る。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 単位 1：ソークによる実測
- [x] 単位 2：新しいデフォルト値
- [x] 単位 3：推測が外れたときの代償
- [x] 単位 4：テストとドキュメント

- ログ：[#3102](https://github.com/bajutsu-e2e/bajutsu/pull/3102)：単位 1〜4。リースした iPhone 17 Pro の Simulator（iOS 27.3）でのソーク、デフォルト値の 3 から 25 への引き上げ、環境変数のテスト、iOS 入門ページの節。

## 参考

- [BE-0291](../BE-0291-xcuitest-runner-reuse-across-scenarios/BE-0291-xcuitest-runner-reuse-across-scenarios-ja.md)：上限 3 を導入したランナーの再利用。
- [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md)：作業単位 14 と、この項目が実測で再検討する [#1944](https://github.com/bajutsu-e2e/bajutsu/pull/1944) の判断。
- [BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario-ja.md) と [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark-ja.md)：境界時間を測るトレースとベンチマーク。
- 同じ調査から出た境界コストの兄弟 Issue：[#3091](https://github.com/bajutsu-e2e/bajutsu/issues/3091)、[#3092](https://github.com/bajutsu-e2e/bajutsu/issues/3092)、[#3093](https://github.com/bajutsu-e2e/bajutsu/issues/3093)、[#3094](https://github.com/bajutsu-e2e/bajutsu/issues/3094)。
