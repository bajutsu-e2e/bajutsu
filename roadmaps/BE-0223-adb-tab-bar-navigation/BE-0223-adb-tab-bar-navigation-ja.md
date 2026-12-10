[English](BE-0223-adb-tab-bar-navigation.md) · **日本語**

# BE-0223 — adb で tab bar を操作して Android の全タブへ到達する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0223](BE-0223-adb-tab-bar-navigation-ja.md) |
| 提案者 | [@hirosassa](https://github.com/hirosassa) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0223") |
| 実装 PR | [#901](https://github.com/bajutsu-e2e/bajutsu/pull/901) |
| トピック | プラットフォーム対応 |
| 関連 | [BE-0007](../BE-0007-android-backend/BE-0007-android-backend-ja.md), [BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci-ja.md), [BE-0107](../BE-0107-showcase-tab-navigation-no-launch-shortcut/BE-0107-showcase-tab-navigation-no-launch-shortcut-ja.md), [BE-0114](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite-ja.md) |
<!-- /BE-METADATA -->

## はじめに

[BE-0107](../BE-0107-showcase-tab-navigation-no-launch-shortcut/BE-0107-showcase-tab-navigation-no-launch-shortcut-ja.md)
が `SHOWCASE_TAB` 起動ショートカットを廃止して以降、showcase の共有シナリオ集合
（[`demos/showcase/scenarios/`](../../demos/showcase/scenarios)）は、起動タブ以外のすべてのタブへ native tab bar の
タップで到達します。バックエンドをまたいで共通の 1 つのセレクタ、`tap: { label: "Log", traits: [button] }` を
使います。

iOS はこのセレクタを XCUITest バックエンドで満たします。XCUITest は各タブを label で指定できる button として
列挙するからです。一方、Android の adb バックエンド（[BE-0007](../BE-0007-android-backend/BE-0007-android-backend-ja.md)）
はまだ満たせません。物理的なタップ自体は可能ですが、この共有セレクタが `uiautomator dump` のツリーに対して
解決しないため、`bajutsu run` はタップの前に失敗します。

その直接の帰結として、Android 実機 e2e レーン
（[BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci-ja.md)）は、Stable タブで完結する
シナリオだけに縮小されました。

この項目は、iOS と同じセレクタで tab bar を操作してすべてのタブへ到達する能力を、adb ドライバーに与えます。
共有シナリオの Android への移植性を回復し、[BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci-ja.md) のシナリオ拡張のブロックを解消します。

## 動機

[BE-0107](../BE-0107-showcase-tab-navigation-no-launch-shortcut/BE-0107-showcase-tab-navigation-no-launch-shortcut-ja.md) が `SHOWCASE_TAB` を廃止したことで、Stable 以外のタブへの到達は、どのバックエンドでも
`{ label, traits: [button] }` による tab bar のタップになりました。adb バックエンドでは、タップの機構自体は
動きます。ドライバーはセレクタを要素の frame に解決し、その中心をタップします。しかし、解決のほうが失敗します。

`uiautomator dump` は、Compose の `NavigationBarItem` を、可視テキストを `label` チャネルに載せて出力します。
そのため「Log」は一致します。Compose は tab bar を `NavigationBarItem` として描画し、`android.widget.Button` では
ありません。この描画から見て、項目の widget `class` は、ドライバーの class から trait へのマッピング
（[`_norm_class`](../../bajutsu/common/drivers/adb)）が `button` trait を割り当てるものではないと見込まれます。

そうであれば、共有セレクタの要求する `button` trait は生成されません。要素は label では見つかるものの、trait で
棄却されます。決定性の原則のとおり、中途半端に一致しただけの要素をタップするのではなく、run が失敗します。
この見込みの当否は、修正の設計に入る前に、作業項目 1 で実機の `uiautomator dump` を使って確認します。

その代償は具体的です。[BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci-ja.md) の Android e2e レーンは、`search`、`data_driven`、`relaunch`、`system`、および
Log/Notices タブのフロー（`components`、`modals`、`gestures`、`controls`、`notices`）を除外しています。
これらは共有集合の大半にあたります。Android 実機のカバレッジは、`smoke`、`firstlook`、`navigation`
（いずれも Stable タブ）にとどまります。除外されたシナリオはどれも冒頭でタブを切り替えるので、tab bar を操作
できるようになるまで 1 つも実行できません。

これはドライバー層の移植性の欠落であり、まさにプライムディレクティブ 3（アプリ非依存）が位置づける場所です。
シナリオは一度だけ記述され、どのバックエンドでも解決されなければなりません。どのアプリ側の属性がセレクタを
満たすかは、常にドライバーの内側に置かれ、シナリオには置かれません。iOS が `{ label, traits: [button] }` で
到達するタブに Android が到達できないのは、共有シナリオではなく adb ドライバーの欠落です。

修正は決定性の契約を保たなければなりません。曖昧なタブの一致は最初の候補をタップするのではなく失敗し、生の
座標タップに頼る修正もしません。

## 詳細設計

作業は、まず実機のツリーの事実に立脚し、次にドライバーを直し、最後にその修正が解放するカバレッジを回収します。
触れるのは adb ドライバーと showcase の e2e 配線です。共有シナリオは変更しません（そこが要点です）。どの経路にも
LLM を追加しません。

### 作業分解 (MECE)

1. **実機で tab bar のツリーを診断する。** Compose（`NavigationBarItem`）と Views の showcase tab bar で
   `uiautomator dump` を採取します。Views の tab bar は、`MainActivity.kt` のとおり `LinearLayout` に並べた
   `android.widget.Button` です。各タブ項目がどのチャネル（`class`、`text`、`content-desc`、`selected`、
   `clickable`）を露出するかを、正確に確定します。マッピングの判断は、Compose がどう平坦化するかの想定ではなく、
   実際のツリーに立脚させます。
2. **adb ドライバーでバックエンド共通のタブセレクタを解決する。** `{ label, traits: [button] }` を、adb
   バックエンドで正しいタブ項目に解決させます。XCUITest が各タブを label で指定できる button として露出するのに
   倣います。修正はドライバーの正規化（trait/label のマッピング）に置き、アプリ非依存とし、showcase 専用の
   場合分けは設けません。曖昧さは fail-fast のままにします。1 つのセレクタに 2 つのタブが一致したら、最初の
   1 つをタップせず例外にします。
3. **非対称な Android の両ツールキットをカバーする。** 2 つのツールキットは tab bar を異なる形で描画します。
   Views は素の `android.widget.Button` を `LinearLayout` に並べており、`_norm_class` はこれをそのまま `button`
   trait に写像します。そのため Views は、現状すでに `{ label, traits: [button] }` を満たしている可能性が高いです。
   作業項目 1 の診断でそれを実機で確認し、この項目では、Compose 向けの修正が Views を退行させないことを検証します。
   修正が実際に対象とするのは、Compose の `NavigationBarItem` です。残る差分があれば、文書化して明示的にスコープ外
   とします。
4. **ブロックされていたシナリオを e2e レーンへ戻す。** tab bar を操作できるようになったら、除外していた共有
   シナリオを、[`demos/showcase/android/Makefile`](../../demos/showcase/android/Makefile) の `E2E_SCENARIOS` へ、
   実機で通るものから順に戻します。まず `search`、`data_driven`、`relaunch`、`system` です。続いて Log/Notices の
   フローを、CI エミュレータのソフトウェア描画のタイミング次第で戻します。この作業が [BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci-ja.md) の Unit 5 を
   解消します。
5. **ドライバー適合スイートにタブ移動を追加する。** ドライバー適合の契約
   （[BE-0114](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite-ja.md)）に、tab bar 移動の
   ケースを加えます。この能力を showcase レーンで暗黙に示すだけでなく、バックエンドをまたいで検査するためです。

## 検討した代替案

- **Android だけ起動時のタブショートカットを残す。** 却下します。理由は 2 つあります。1 つ目は、[BE-0107](../BE-0107-showcase-tab-navigation-no-launch-shortcut/BE-0107-showcase-tab-navigation-no-launch-shortcut-ja.md) が
  取り除いたフィクスチャの忠実性の欠落を、そのまま復活させることです。Log タブへ直接起動し、ユーザーが行う
  タブ切り替えを一切試さない Log タブ用シナリオになります。2 つ目は、共有集合で Android を iOS から分岐させる
  ことです。これはアプリ/バックエンド固有の例外であり、プライムディレクティブ 3 が禁じます。
- **showcase のタブ項目に明示的な id を与え、共有シナリオを id ベースのタブタップに切り替える。** 却下します。
  共有シナリオがタブへ `{ label, traits: [button] }` で到達するのは、まさに 1 つのシナリオが iOS と Android の
  双方を駆動するためです。セレクタを id に変えると、シナリオがバックエンドごとに分岐し、バックエンド横断の保証が
  弱まります。変えるべき層はドライバーであってシナリオではありません。
- **tab bar を座標で幾何的にタップする。** 却下します。run の経路はセレクタしか解決しません（DESIGN「決定性優先」）。
  生の座標タップは指定可能な対象を持たず、「曖昧なセレクタは失敗する」契約を壊します。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 実機で Compose / Views の tab bar ツリーを `uiautomator dump` で診断する。
- [x] adb ドライバーで `{ label, traits: [button] }` をタブ項目に解決する（曖昧さは fail-fast）。
- [x] 両ツールキットをカバーする（Views の素の `android.widget.Button` が既に解決することを確認し、Compose 向け修正が Views を退行させないことを検証する）。
- [x] 除外していた共有シナリオを Android e2e レーンへ戻す（[BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci-ja.md) Unit 5）。
- [x] ドライバー適合スイートにタブ移動のケースを追加する（[BE-0114](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite-ja.md)）。

### ログ

- 2026-07-10 — ローカルの arm64 エミュレータ（API 34）で units 1-5 を実装しました。**診断**（unit 1）：
  Compose の `NavigationBarItem` は、自前の text を持たない *clickable* な `android.view.View` として
  dump され、キャプションは子の `TextView` にあります。つまりタップ対象のノードには、共有セレクター
  が必要とするチャネルがどちらもありません（class は `view`、自前の label は空）。動機で述べた「label は
  項目ノードに乗る」という見込みは、trait だけでなく label のチャネルでも外れていました。Views は各タブを
  自前の text を持つ素の clickable な `android.widget.Button` として描画し、現状のまま解決できます。
  **ドライバー修正**（units 2-3、`bajutsu/drivers/adb.py`）：`clickable` なノードは `button` trait を
  持ち（class で `android.widget.Button` に対応づいたノードを二重に付けないようガードします）、自前の
  `text`/`content-desc` を持たない clickable なノードは子孫の text から label を導出します。これにより
  Compose のタブは iOS と同じ形で `{ label, traits: [button] }` に解決し、Views は影響を受けず、
  非インタラクティブなコンテナは label を持たないままです。曖昧さは fail-fast のままです（子の
  `TextView` は label を共有しますが button trait を持たないため、一致は一意です）。**シナリオ**
  （unit 4、[BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci-ja.md) Unit 5）：`search`・`data_driven`・`relaunch`・`system` を
  `demos/showcase/android/Makefile` の `E2E_SCENARIOS` へ戻し、いずれも実機で確認しました。`components`
  と `modals` はローカルのハードウェアエミュレータでは通りますが、5 秒のシート表示待ちが CI の x86_64
  ソフトウェアレンダリングで超過する恐れがあり（共有シナリオはバックエンドごとに調整できません）、
  `gestures`（マルチタッチ、[BE-0210](../BE-0210-android-actuation-fidelity/BE-0210-android-actuation-fidelity-ja.md)）・`controls`（segmented control の value）・`notices`（深い
  スクロール）は tab bar とは無関係の理由で失敗するため、いずれも [BE-0007](../BE-0007-android-backend/BE-0007-android-backend-ja.md) のフォローアップとして保留
  します。**適合スイート**（unit 5、[BE-0114](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite-ja.md)）：`test_label_and_trait_selector_resolves_a_button` を
  追加し、`{ label, traits: [button] }` の解決をバックエンド横断の契約不変条件として固定しました（web
  ハーネスは button trait を持つシードを `<button>` として描画するようにしました）。Android の golden
  baseline（`lists_android.json`）は再録しました。`stable.refresh` はアクセシブルネーム「Refresh」と
  button trait を、カタログの行は button trait を得ます。いずれもドライバー修正の帰結です。Python
  ゲートは green、実機の adb レーンと golden 実行はローカルエミュレータで確認しました。
- 2026-07-11 — レビューのフォローアップ（PR #901）：`clickable` → `button` マッピングの意図的な副作用を
  文書化しました。`crawl.TAP_TRAITS` と `doctor.ACTIONABLE_TRAITS` はどちらも `button` を見るため、
  Android では id を持つ `Modifier.clickable` のラッパー（リストの行、カード、ディスミス用のオーバーレイ）が、
  タブ項目だけでなく crawl のタップ候補になり、doctor の id カバレッジの分母にも数えられるようになりました。
  これは意図した挙動で（clickable なノードはタップ可能なので、正当な actionable です）、Android の
  crawl/doctor の精度をむしろ高めます。将来 crawl を調整するときは、候補集合が広がっていることを前提に
  してください。`test_android_clickable_trait_is_actionable` で固定しています（id を持つ
  clickable な `FrameLayout` は両者で actionable、非 clickable なものは対象外。crawl は依然 id を要求するため、
  id の無い汎用ラッパーは候補外のままです）。あわせて `_derived_label` に、派生ラベルへ畳むのは `text` だけで
  （value チャネルである `content-desc` は畳まない）意図的な制限であることを注記しました。ドキュメントと
  テストのみで、挙動の変更はありません。

## 参考

[BE-0007 — Android バックエンド](../BE-0007-android-backend/BE-0007-android-backend-ja.md)、
[BE-0208 — CI での Android 実機 e2e](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci-ja.md)、
[BE-0107 — showcase の全タブへナビゲーションで到達する](../BE-0107-showcase-tab-navigation-no-launch-shortcut/BE-0107-showcase-tab-navigation-no-launch-shortcut-ja.md)、
[BE-0114 — ドライバー適合スイート](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite-ja.md)、
[`bajutsu/drivers/adb.py`](../../bajutsu/common/drivers/adb)、
[`demos/showcase/android/compose/.../RootScreen.kt`](../../demos/showcase/android/compose/src/main/java/com/bajutsu/showcase/compose/RootScreen.kt)
