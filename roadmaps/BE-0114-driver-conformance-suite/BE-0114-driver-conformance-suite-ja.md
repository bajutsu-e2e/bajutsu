[English](BE-0114-driver-conformance-suite.md) · **日本語**

# BE-0114 — backend 非依存の挙動を検査する driver conformance suite

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0114](BE-0114-driver-conformance-suite-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0114") |
| 実装 PR | [#632](https://github.com/bajutsu-e2e/bajutsu/pull/632), [#644](https://github.com/bajutsu-e2e/bajutsu/pull/644), [#669](https://github.com/bajutsu-e2e/bajutsu/pull/669) |
| トピック | ドライバとバックエンドのアーキテクチャ |
| 関連 | [BE-0009](../BE-0009-cross-platform-abstractions/BE-0009-cross-platform-abstractions-ja.md), [BE-0042](../BE-0042-platform-backend-registry/BE-0042-platform-backend-registry-ja.md), [BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check-ja.md), [BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend-ja.md), [BE-0007](../BE-0007-android-backend/BE-0007-android-backend-ja.md) |
<!-- /BE-METADATA -->

## はじめに

**driver conformance suite** を足します。parametrize した1つのテスト本体で、同じ backend 非依存の仕様を
すべての backend に対して流すものです。いまドライバのテストは backend ごとに書かれています。各 backend は、
決定性の中核仕様を守らなければなりません。曖昧なセレクタは失敗する、0件は失敗する、`capabilities()` の
申告が実挙動と一致する、という仕様です。この仕様は backend ごとに個別に検査されるか、検査されないか
です。共通の conformance suite（TCK、technology compatibility kit に相当）は、「どの backend も同じように
振る舞う」を願望から検査に変えます。

## 動機

プライムディレクティブ3は、ツール、ドライバ、ランナーが backend 非依存であることを求めます。
プラットフォームは、1つの界面の背後にある backend です。これを実現する決定性の中核仕様は、いま2つのものが
守っています。`drivers/base` の共通実装と、各ドライバ固有のテストです。全 backend に同じ仕様を一度に課す
共通の契約テストは、ありません。

backend の数は、これから増えます。いまは fake、idb、Playwright があり、XCUITest（[BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend-ja.md)）が進行中、
Android（[BE-0007](../BE-0007-android-backend/BE-0007-android-backend-ja.md)）が提案中です。backend が増えると、backend ごとの微妙な挙動差が、backend 非依存の約束を
静かに侵食しやすくなります。侵食が最も起きやすいのは、ドライバが共通実装を迂回する箇所、すなわち固有の
query 解決や固有の settle 処理です。

いまの体制には、この差を検出する仕組みがありません。曖昧なセレクタで最初の一致を tap する backend や、
0件の query に成功を返す backend があっても、その backend は自身のテストを通ります。落とす共通テストが
ないからです。conformance suite の費用対効果は、backend が増える直前のいまが頂点です。以後に足す backend は
すべて、同じ仕様に対して生まれることになります。

## 詳細設計

作業は、次の5つに MECE に分解できます。

### 1. backend 非依存の契約を列挙する

`Driver` Protocol と DESIGN を根拠に、すべての `Driver` が満たすべき不変条件を書き下します。少なくとも
次を含めます。

- 曖昧なセレクタ（2件以上の一致）は、最初の一致に作用せず失敗する。
- 0件の query は、成功を返さず失敗する。
- `capabilities()` の申告が、観測される挙動と一致する。
- 待機の意味論を、固定 sleep ではなく条件待ちが支える。
- 証跡とエラーの形が、backend をまたいで一様である。

この列挙が、backend の満たすべき定義になります。

### 2. parametrize した conformance suite を作る

ドライバのインスタンスを（fixture や parametrize で）受け取り、契約の表明をそのインスタンスに対して走らせる
pytest スイートを、1つ実装します。同じテスト本体が、すべての backend に対して実行されます。スイートは
`Driver` の界面に依存し、backend の内部には決して依存しません。

### 3. Linux で動く backend を Simulator なしで走らせる

FakeDriver を `make check` に組み込み、conformance suite を Simulator なしに Linux 上で PR ごとに走らせます。
Playwright backend は、高速ゲートではなく、`bajutsu[web]` とブラウザバイナリを入れた別の web CI ジョブで
走らせます。`web-e2e.yml` がいま Playwright を走らせている形と同じです。

### 4. オンデバイスの backend を E2E 経路で走らせる

idb と XCUITest を組み込み、同じスイートをオンデバイスの E2E 経路（macOS と Simulator）で走らせます。
オンデバイスの backend が同一の契約を満たすことを示すためです。ピース2のスイートを再利用し、第2の仕様は
作りません。

### 5. `capabilities()` の適合と文書化

各 backend の申告する `capabilities()` が、観測される挙動と一致することを表明します（[BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check-ja.md) の
capability preflight と結び付けます）。conformance の契約は、新しい backend の実装者が目標にする定義として
文書化します。これにより [BE-0007](../BE-0007-android-backend/BE-0007-android-backend-ja.md)（Android）と [BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend-ja.md)（XCUITest）は、ドライバ界面についての具体的な
「完了」の定義を得ます。

### 機械的に検査できる成果

同じ parametrize したスイートが、すべての backend で通ります。契約の不変条件に反する backend は、
スイートを落とします。たとえば、曖昧なセレクタで最初の一致を tap する、0件で成功する、`capabilities()` を
過大申告する、といった backend です。スイートは決定的でモデルを含みません。ディレクティブ2と3を、
backend をまたいで一様に、実行できる形にしたものです。

### プライムディレクティブとの整合

スイートは、決定的な経路だけで走ります。機械的に検査できる表明のみで、LLM はありません。ディレクティブ3
（backend 非依存）は、backend ごとの行儀ではなく、共有され強制される仕様になることで強まります。
ディレクティブ2（決定性）は、同じ待機、セレクタ、0件の規則をすべての backend で検査することで強まります。

## 検討した代替案

- **backend ごとのテストを続ける（現状）。** 却下します。共有の仕様がないため、`drivers/base` を迂回する
  どの経路の差も検出できません。新しい backend は、そのたびに不変条件の検査を作り直すか、省くことに
  なります。
- **`drivers/base` の共通実装だけを通してテストする。** 却下します。ドライバは、共通層を迂回する
  backend 固有の query と settle のコードを抱えており、差が隠れるのはまさにそこです。スイートは共通の
  base だけでなく、実際のドライバのインスタンスに対して走らせなければなりません。
- **Android / XCUITest が入るまでスイートを先送りする。** 却下します。価値が最も高いのは、それらが入る
  **前**です。いまスイートを作れば、新しい backend はそれぞれ最初から契約に対して開発されます。作らなければ、
  差が入り込んだ後で、契約に後付けで合わせることになります。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] backend 非依存の契約を列挙する（曖昧 / 0 件 / `capabilities()` / 待機 / 証跡の不変条件）
- [x] `Driver` の界面に対して parametrize した conformance suite を作る
- [x] FakeDriver を高速な Linux ゲート（`make check`）で走らせ、Playwright は別の web CI ジョブで走らせる
- [x] idb と XCUITest をオンデバイスの E2E 経路で走らせる（同じスイート）
- [x] `capabilities()` の適合を検査し、契約を新しい backend の「完了」定義として文書化する

ログ:

- 2026-07-04: 第 1 スライス。実行可能な契約（`tests/driver_conformance.py`）と FakeDriver の
  conformance suite（`tests/drivers/test_driver_conformance.py`）を高速な Linux ゲートに載せ、契約を
  `docs/architecture.md` に文書化しました。Playwright（web CI）と idb / XCUITest（オンデバイス
  E2E）はこの項目で追跡します。
- 2026-07-04: Playwright スライス。同じ契約を実際の headless Chromium に対しても走らせるように
  しました（`tests/test_driver_conformance_web.py`）。各 conformance 画面を `data-testid` の HTML
  として実際の `PlaywrightDriver` 上に描画します。`web-e2e.yml` に新設した `web-conformance`
  ジョブで実行し、高速ゲートでは走らせません。`web` という pytest マーカーと `-m 'not web'` で
  除外するため、`web` extra が入っていてもゲートはブラウザなしのままです。idb / XCUITest
  （オンデバイス E2E）は残ります。
- 2026-07-04: オンデバイススライス。同じ契約を実際の iOS backend である idb と XCUITest に対しても
  走らせるようにしました（`tests/test_driver_conformance_ondevice.py`、`ConformanceView.swift`）。
  `SHOWCASE_CONFORMANCE` で showcase アプリを一度だけ conformance モードで起動し、以降はアプリが
  ポーリングする spec ファイル（Documents ディレクトリの `conformance-spec.txt`）を書き換えて画面ごとに
  再シードします。画面ごとの再起動や deeplink を使わないのは、`simctl openurl` が iOS の
  「アプリで開きますか?」というダイアログを出し、画面ごとの再起動は数回の `app.launch()` で常駐 XCUITest
  ランナーをクラッシュさせるためです。`e2e.yml` に新設した `conformance` ジョブがアプリと常駐ランナーを
  ビルドし、`launch_driver` を通じて両 backend を直列（`-n0`）で走らせます。`ondevice` という pytest
  マーカー（`-m 'not web and not ondevice'`）で高速ゲートからは除外します。pristine な Simulator 上で
  検証し、全 18 ケース（backend ごとに 9 ケース）が通ることを確認しました。これで 5 つのピースの作業分解が
  完了します。

## 参考

`Driver` Protocol と `drivers/base` の共通実装（スイートが列挙する契約と、backend が迂回する層）、
既存の backend ごとのドライバテスト（fake / idb / Playwright。本項目が 1 つの仕様に統合するもの）、
[DESIGN.md](../../docs/concepts.md) と [architecture.md](../../docs/internals/architecture.md)（backend
非依存の思想と、実装状態の source of truth）、
[BE-0009](../BE-0009-cross-platform-abstractions/BE-0009-cross-platform-abstractions-ja.md)
（本項目が検査するクロスプラットフォームの抽象）、
[BE-0042](../BE-0042-platform-backend-registry/BE-0042-platform-backend-registry-ja.md)
（スイートが parametrize する backend レジストリ）、
[BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check-ja.md)
（この `capabilities()` の適合が結び付く capability preflight）、
[BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend-ja.md) と
[BE-0007](../BE-0007-android-backend/BE-0007-android-backend-ja.md)（契約から具体的な「完了」定義を
得る、これから入る backend）。
