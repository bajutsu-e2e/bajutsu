[English](BE-0285-scenario-feature-real-backend-coverage.md) · **日本語**

# BE-0285 — シナリオ作成機能の実バックエンドカバレッジを検証する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0285](BE-0285-scenario-feature-real-backend-coverage-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0285") |
| 実装 PR | [#1184](https://github.com/bajutsu-e2e/bajutsu/pull/1184), [#1214](https://github.com/bajutsu-e2e/bajutsu/pull/1214), [#1377](https://github.com/bajutsu-e2e/bajutsu/pull/1377) |
| トピック | 検証とカバレッジ |
| 関連 | [BE-0031](../BE-0031-data-driven-scenarios/BE-0031-data-driven-scenarios-ja.md), [BE-0033](../BE-0033-scenario-variables-control-flow/BE-0033-scenario-variables-control-flow-ja.md), [BE-0030](../BE-0030-parameterized-shared-steps/BE-0030-parameterized-shared-steps-ja.md), [BE-0281](../BE-0281-ios-on-device-actuation-coverage/BE-0281-ios-on-device-actuation-coverage-ja.md) |
<!-- /BE-METADATA -->

## はじめに

シナリオ作成機能には、実バックエンドでは Android でしか動かないものと、どのバックエンドでも動いていないものがあります。`extract` と `forEach`（[BE-0033](../BE-0033-scenario-variables-control-flow/BE-0033-scenario-variables-control-flow-ja.md)）は、どのデモシナリオにも使われておらず、どのレーンもアクチュエートしていません。data-driven の行（[BE-0031](../BE-0031-data-driven-scenarios/BE-0031-data-driven-scenarios-ja.md)）と `relaunch` は、adb でしか動いていません。

本項目では、これらの機能を adb と web で動かす実バックエンドのシナリオを用意します。[BE-0281](../BE-0281-ios-on-device-actuation-coverage/BE-0281-ios-on-device-actuation-coverage-ja.md) が着地すれば、シナリオを iOS にも広げます。シナリオは、あえて動的に変化する画面の上で走らせます。この画面によって、`FakeDriver` では表現できない 2 つのタイミングの前提を、実際に動かせるようにします。

## 動機

`extract` は値を `${vars.*}` に取り込み、`forEach` は一致した要素を反復します。どちらも `query()` のスナップショットに対するオーケストレータの純粋なロジックで、ユニットテストが十分に検証しています。しかし、要素ツリーが実際に変化する状況でも期待どおりに動くかどうかは、fake では示せません。`FakeDriver` の画面は、テストが変化をスクリプトしない限り凍結しているからです。その結果、次の 2 つの場合は一度も観測されません。

- 反復の途中で行を並べ替えたり再利用したりするリストに対する `forEach`。
- 実アクセシビリティツリーが異なる形で報告するフィールド値に対する `extract`。

実装済みの最適化のうち 2 つも、どの fake も動かせない前提の上に成り立っています。

- 読み取り回数を減らす最適化（[BE-0259](../BE-0259-assert-query-snapshot-reuse/BE-0259-assert-query-snapshot-reuse-ja.md)）は、アクチュエーションを挟まずに取った隣接する 2 つのスナップショットが、同じデバイス状態を指すと仮定します。実デバイスでは、動いている時計、アニメーション、バックグラウンドのタイマーが、アクチュエーションを挟まなくてもこの前提を崩すことがあります。
- 待機の下限（[BE-0245](../BE-0245-adb-resident-uiautomator-server/BE-0245-adb-resident-uiautomator-server-ja.md)）は、Compose の再コンポーズにかかる時間へ、ポーリングの間隔を合わせたと仮定します。

どちらの前提も、凍結した fake では構造的に表現できません。実際に変化し続ける UI の上で動くシナリオだけが、これらの前提を検証できます。

純粋なロジックをデバイス上で再テストしても、価値は加わりません。シナリオが狙うのは、実ハードウェアにしか存在しない 2 つの性質です。1 つは反復中に変化するツリー、もう 1 つはスナップショットのあいだで生じる UI のドリフトです。

プラットフォームは 1 つのインタフェースの背後にあるバックエンドなので、アクチュエートするすべてのバックエンドで、これらの性質を確かめる必要があります。確かめる対象は adb と web に限りません。idb は `tap`、`type`、`swipe` をアクチュエートできますが、iOS ではどの CI レーンも、実シナリオでこれらを動かしていません。[BE-0281](../BE-0281-ios-on-device-actuation-coverage/BE-0281-ios-on-device-actuation-coverage-ja.md) が、それを CI に配線することを提案しています。[BE-0281](../BE-0281-ios-on-device-actuation-coverage/BE-0281-ios-on-device-actuation-coverage-ja.md) が着地すれば、本項目は adb や web と並んで iOS も対象にします。iOS のレーンは課金対象の macOS ランナーで動くため、まずゲート対象外のシグナルとして着地させます。

## 詳細設計

この節は提案の粒度にとどめます。作業は以下の単位に沿って、MECE（互いに重複せず、漏れもない分割）に分かれます。

- **`extract` の再利用シナリオ。** adb と web で、実フィールドの値を `extract` で取り込み、後続のステップに渡します。取り込んだ値が実ツリーの報告と一致することをアサートします。
- **実リストに対する `forEach`。** adb と web で、複数要素のリストを反復し、要素ごとに操作して、結果をアサートします。凍結した fake では、この場面を再現できません。
- **data-driven と `relaunch` の複数バックエンド展開。** data-driven の行と `relaunch` を web でも走らせます。これにより、どちらの機能も adb だけでしか実証されていない状態を解消します。
- **[BE-0281](../BE-0281-ios-on-device-actuation-coverage/BE-0281-ios-on-device-actuation-coverage-ja.md) の着地後に iOS へ拡張。** [BE-0281](../BE-0281-ios-on-device-actuation-coverage/BE-0281-ios-on-device-actuation-coverage-ja.md) が iOS の実アクチュエーションを CI に配線したのち、同じ `extract`、`forEach`、data-driven、`relaunch` のシナリオを iOS でも走らせます。ゲート対象外の macOS レーンとして動かします。
- **動的 UI シナリオ。** 経過時間やカウンタ表示のように変化し続ける要素を持つショーケース画面を動かします。読み取り回数削減のスナップショット同一性の仮定と、待機の下限の仮定を、実際に検証します。まず既存のレーンにシグナルとして組み込みます。

## 検討した代替案

- **これらの機能をユニットテストのレベルにとどめる。** 純粋なロジックは、ユニットテストで検証済みです。しかし、`forEach` が変化するツリーで示す挙動と、スナップショットのドリフトや再コンポーズのタイミングという前提は、fake では表現できません。凍結した画面では、これらを一度も観測できません。
- **タイミングの前提のために、合成のストレスハーネスを作る。** 専用のハーネスは、実ショーケース画面より忠実さに欠けます。既存の実機インフラも再利用できません。実際に変化するショーケースの要素のほうが、現実に近く、しかも低コストです。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] adb + web での `extract` 再利用シナリオ（実フィールド値を後続ステップに渡す）。
- [x] adb + web での実複数要素リストに対する `forEach`。
- [x] web での data-driven と `relaunch` の検証（adb に加えて）。
- [x] [BE-0281](../BE-0281-ios-on-device-actuation-coverage/BE-0281-ios-on-device-actuation-coverage-ja.md) の着地後、extract / forEach / data-driven / relaunch のシナリオを iOS へ拡張（ゲート対象外の macOS レーン）。
- [x] 読み取り回数削減のスナップショット同一性と待機の下限の前提を検証する動的 UI シナリオ（web）。待機の下限の前提である [BE-0245](../BE-0245-adb-resident-uiautomator-server/BE-0245-adb-resident-uiautomator-server-ja.md) は adb / Android 固有であり、web に対応する仕組みはありません。

**ログ**

- 2026-07-17（[#1184](https://github.com/bajutsu-e2e/bajutsu/pull/1184)）: web 側の作業が着地しました。
  - `demos/web/app/index.html` に、実複数要素リストとライブ更新するティッカーを追加しました。これまでどのデモにも、どちらもありませんでした。
  - `demos/web/scenarios/` に `extract.yaml`、`foreach.yaml`、`data_driven.yaml`、`relaunch.yaml`、`dynamic_ui.yaml` を追加しました。すべて実際の Playwright バックエンドに対して実行しました。
  - `extract` と `forEach` の adb 側の対応、および iOS への拡張は、未着手のまま残っています。
- 2026-07-21（[#1214](https://github.com/bajutsu-e2e/bajutsu/pull/1214)）: adb 側の作業が着地しました。
  - `demos/showcase/scenarios/` に `extract.yaml` を追加しました。Log タブのライブなカウンタ値を取り込んで再利用します。
  - 同じく `foreach.yaml` を追加しました。Stable の 5 行を反復し、各行の詳細を開いて、反復のあいだにツリーを変化させます。
  - どちらも既存のショーケースの部品を再利用するため、アプリの変更は不要です。両方の id 形式（[BE-0221](../BE-0221-android-scenario-portability-guarantee/BE-0221-android-scenario-portability-guarantee-ja.md)）を持つので、Compose と Views の双方で動きます。
  - ショーケースの Android Makefile にある `E2E_SCENARIOS` と `E2E_VIEWS_SCENARIOS` を通じて、adb レーンに加わります。
  - iOS への拡張は、引き続き [BE-0281](../BE-0281-ios-on-device-actuation-coverage/BE-0281-ios-on-device-actuation-coverage-ja.md) を待ちます。
- 2026-07-26（[#1377](https://github.com/bajutsu-e2e/bajutsu/pull/1377)）: iOS 側の作業が着地し、本項目が完了しました。
  - `extract.yaml`、`foreach.yaml`、`data_driven.yaml`、`relaunch.yaml` を、`ios-e2e.yml` のゲート対象外ジョブ `actuation (xcuitest)` に加えました。adb が走らせているのと同じ showcase の共有ファイルで、変更はありません。デバイス制御のシナリオより前に置いたので、OS レベルの副作用がこの 4 つの前に来ることはありません。
  - 新しいジョブを立てず、既存のジョブへ畳みました。ゲート対象外のジョブをもう 1 つ作っても、実行するシナリオしか違いません。そのために、起動、インストール、コールドの XCTest ホスト起動を、もう一度支払うことになります。このレーンは、同じ理由で 2 度統合してきました。
  - 配線の前に、4 つとも実 Simulator 上で iOS の両ツールキットに対して実行しました。その結果、fake では現れない非対称が 1 つ見つかりました。UIKit 版の `UIStepper` は 0 から始まるため、3 回タップしてもカウンタは 3 のままでした。`extract.yaml` が期待する「4」に届かず、失敗していました。
  - `LogController` は、Compose、Views、iOS SwiftUI と同じく 1 から数え始めるようにしました。そのため、1 つのファイルがどのターゲットでもそのまま動きます（[BE-0221](../BE-0221-android-scenario-portability-guarantee/BE-0221-android-scenario-portability-guarantee-ja.md)）。あわせて `SPEC.md` に初期値を書き、4 つの実装がたまたま揃っている状態ではなく、規約として定めました。

## 参考

- [BE-0031 — データ駆動シナリオ](../BE-0031-data-driven-scenarios/BE-0031-data-driven-scenarios-ja.md)
- [BE-0033 — シナリオ変数と制御フロー](../BE-0033-scenario-variables-control-flow/BE-0033-scenario-variables-control-flow-ja.md)
- [BE-0030 — パラメータ化した共有ステップ](../BE-0030-parameterized-shared-steps/BE-0030-parameterized-shared-steps-ja.md)
- [BE-0259 — assert / query のスナップショット再利用](../BE-0259-assert-query-snapshot-reuse/BE-0259-assert-query-snapshot-reuse-ja.md)
- [BE-0245 — adb 常駐 UI Automator サーバ](../BE-0245-adb-resident-uiautomator-server/BE-0245-adb-resident-uiautomator-server-ja.md)
- [BE-0281 — iOS CI に実機で操作するテストを加える](../BE-0281-ios-on-device-actuation-coverage/BE-0281-ios-on-device-actuation-coverage-ja.md)
