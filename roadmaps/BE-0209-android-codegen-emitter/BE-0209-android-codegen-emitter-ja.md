[English](BE-0209-android-codegen-emitter.md) · **日本語**

# BE-0209 — Android codegen エミッタ（Espresso / UI Automator）

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0209](BE-0209-android-codegen-emitter-ja.md) |
| 提案者 | [@hirosassa](https://github.com/hirosassa) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0209") |
| 実装 PR | [#854](https://github.com/bajutsu-e2e/bajutsu/pull/854) |
| トピック | codegen 網羅性 |
| 関連 | [BE-0007](../BE-0007-android-backend/BE-0007-android-backend-ja.md), [BE-0083](../BE-0083-codegen-emitter-unification/BE-0083-codegen-emitter-unification-ja.md) |
<!-- /BE-METADATA -->

## はじめに

Bajutsu はシナリオを、2 つのターゲットのネイティブテストにトランスパイルします。ターゲットは、
iOS 向けの XCUITest と web 向けの Playwright です。
`bajutsu/codegen_emit.py` の `EMIT_TARGETS = ("xcuitest", "playwright")` がこれを定めます。Android バックエンド
（[BE-0007](../BE-0007-android-backend/BE-0007-android-backend-ja.md)）には codegen ターゲットが
ありません。そのため、シナリオをネイティブの Android テストとして出力できません。

本項目は、3 つ目のターゲットとして Android エミッタ（Kotlin、Espresso または UI Automator）を
追加します。iOS と Android の同等性のギャップのうち、codegen 側を埋めます。

## 動機

[BE-0083](../BE-0083-codegen-emitter-unification/BE-0083-codegen-emitter-unification-ja.md) は、
共通のシナリオ walk をすでに抽出しています。新しいエミッタは、ターゲット固有の行構文だけを供給
すれば済みます。[BE-0083](../BE-0083-codegen-emitter-unification/BE-0083-codegen-emitter-unification-ja.md) は、動機となる 3 つ目のエミッタとして「Android codegen ターゲットの追加」
を名指ししていました。統合の作業は済んでいます。本項目は、小さく構造的な残りです。新しい走査では
なく、既存の walk の上に載る行単位のエミッタを作ります。

codegen は決定論的で LLM を使わない経路で、シナリオからソースへの構造的なマッピングです。
`run`/CI ゲートの外にとどまり、prime directive の枠内に収まります。

## 詳細設計

### ターゲットの方言

Espresso（`onView(withId(...)).perform(...)`）と UI Automator
（`device.findObject(By.res(...)).click()`）がどちらも候補です。

UI Automator は、adb ドライバの座標／id モデルに、より直接的に対応します。アプリをプロセス外から
ブラックボックスとして見る視点も、ドライバと共通です。バックエンドが実際に行っていることの
近い双子です。Espresso は、既知のアプリに対するインストルメンテーションテストとして、より自然に
読めます。

方言の選択が、ここでの唯一の設計判断です。エミッタを実装する時点で決めます。

### 作業分解（MECE）

1. **方言を選ぶ**（UI Automator か Espresso か）。根拠を記録します。
2. **行単位のエミッタ**（`bajutsu/codegen_espresso.py`、あるいは UI Automator にちなんだ名前の
   モジュール）を、[BE-0083](../BE-0083-codegen-emitter-unification/BE-0083-codegen-emitter-unification-ja.md) の共通 walk の上に作ります。起動行、各ステップ（`tap`／`type`／
   `swipe`／system back／deeplink）、`expect` ブロックを、選んだ Kotlin の方言で出力します。
3. **セレクタのマッピング**を、`resource-id`／`text`／`content-desc` に対応させます。adb ドライバ
   自身のマッピングをなぞるので、生成されたテストはドライバと同じ方法で要素を解決します。
4. **ターゲットを登録する**。`EMIT_TARGETS` と `codegen_emit` のディスパッチに登録し、Android
   ターゲットに限定します。Playwright ターゲットが web ターゲットに限定されているのと同じです。
5. **検証**。シナリオ fixture に対する golden 出力テストを、byte-for-byte で行います。XCUITest と
   Playwright のエミッタと同じく、実機のいらない純粋な fast ゲートのチェックです。

## 検討した代替案

- **Espresso か UI Automator か**は、上記のとおり方言の判断として扱い、別項目としては切り出し
  ません。
- **Appium クライアントの codegen ターゲット（Python／Java）**は、先送りします。[BE-0007](../BE-0007-android-backend/BE-0007-android-backend-ja.md) が同じく
  先送りしている Appium アクチュエータの代替案と、対になるからです。
  最初の Android エミッタは、出荷済みの adb バックエンドのモデルに合わせます。
  そのため、UI Automator／Espresso が自然な最初のターゲットです。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 方言を選ぶ（UI Automator か Espresso か）。根拠つき。
- [x] [BE-0083](../BE-0083-codegen-emitter-unification/BE-0083-codegen-emitter-unification-ja.md) の共通 walk の上に載る行単位のエミッタ（`bajutsu/codegen_uiautomator.py`）。
- [x] `resource-id`／`text`／`content-desc` へのセレクタのマッピング。
- [x] `EMIT_TARGETS`／`codegen_emit` へのターゲット登録。Android ターゲットに限定。
- [x] 検証：シナリオに対する生成出力テスト（XCUITest と Playwright のエミッタと同じ部分文字列の
  スタイル）。実機は不要。

**方言：UI Automator（Kotlin）。** adb バックエンドは `uiautomator dump` でツリーを読み、
`resource-id`／`text`／`content-desc` をそのまま対応づけます（`drivers/adb.py`）。したがって
UI Automator のエミッタは、ドライバがすでに行っていることを忠実に逆向きにしたものになります
（`UiDevice`／`UiObject2` に対する `By.res`／`By.text`／`By.desc`）。Espresso の
`onView(withId(R.id.…))` は、文字列キーのシナリオが持たない `R` 参照を要するので、出荷済みの
バックエンドの双子としては劣ります。

- 2026-07-09: UI Automator エミッタ（`bajutsu/codegen_uiautomator.py`）を [BE-0083](../BE-0083-codegen-emitter-unification/BE-0083-codegen-emitter-unification-ja.md) の共通 walk の上に
  出荷し、`uiautomator` を `EMIT_TARGETS`／`generate_test` に登録（Android の `package` に限定）、
  `codegen` CLI の `--emit` ヘルプとターゲットヒントを更新し、serve Web UI が Android ターゲットで
  `uiautomator` を提示するようにし、`docs/codegen.md`（と ja）にターゲットを記載しました。
  `tests/test_codegen_uiautomator.py` と `tests/serve/test_http_codegen.py` でカバーしています
  （[#854](https://github.com/bajutsu-e2e/bajutsu/pull/854)）。

## 参考

[BE-0007 — Android バックエンド](../BE-0007-android-backend/BE-0007-android-backend-ja.md)、
[BE-0083 — codegen エミッタを共通のシナリオ walk の背後に統合する](../BE-0083-codegen-emitter-unification/BE-0083-codegen-emitter-unification-ja.md)、
`bajutsu/codegen_emit.py`
