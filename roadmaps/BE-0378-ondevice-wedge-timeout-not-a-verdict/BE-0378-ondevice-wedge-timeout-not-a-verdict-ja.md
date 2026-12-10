[English](BE-0378-ondevice-wedge-timeout-not-a-verdict.md) · **日本語**

# BE-0378 — 固まった Simulator のタイムアウトで実機の適合性テストを判定として失敗させない

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0378](BE-0378-ondevice-wedge-timeout-not-a-verdict-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0378") |
| 実装 PR | [#1725](https://github.com/bajutsu-e2e/bajutsu/pull/1725) |
| トピック | Platform support |
| 関連 | [BE-0334](../BE-0334-conformance-suite-infra-fault-recovery/BE-0334-conformance-suite-infra-fault-recovery-ja.md), [BE-0363](../BE-0363-simctl-subprocess-timeout/BE-0363-simctl-subprocess-timeout-ja.md), [BE-0374](../BE-0374-device-timeout-crash-retry-policy/BE-0374-device-timeout-crash-retry-policy-ja.md), [BE-0344](../BE-0344-xcuitest-device-recovery/BE-0344-xcuitest-device-recovery-ja.md), [BE-0354](../BE-0354-xcuitest-wedge-fastfail-device-replacement/BE-0354-xcuitest-wedge-fastfail-device-replacement-ja.md) |
<!-- /BE-METADATA -->

## はじめに

Bajutsu が操作するバックエンドは、いずれも 1 つのインタフェース（[driver](../../docs/reference/glossary.md)）を実装します。driver は、それ以外がプラットフォーム非依存であるコアのなかで、唯一プラットフォームに固有な継ぎ目です。どの実装も同じ契約を守っていることは、適合性テスト（conformance suite）が検証します。iOS では、適合性テストは実機の Simulator を操作する pytest のハーネスとして動きます。このテストはマージのゲートを兼ねています。必須チェックである `E2E (iOS)` が `conformance (xcuitest)` の完了を待つからです。

[BE-0334](../BE-0334-conformance-suite-infra-fault-recovery/BE-0334-conformance-suite-infra-fault-recovery-ja.md) は、`bajutsu run` がすでに備えていた復旧をこのハーネスにも与えました。テストの途中で常駐ランナーがクラッシュした場合、それは判定ではなくインフラの障害です。そこでハーネスは、死んだリースを破棄し、新しい[デバイス](../../docs/reference/glossary.md)をリースし直し、該当のテストを再実行します。この扱いを受ける対象を決めているのは、`isinstance(exc, base.BackendCrashError)` という 1 行の述語です。

CoreSimulator が固まったときに上がる例外の型は、これと違います。CoreSimulator は、Simulator デバイスを管理する macOS のサービスです。[BE-0363](../BE-0363-simctl-subprocess-timeout/BE-0363-simctl-subprocess-timeout-ja.md) はすべての `simctl` 呼び出しに期限を設け、期限切れを `simctl.DeviceTimeout` と名付けました。`DeviceError` の派生型で、まさにこの障害を名指すために導入されたものです。復旧の述語は、ホストについての事実を、テスト対象のコードについての事実として読んでしまいます。適合性テストのハーネスのなかで CoreSimulator が固まると、必須チェックがそのまま赤くなります。

本項目は 3 つの変更を提案し、4 つ目の変更に反対します。

- アプリのデータコンテナの解決を、テストごとではなくリース単位で 1 回だけ行います。露出はここから来ています。
- 残った 1 回の読み取りがタイムアウトしたら、もう 1 度だけ試します。観測された失敗を生んだ滞りは、41 秒後には解消していたからです。
- 分類器が兼ねている 2 つの問いを、2 つの述語に分けます。2 つの問いとは、再起動で直せるのは何か、レーンがホストの障害として報告すべきものは何か、です。2 回とも期限を超える固まりは、再試行に渡されず、インフラの障害として記録されます。

反対する 4 つ目は、再試行の述語そのものを広げる案です。一見もっともらしい対処ですが、この障害に対して再起動は重すぎる道具です。再起動で登るはしごの段は、いま滞ったのと同じ `simctl` 呼び出しでできています。

## 動機

この失敗は実測されたものであり、仮定の話ではありません。2026 年 8 月 19 日、[PR #1657](https://github.com/bajutsu-e2e/bajutsu/pull/1657) に対する iOS の E2E ワークフローの 1 回目の試行で、[`conformance (xcuitest)`](https://github.com/bajutsu-e2e/bajutsu/actions/runs/32204192080/job/95925025295) が 26 分かけて失敗しました。

```
E   bajutsu.simctl.DeviceTimeout: device operation timed out after 60s: xcrun simctl
    get_app_container 2A6DC5A9-CE8C-4BC5-959D-F98D5F4BD9AA com.bajutsu.showcase.ios.swiftui data
    (this host's CoreSimulator may be wedged)
ERROR tests/test_driver_conformance_ondevice.py::TestXcuitestDriverConformance::test_picker_wheel_capability_matches_behavior
======== 20 passed, 2 skipped, 3 warnings, 1 error in 939.23s (0:15:39) ========
```

driver の契約に反した適合性の判定は 1 つもありません。20 件が成功し、2 件がスキップされました。唯一のエラーは、収集された 23 件のうち 12 件目のテストの「setup」で起きています。タイムアウトが襲ったのはフィクスチャであり、その先にあるテスト本体は動いてすらいません。

このフィクスチャはテストごとに動きますが、取得している事実は変わりません。`_spec_path` は `simctl get_app_container` を実行して、インストール済みアプリのデータコンテナを解決します。返すのは、アプリが適合性画面を描画するために読み続ける仕様ファイルのパスです。`_spec_path` を呼ぶ `harness` フィクスチャのスコープは関数単位です。そのため、収集された 23 件のテストは、同じ 1 つのパスのために同じデバイス往復を 23 回行います。そのパスは、アプリのインストールが変わらないかぎり変わりません。

滞りは短く、その時刻はログに残っています。

- 11 件目は 01:48:22 に成功しました。
- 12 件目は、60 秒の期限が尽きた 01:50:13 にエラーを記録しました。
- 13 件目は 01:50:54 に成功しました。13 件目の setup は、同じデバイスに対して同じ `simctl get_app_container` を実行し、応答を得ています。失敗した呼び出しを諦めてから 41 秒後のことです。

そのあと 11 件が最後まで走り、9 件が成功して 2 件がスキップされました。ジョブの診断ステップも、同じデバイスから 7.6 MB の `simctl diagnose` のアーカイブを終了コード 0 で集めています。同じコミットのままワークフロー全体を再実行すると成功しました。つまりデーモンは応答を止めていたのではありません。1 つの期限を超えて滞ったあと、次のテストのうちに応答を返しています。

代償を払うのは、必須チェックと人間です。ジョブは 26 分を費やして、ホストの障害を赤いゲートとして報告しました。メンテナはそれを読み、インフラの問題だと判断し、再実行する必要がありました。この場面で思いつく 2 つの対応は、[BE-0334](../BE-0334-conformance-suite-infra-fault-recovery/BE-0334-conformance-suite-infra-fault-recovery-ja.md) がすでに退けています。

- チェックをゲートから外すと、インフラの問題を避けるために本物のゲートを手放すことになります。
- 手で再実行し続けると、貢献者は、赤い必須チェックを読まずに再実行する習慣を身につけます。

その論は、ここでもそのまま通用します。

ここまで失敗を追った読者は、`is_infrastructure_fault` が単に狭すぎると結論づけるでしょう。`simctl.DeviceTimeout` を加えていれば固まりを吸収できたはずだ、というわけです。確かに述語を広げれば再試行は起き、その再試行はリースを破棄して新しいリースをコールドスポーンします。このコールドスポーンは、デバイスの修復のはしごを受け継ぎます。[BE-0344](../BE-0344-xcuitest-device-recovery/BE-0344-xcuitest-device-recovery-ja.md) は、コールドスポーンの試行間に Simulator を修復します。適合性テストのハーネスも、run のパイプラインと同じ `launch_driver` の経路でそのはしごに届きます。ハーネスに手立てがないわけではありません。

しかし、この障害に対しては、はしごの性質が 2 つとも噛み合いません。

- はしごの段そのものが `simctl` 呼び出しです。この点は [BE-0344](../BE-0344-xcuitest-device-recovery/BE-0344-xcuitest-device-recovery-ja.md) の設計自身が記しています。段が固まれば、[BE-0363](../BE-0363-simctl-subprocess-timeout/BE-0363-simctl-subprocess-timeout-ja.md) の呼び出しごとの期限に断ち切られ、デバイスの障害として現れます。
- デバイスを丸ごと置き換える段が動くのは、`simctl list` にそのデバイスが現れなくなったときです。41 秒後に応答するデバイスは、現れたままです。

ハーネスに本当にないものは、スポーンの層より上にあります。run のパイプラインが駆動する 2 つの手段に、ハーネスは届く道を持っていません。1 つは、クラッシュ再試行が [BE-0353](../BE-0353-xcuitest-adb-crash-retry-device-recovery/BE-0353-xcuitest-adb-crash-retry-device-recovery-ja.md) で得た強制 erase です。もう 1 つは、プールが [BE-0354](../BE-0354-xcuitest-wedge-fastfail-device-replacement/BE-0354-xcuitest-wedge-fastfail-device-replacement-ja.md) で行う交換デバイスへのエスカレーションです。

計算が論を締めます。リースし直すたびに、コールドスポーンの費用がかかります。iOS のレーンはコールドスポーン 1 回に最大 300 秒を許し、クラッシュ復旧の予算 300 秒がそれを区切ります。41 秒で自然に解消した滞りに答えるため、レーンは再起動と再インストールに最大 5 分を費やすことになります。

述語を広げることのリスクは、正確に名指しておく価値があります。真っ先に浮かぶ懸念は的外れだからです。この述語は、契約違反がその場で失敗し続けることを保証します。この保証は、本物の失敗を再試行して遅い成功へ変えてしまうことから run を守ります。`simctl.DeviceTimeout` はその保証を破れません。タイムアウトを上げるのはサブプロセスの期限であってアサーションではなく、アプリについての判定には決してならないからです。広げる案を失格にするのは、安全性ではなく釣り合いです。デバイスを作り直す手立ては、1 つの期限を超えて次の期限までは生き延びない障害に対して、大きすぎます。

## 詳細設計

作業は 3 つの単位に分かれます。単位 2 は単位 1 に依存します。単位 3 は、どちらにも依存しません。

1. **アプリのデータコンテナの解決を、テストごとではなくリース単位で 1 回だけ行います。** コンテナのパスが属するのは、リースしたデバイス上のアプリのインストールです。したがってハーネスは、リースを取得した時点でパスを 1 回だけ取得し、そのリースが受け持つすべてのテストで使い回します。

   キャッシュしたパスは、リースを破棄するときに必ず捨てます。その理由は、用心のためではなく具体的です。各リースは、デフォルトの前提条件でアプリを起動します。`reinstall` のデフォルト値は `clean`（アンインストールしてからインストールする）で、アンインストールはアプリのデータコンテナごと消します。モジュールの生存期間にわたってキャッシュしたパスは、この再インストールを越えて生き残り、次のリースが使わないディレクトリを指します。ハーネスは画面の仕様ファイルを、アプリが読んでいない場所へ書くことになります。すると適合性のアサーションが失敗します。ホストの障害が driver の契約違反として報告されるわけで、置き換える前のタイムアウトよりも悪い結果です。

   キャッシュを捨てる地点は、すでにあります。`LeaseHolder` は `invalidate()` で死んだリースを破棄し、次のアクセスで起動し直します。そこでホルダーにリースごとの識別（起動のたびに増える世代番号）を持たせ、ハーネスはコンテナのパスをその識別に対して記憶します。記憶する場所は、復旧プラグインではなくハーネス側に置きます。データコンテナは iOS 固有の概念です。自分がどのバックエンドを駆動しているのかをプラグインが把握しないことは、プラグイン自身の設計上の制約です。

2. **残った 1 回の読み取りは、タイムアウトしたらもう 1 度だけ試します。** 単位 1 のあと、ハーネスが `get_app_container` を呼ぶのは、リースごとに 1 回だけです。この呼び出しは、テスト本体が動く前に、ハーネス自身のために行います。1 回目が期限を超えたらもう 1 度試し、2 回目も超えたらタイムアウトで失敗します。

   再試行の回数を決め、その妥当性を支えるのは、上記の実測です。失敗した呼び出しを諦めてから 41 秒後、同じ呼び出しは成功していました。もう 1 度試していれば、観測された事例はそれで解消していたことになります。2 回で足りるのは、この再試行が任意の長さの固まりに耐えることを狙っていないからです。2 つの期限を通して続く滞りは、単位 3 が報告するための持続的な障害です。

   この再試行は、[BE-0363](../BE-0363-simctl-subprocess-timeout/BE-0363-simctl-subprocess-timeout-ja.md) が定めた方針を開き直すものではありません。[BE-0363](../BE-0363-simctl-subprocess-timeout/BE-0363-simctl-subprocess-timeout-ja.md) が退けたのは、共有の `simctl` 実行ヘルパーのなかで再試行することでした。そこでの再試行は、Simulator のライフサイクルのすべての呼び出しに及びます。結果がシナリオ自身のデータである呼び出しも含みます。ここで提案する再試行は、ハーネスが自分の準備用の読み取りを試し直すだけです。呼び出しは冪等で、結果は判定ではなくパスであり、シナリオはまだ 1 つも始まっていません。`bajutsu/simctl.py` はそのままにします。

3. **ホストの障害の診断と、再試行の判断を分けます。** `is_infrastructure_fault` が今日答えている問いは 1 つ、再起動で例外から復旧できるかどうかです。唯一の利用者である復旧プラグインの報告フックは、その答えをまさにその判断のために使っています。レーンには、答えの要るもう 1 つの問いがあります。この失敗はコードではなくホストの責任だったのか、という問いです。今は何もこの問いに答えていません。

   2 つの問いにそれぞれの述語を、復旧の契約がすでに置かれている `bajutsu/runner/recovery.py` に用意します。どちらの述語がどの問いに答えるのかは、docstring に書きます。

   - `recovers_by_respawn` が、再試行の判断を受け持ちます。所属する型は今日と同じ `base.BackendCrashError` だけなので、既存の呼び出し側のふるまいは 1 バイトも変わりません。
   - `is_host_fault` が、診断を受け持ちます。`base.BackendCrashError` と `simctl.DeviceTimeout` を持ちます。

   `is_infrastructure_fault` という名前は、診断側に流用せず退けます。退けることで、モジュールの記述と実体が一致します。このモジュール自身の docstring も、プラグインの `RECOVER_MARKER` の説明も、インフラの障害をリースし直す対象の集合として定義しています。診断の述語がその名前をまとうと、あとから来た呼び出し側はその文を根拠に述語へ手を伸ばし、黙って広いほうの集合を受け取ります。本項目が釣り合いを理由に退けた、固まりへの再試行が、そこで戻ってきます。2 つの文も同じ変更で書き直します。

   診断の述語がどの型を名指すかは、2 つの項目のどちらが先に入るかで決まります。どちらも互いを塞ぎません。`bajutsu/runner/recovery.py` は、すでに `simctl` を import し、guarded teardown で `simctl.DeviceTimeout` を捕まえています。その隣の述語で同じ型を名指しても、モジュールが今日持っていない結合は生じません。[BE-0374](../BE-0374-device-timeout-crash-retry-policy/BE-0374-device-timeout-crash-retry-policy-ja.md) は、run のパイプラインが持つタイムアウトの方針のために、プラットフォーム非依存の `device_errors.DeviceTimeout` を提案しています。iOS の型は、この型を第 2 の基底として得ます。その名前ができたら、本項目の述語はそちらを名指します。あとから採用するバックエンドも、そのまま覆えます。

   診断の述語を、再試行の判断へ届かせるわけにはいきません。両方を 1 つのモジュールに置くと、この境界を 1 箇所で点検できます。2 つの述語の利用者が離れていくことは、[BE-0334](../BE-0334-conformance-suite-infra-fault-recovery/BE-0334-conformance-suite-infra-fault-recovery-ja.md) がこのモジュールを切り出して防いだ食い違いそのものです。

   診断の結果が向かう先は 2 つあり、どちらもすでに存在します。

   - ジョブのログに、意図的に再試行しなかったホストの障害を名指す行が増えます。赤いチェックを読む人は、適合性の失敗ではなく CoreSimulator の固まりを見ることになります。
   - `BAJUTSU_BACKEND_RECOVERY_REPORT` の復旧レポートに、同じ障害に対する新しい種類のイベントが加わります。このレポートは [BE-0334](../BE-0334-conformance-suite-infra-fault-recovery/BE-0334-conformance-suite-infra-fault-recovery-ja.md) 以降、アーティファクトとして収集されています。イベントは、コマンドと超過した期限を持ちます。レーンの劣化は、レポートがすでに数えている再起動の件数の隣で、固まりの件数が増えていく形で見えます。人が再実行した赤いチェックとしては見えません。

検証は、Simulator を必要としない決定的なゲートのなかで完結します。2 つの述語はいずれも、例外の型だけを見る純粋な関数です。復旧プラグインには、デバイスなしの偽の driver を相手に pytest のプロトコル全体を走らせるテストがすでにあります。「ホストの障害は再試行せずに報告する」という事例は、そこへ 1 件加えます。ほかの単位は、次のテストで確認します。

- リースごとの記憶は、`LeaseHolder` を直接動かして `invalidate()` をまたがせれば確認できます。
- 再試行は、`simctl.DeviceTimeout` を 1 回だけ上げてから応答する実行関数に差し替えれば確認できます。2 回とも上げる実行関数が、失敗の側を押さえます。

macOS の外で再現できないのは、CoreSimulator の固まりそのものです。本項目は、それを検証できるとは主張しません。

本項目が変えるのは、実機を使う pytest のハーネスのふるまいだけです。単位 3 は、`bajutsu/runner/recovery.py`（ハーネスではなく出荷されるモジュール）を確かに編集します。しかし、どちらの述語も run のパイプラインからは使われていません。`is_infrastructure_fault` の呼び出し側は、テストを除けば、今日は復旧プラグインの報告フックだけです。

リースの最中に上がったデバイスのタイムアウトを `bajutsu run` がどう扱うべきかは、[BE-0374](../BE-0374-device-timeout-crash-retry-policy/BE-0374-device-timeout-crash-retry-policy-ja.md) が扱う主題です。[BE-0374](../BE-0374-device-timeout-crash-retry-policy/BE-0374-device-timeout-crash-retry-policy-ja.md) は、パイプラインの強制 erase の縮退分岐について、固まったデバイスへ再試行せずにシナリオを失敗させ、run にラッチを立てます。2 つの提案が接するのは、同じモジュールだけです。答える相手も異なります。パイプラインは、スポーンの層より上にある erase と交換の段を駆動します。適合性テストのハーネスは、そのどれも持たない 1 台の固定されたデバイスをリースします。

## 検討した代替案

- **`simctl.DeviceTimeout` を再試行の述語に加える。** 真っ先に浮かぶ対処で、単位 3 にもっとも近い対抗案です。釣り合いを理由に採用しません。41 秒で解消した滞りに答えるため、再起動はデバイスを作り直し、レーンの 300 秒の復旧予算を使い切ります。再起動で登る修復の段も `simctl` 呼び出しです。本当に固まったデーモンが相手なら、段のほうが先に滞ります。ただし、この不採用は条件付きです。単位 2 の 2 回目の試行より長く続く再発は、ここで測った障害と別物です。その証拠が出れば、この選択は開き直すに値します。
- **共有の実行ヘルパーのなかで、タイムアウトしたすべての `simctl` 呼び出しを再試行する。** 単位 2 を一般化した形で、[BE-0363](../BE-0363-simctl-subprocess-timeout/BE-0363-simctl-subprocess-timeout-ja.md) が検討して退けた変更です。返ってこない呼び出しは、デーモンが応答を止めたことを意味します。再試行しても同じように滞りますし、ヘルパーの守備範囲には結果がシナリオ自身のデータである呼び出しも入る、というのがその理由でした。上記の事例では、同じデーモンが 41 秒後には応答しています。その前提は、すべての固まりについて成り立つわけではありません。とはいえ、1 件の事例は、Simulator のライフサイクル全体を律する方針を開き直す根拠としては薄いままです。単位 2 は、ハーネス自身のコードのなかで狭い形を取り、`bajutsu/simctl.py` には触れません。
- **コンテナのパスをモジュールの生存期間にわたってキャッシュする。** リースごとの記憶より簡単ですが、単位 1 に書いたとおり誤りです。各リースが行う `clean` の再インストールがコンテナを置き換えるので、キャッシュしたパスは指すものより長く生き延びます。
- **テスト対象のアプリ自身に、自分のコンテナのパスを報告させる。** showcase アプリは、画面ごとの仕様ファイルを読み続けており、すでにハーネスと協調しています。そのため Documents のパスを収集チャネル経由で報告させ、`simctl` の読み取りを完全になくすこともできます。問題に対して仕掛けが大きすぎるため、採用しません。報告は最初のテストより前に届き、再起動のたびに確立し直す必要があります。これは、単位 1 が記憶で扱っているリースごとの生存期間と同じものです。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 単位 1 — アプリのデータコンテナをリースごとに 1 回解決し、リースの識別に対して記憶して、
      コールドスポーンの `clean` な再インストールでキャッシュしたパスを捨てる。
- [x] 単位 2 — 残った 1 回の読み取りに、タイムアウト時の 2 回目の試行を、共有の `simctl` ヘルパー
      ではなくハーネス側で与える。
- [x] 単位 3 — `is_infrastructure_fault` を、再試行を判断する `recovers_by_respawn`（所属する型は
      不変）と、診断する `is_host_fault`（`simctl.DeviceTimeout` を加える）に分ける。古い名前が残す
      docstring と `RECOVER_MARKER` の説明を書き直し、再試行しなかったホストの障害をジョブのログと
      復旧レポートに報告する。

## 参考

- [`bajutsu/runner/recovery.py`](../../bajutsu/common/runner/recovery) — 本項目が 2 つに分ける 1 行の
  分類器 `is_infrastructure_fault`。
- [`bajutsu/simctl.py`](../../bajutsu/common/backend_cli/simctl) — `DeviceTimeout` と、それを上げる期限。
- [`tests/test_driver_conformance_ondevice.py`](../../tests/test_driver_conformance_ondevice.py) —
  関数スコープの `harness` フィクスチャを持つハーネス。`_spec_path` ヘルパー経由で、データコンテナ
  をテストごとに解決します。
- [`tests/backend_crash_recovery.py`](../../tests/backend_crash_recovery.py) — 復旧プラグインと
  `LeaseHolder`、および本項目が拡張するレポート。
- [BE-0334](../BE-0334-conformance-suite-infra-fault-recovery/BE-0334-conformance-suite-infra-fault-recovery-ja.md)
  — 適合性テストのハーネスにパイプラインのクラッシュ復旧を与え、本項目が見直す分類器を書いた項目。
- [BE-0363](../BE-0363-simctl-subprocess-timeout/BE-0363-simctl-subprocess-timeout-ja.md) — すべての
  `simctl` 呼び出しに期限を設け、固まった CoreSimulator の症状として `DeviceTimeout` を導入した項目。
- [BE-0344](../BE-0344-xcuitest-device-recovery/BE-0344-xcuitest-device-recovery-ja.md) — run の
  パイプラインと実機のハーネスがともに届くコールドスポーンの修復のはしごと、短い滞りに対しては
  道具として合わない段ごとの制約。
- [BE-0353](../BE-0353-xcuitest-adb-crash-retry-device-recovery/BE-0353-xcuitest-adb-crash-retry-device-recovery-ja.md)
  — クラッシュを契機とする再試行が run のパイプラインで得た強制 erase。
- [BE-0354](../BE-0354-xcuitest-wedge-fastfail-device-replacement/BE-0354-xcuitest-wedge-fastfail-device-replacement-ja.md)
  — 繰り返されるクラッシュ再試行が run のパイプラインでエスカレートできる交換用のデバイス。
- [BE-0374](../BE-0374-device-timeout-crash-retry-policy/BE-0374-device-timeout-crash-retry-policy-ja.md)
  — デバイスのタイムアウトに対する run のパイプライン側の答えと、この障害の
  プラットフォーム非依存な名前。
