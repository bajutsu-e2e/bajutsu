[English](BE-0010-update-scope-statement.md) · **日本語**

# BE-0010 — スコープ文の更新

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0010](BE-0010-update-scope-statement-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0010") |
| 実装 PR | [#327](https://github.com/bajutsu-e2e/bajutsu/pull/327) |
| トピック | プラットフォーム対応 |
<!-- /BE-METADATA -->

## はじめに

マルチプラットフォーム化は、Bajutsu の戦略的なスコープを変えます。変わるのはコードだけではありません。現状のドキュメントは、Bajutsu のスコープを iOS Simulator だけに限っています（[DESIGN §1](../../docs/concepts.md)、[README](../../README.md)）。2 つ目の本格的なプラットフォームは、まず Web、続いて Android です。横断的な抽象化の作業は [BE-0009](../BE-0009-cross-platform-abstractions/BE-0009-cross-platform-abstractions-ja.md) が扱います。このプラットフォームが着地したとき、プロジェクトが宣言するスコープも合わせて動かす必要があります。本項目は、ドキュメントと位置づけの変更を意図して協調させた一手として追跡し、プロダクトの説明がコードから遅れないようにします。

## 動機

スコープ文は、読み手の期待を定め、設計の論拠を枠づけ、何が範囲内で何が範囲外かをコントリビュータに伝えます。コードが Android と Web を操作するまで育ったのに、ドキュメントが依然として「iOS Simulator 限定」を掲げているとします。プロジェクトは自らを誤って説明することになります。丁寧に論じた「なぜ iOS 限定か」の論拠も、今も当てはまる箇所へ移されず、陳腐化します。スコープの更新を独立した項目にすれば、最初の新プラットフォームに遅れて漂うことなく、同じ変更で着地させられます。

## 詳細設計

### これが引き起こすスコープ文の更新

最初の新プラットフォームが着地したら（段階 1、Web）、同じ変更で次の 4 か所を更新します。

- **[DESIGN §1](../../docs/concepts.md)** の「やること / やらないこと」：iOS Simulator 限定からマルチプラットフォームへ変えます。「実機 / クラウドデバイスファーム」の論拠は、引き続き当てはまる箇所へ移します。
- **[README](../../README.md) と [README.ja](../../README.md)**：プロダクトの一文紹介と中核原則のセクションです。
- **[architecture 実装状況](../../docs/internals/architecture.md)**：実装状況の表に新しいバックエンドを登録します。
- **docs ナビ**：[`docs/README.md`](../../docs/README.md) と [`docs/ja/README.md`](../../docs/README.md) の両方です。

### Prime directive は不変に保つ

スコープは広がりますが、prime directive は変わりません。決定性ファースト、app-agnostic、そして「AI はオーサーであり失敗の調査者であって、決して判定者にならない」という原則は、Android でも Web でも同じように適用されます。とりわけ、どの新プラットフォームも Tier-2 の run / CI ゲートに LLM（大規模言語モデル）を持ち込んではなりません。合否はどのバックエンドでも完全に決定的なままです。スコープの更新は、これらの directive を弱めてはならず、再確認するものでなければなりません。対象面は広がりますが、保証は保たれます。

## 検討した代替案

- **スコープ文を漂わせておき、後で直す。** 却下しました。コードが Web を操作するのにドキュメントが「iOS Simulator 限定」と言うプロダクトは、自らを誤って説明します。元の iOS 限定の論拠も、移し替えられず陳腐化します。更新を最初のプラットフォームの着地に結びつければ、ドキュメントとコードを誠実に保てます。
- **これらのドキュメント編集を、プラットフォーム別のバックエンド項目に畳み込む**（[BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend-ja.md)、[BE-0007](../BE-0007-android-backend/BE-0007-android-backend-ja.md)）。却下しました。スコープ変更は横断的（DESIGN、README、architecture 実装状況、docs ナビ）かつ戦略的です。独立した項目にすれば、バックエンドの実装詳細に埋もれて見失われる事態を防げます。それでいて段階 1 と同じ変更で着地させられます。

## 進捗

- [x] 出荷済み。上記の *実装 PR* を参照してください。

## 参考

- [DESIGN §1](../../docs/concepts.md)（スコープ: やること / やらないこと）
- [README](../../README.md)、[README.ja](../../README.md)
- [architecture.md](../../docs/internals/architecture.md)（実装状況）
- 関連項目: [BE-0009](../BE-0009-cross-platform-abstractions/BE-0009-cross-platform-abstractions-ja.md)（抽象のクロスプラットフォーム化）、[BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend-ja.md)（Web Playwright バックエンド）、[BE-0007](../BE-0007-android-backend/BE-0007-android-backend-ja.md)（Android バックエンド）
