[English](BE-0113-design-doc-realignment.md) · **日本語**

# BE-0113 — DESIGN.md を現状の実装に合わせる

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0113](BE-0113-design-doc-realignment-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0113") |
| 実装 PR | [#565](https://github.com/bajutsu-e2e/bajutsu/pull/565) |
| トピック | コントリビューターワークフロー |
| 関連 | [BE-0010](../BE-0010-update-scope-statement/BE-0010-update-scope-statement-ja.md), [BE-0027](../BE-0027-mock-server-external/BE-0027-mock-server-external-ja.md), [BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend-ja.md) |
<!-- /BE-METADATA -->

## はじめに

`DESIGN.md` は冒頭で自らを「設計確定版」と名乗りますが、記述のいくつかは実装に遅れています。本項目は
次の3つを行います。

- 冒頭の位置づけを**設計判断とその理由の記録**に改め、現状の実装状態は `docs/ja/architecture.md` を
  見るよう読者を導きます。
- 後述の3点の乖離を修正または注記します。
- 同じ種類のずれが黙って再発しないよう、運用規範を加えます。

変更は文書ですが、追跡する項目に値します。`DESIGN.md` は基盤となる文書であり、`pyproject.toml` の
`readme = "DESIGN.md"` を通じて、パッケージが公開する説明文にもなっているからです。正確さの及ぶ範囲は、
リポジトリの外にも広がります。

## 動機

実装状態の source of truth は `docs/ja/architecture.md` であり、この役割分担は意図されたものです。
しかし `DESIGN.md` 自身は、そう述べていません。現状は architecture.md を見るよう導かないまま、設計確定版
として振る舞います。両者が食い違ったとき、読者はどちらを信じるべきかを文書から判断できません。`main` に
対して確認できた乖離は3点です。

1. **ネットワーク証跡の取得元（§3.2、§9）。** DESIGN.md は、単一の外部**モックサーバ**を、ネットワークを
   モックする機構と `network` 証跡源の両方として説明します。
   [BE-0027](../BE-0027-mock-server-external/BE-0027-mock-server-external-ja.md) がこの外部モックサーバを
   棚上げし、実装はシナリオ内の `mocks`（in-protocol stubs）へ移りました。
2. **モジュール構成（§4）。** 構成図はフラットなファイル配置（`orchestrator.py`、`scenario.py` など）の
   ままです。現行のパッケージ構造（`serve/`、`crawl`、`mcp/` ほか、約30,000行）とは一致しません。
3. **backend の状態（§3）。** 図は XCUITest backend を「(将来)」と記していますが、
   [BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend-ja.md) は進行中です。

いずれも設計の誤りではなく、古びです。直しは、DESIGN.md に自らの役割を正直に述べさせ、3点を整合させる
ことです。何かを設計し直すわけではありません。

一方で、挙動を変えるコントリビュータに DESIGN.md や `docs/ja/architecture.md` も合わせて直すよう促すものは、
今のところありません。この一巡を終えても、同じ3種類のずれは再発しやすいままです。直しには、一度きりの
修正だけでなく、再発を防ぐ規範も含めるべきです。

## 詳細設計

作業は、次の6つの作業項目に MECE に分解できます。後半の「機械的に検査できる成果」と
「プライムディレクティブとの整合」は成果条件の整理であり、追加の作業項目ではありません。
`DESIGN.md` は日本語で書かれているため、すべての編集は
[`japanese-tech-writing`](../../.apm/skills/japanese-document-writing/SKILL.md) スキルに従います。

### 1. 冒頭の位置づけを改める

冒頭のステータス行を変えます。DESIGN.md が設計判断とその理由を記録するものであること、現状の実装状態の
source of truth は `docs/ja/architecture.md` であることを、はっきり述べます。「どちらの文書を信じれば
よいか」という曖昧さを、冒頭で一度に解消します。

### 2. ネットワーク証跡の取得元を整合させる（§3.2、§9）

外部モックサーバの説明を、実際に入ったシナリオ内 `mocks`（in-protocol stubs）を反映するよう修正または
注記します。外部サーバが棚上げされた理由として、[BE-0027](../BE-0027-mock-server-external/BE-0027-mock-server-external-ja.md) を挙げます。

### 3. モジュール構成を整合させる（§4）

構成図を現行のパッケージ配置に更新するか、注記に置き換えます。注記は、配置が例示であること、権威ある
現行の構造は `docs/ja/architecture.md` が持つことを述べます。DESIGN.md が、また古びる構造の
スナップショットではなく判断の記録であり続けるほうを選びます。

### 4. backend の状態を整合させる（§3）

XCUITest backend の「(将来)」という表示を、[BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend-ja.md) が進行中であることを反映するよう更新し、[BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend-ja.md) を
挙げます。

### 5. さらなる乖離を掃く

上記の編集のついでに、ほかに遅れている記述がないかを、範囲を限って一巡します。見つけた記述は、同じ変更の
なかで修正または注記します。全面的な書き直しには広げません。

### 6. 再発を防ぐ規範を加える

[`CLAUDE.md`](../../AGENTS.md) の Conventions に一文を加えます。`docs/` と `docs/ja/` を挙動変更時に
両方更新するという既存の規範と並べます。DESIGN.md または `docs/ja/architecture.md` が述べる挙動を変える
PR は、同じ変更のなかで該当する文書も更新しなければならない、という内容です。

この規範は CI のゲートにできません。ある段落が現在の挙動を今も記述しているかの判定には、コードと散文を
突き合わせる意味理解が要り、それは `run` や CI の verdict 経路に LLM を置くことになります
（プライムディレクティブ1）。規範はレビュー時のものとして置きます。並べて置く既存の規範と同じです。

### 機械的に検査できる成果

本項目は文書であり、挙動の表明は持ちません。ゲートは、`make check` にすでにある、ドキュメントと
ロードマップのリンク整合と書式の検査
（[BE-0096](../BE-0096-docs-roadmap-link-integrity/BE-0096-docs-roadmap-link-integrity-ja.md)）です。
編集後も `make check` は緑のままで、両言語のリンクは保たれます。文章の正しさはレビューの判断であって、
機械の verdict ではありません。テストに見せかけず、そのまま述べます。

### プライムディレクティブとの整合

本項目は文書のみです。コードも LLM もなく、`run` や CI の verdict 経路には何も置きません。ディレクティブ
を間接的に強めます。ディレクティブについての古い説明（棚上げされた外部モックサーバ）を取り除くことで、
決定性と証跡が今どう働くかについて、読者を誤らせる余地を減らします。

## 検討した代替案

- **DESIGN.md をそのままにし、architecture.md に頼る。** 却下します。無条件の「設計確定版」という主張は、
  実際に読者を誤らせます。ネットワーク、構成、backend の記述が古いという合図を、文書から受け取れない
  からです。乖離の代償は、新しい読者のたびに支払われます。
- **DESIGN.md を削り、すべてを architecture.md に畳み込む。** 却下します。DESIGN.md の価値は**理由**、
  すなわち設計判断とその根拠にあります。状態を記す architecture.md は、それを持ちません。両方を残し、
  DESIGN.md の役割を明示します。
- **DESIGN.md を全面的に書き直す。** 範囲過大として却下します。冒頭の位置づけの改めと3点の整合で足ります。
  書き直すと、文書の本当の値打ちである判断の履歴を捨てる危険があります。
- **規範ではなく、CI で古びを自動検出する。** 却下します。DESIGN.md の記述が実装と一致し続けているかの
  確認には、アサーションでは表せない意味理解が要ります。それは `run` や CI の verdict 経路に LLM を置く
  ことになり、プライムディレクティブ1が禁じることそのものです。この安全策として実現可能な形は、
  レビュー時の規範です。
- **規範を加えず、3点の乖離だけを直す。** 却下します。挙動を変える将来のコントリビュータに、DESIGN.md や
  architecture.md も合わせて直すよう促すものがなければ、同じ種類のずれは再発します。本 PR は、くり返される
  一度きりの修正の1つで終わってしまいます。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 冒頭の位置づけを改める（設計判断の記録とし、状態は architecture.md を指す）
- [x] ネットワーク証跡の取得元（§3.2、§9）をシナリオ内 `mocks` に整合させ、[BE-0027](../BE-0027-mock-server-external/BE-0027-mock-server-external-ja.md) を挙げる
- [x] モジュール構成（§4）を現行のパッケージ構造に整合させる（または architecture.md が権威と注記する）
- [x] backend の状態（§3）を整合させる。XCUITest は進行中（[BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend-ja.md)）
- [x] さらなる乖離を範囲を限って掃き、同じ変更のなかで修正 / 注記する
- [x] 挙動変更時に DESIGN.md / architecture.md の更新を求める規範を CLAUDE.md に加える

## 参考

- [DESIGN.md](../../docs/concepts.md)（本項目が合わせ直す文書。`pyproject.toml` の `readme = "DESIGN.md"` を通じて、パッケージが公開する説明文でもあります）
- [architecture.md](../../docs/internals/architecture.md)（DESIGN.md が委ねるべき、実装状態の source of truth）
- [CLAUDE.md](../../AGENTS.md)（既存の bilingual ドキュメント規範と並べて、再発防止の規範を加える先）
- [BE-0027](../BE-0027-mock-server-external/BE-0027-mock-server-external-ja.md)（外部モックサーバが棚上げされ、シナリオ内 `mocks` に置き換わった理由）
- [BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend-ja.md)（「将来」ではなくいま進行中の XCUITest backend）
- [BE-0010](../BE-0010-update-scope-statement/BE-0010-update-scope-statement-ja.md)（前例：スコープ記述を現実に合わせ直した文書項目）
- [BE-0096](../BE-0096-docs-roadmap-link-integrity/BE-0096-docs-roadmap-link-integrity-ja.md)（本変更が緑に保つべき、ドキュメントとリンク整合のゲート）
