[English](BE-0338-codegen-visual-scenario-keyed.md) · **日本語**

# BE-0338 — iOS の codegen ジョブと visual ジョブをシナリオ単位で絞り込む

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0338](BE-0338-codegen-visual-scenario-keyed-ja.md) |
| 提案者 | [@hirosassa](https://github.com/hirosassa) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0338") |
| 実装 PR | [#1439](https://github.com/bajutsu-e2e/bajutsu/pull/1439) |
| トピック | コントリビューターワークフロー |
| 関連 | [BE-0322](../BE-0322-e2e-scenario-scoped-filter/BE-0322-e2e-scenario-scoped-filter-ja.md) |
<!-- /BE-METADATA -->

## はじめに

[BE-0322](../BE-0322-e2e-scenario-scoped-filter/BE-0322-e2e-scenario-scoped-filter-ja.md) が導入したシナリオ単位のエンドツーエンド（E2E）絞り込みを、意図的に対象外とされた 2 つの iOS ジョブ、`codegen` と `visual` にも広げます。

[BE-0322](../BE-0322-e2e-scenario-scoped-filter/BE-0322-e2e-scenario-scoped-filter-ja.md) は、変更が影響しうる実機ジョブだけを起動します。シナリオファイルだけに閉じた変更では、変更されたシナリオを宣言するジョブだけが走り、macOS レーン全体は走りません。この絞り込みは、ワークフローから宣言シナリオを読み取れるフィーチャージョブにだけ適用されます。`codegen` ジョブと `visual` ジョブは、関連する変更すべてで起動したままです。この 2 つは、走らせるシナリオを、絞り込みが読むワークフローの入力ではなく `Makefile` のターゲットで宣言しているからです。

本項目は、[BE-0322](../BE-0322-e2e-scenario-scoped-filter/BE-0322-e2e-scenario-scoped-filter-ja.md) を安全にしている性質を損なわずに、この 2 つのジョブを同じ絞り込みの対象にします。その性質とは、ジョブとシナリオの対応表が各ジョブの実際の実行内容から導かれ、ジョブが走らせないシナリオを走らせると主張できないよう機械的に検証されていることです。

結果として、どちらのジョブも走らせないシナリオだけを変えたときに、10 倍課金の macOS シミュレータを 2 台起動する無駄がなくなります。どちらかのジョブが壊しうる変更では、従来どおりそのジョブが走ります。

## 動機

iOS の E2E レーンは、実機ジョブを、Linux の 10 倍のコストがかかる macOS ランナー上で走らせます。そのため、理由なく起動するジョブは 1 つずつが直接のコストです。

レーンは必須の集約チェック（`E2E (iOS)`）で守られており、報告されない必須チェックはマージをブロックします。したがってレーンをワークフローのトリガーで止めることはできません。レーンはプルリクエストごとに起動し、[`scripts/e2e_changes.py`](../../scripts/e2e_changes.py) がどのジョブを実際に走らせるかを決めます。

[BE-0322](../BE-0322-e2e-scenario-scoped-filter/BE-0322-e2e-scenario-scoped-filter-ja.md) は、この判定をレーン全体の単一の真偽値から、ジョブが読む 3 つの出力へと精密化しました。

- `relevant`：課金対象のジョブを 1 つでも走らせるか。
- `shared`：どのシナリオにも影響しうるドライバやランナーのコードへの変更で、レーン全体を起動する。
- `affected`：シナリオだけの変更が到達した、シナリオ単位ジョブの JSON 配列。

`run` のようなフィーチャージョブは、`relevant` が真で、かつ `shared` が真かそのジョブが `affected` に載っているときに走ります。ジョブのどのシナリオも変えていない、シナリオだけの変更では、そのジョブは対象から外れます。

`codegen` ジョブと `visual` ジョブは、この絞り込みに到達しません。どちらも `relevant` が真であるだけで走るため、関連する変更はすべて両方を起動します。どちらのジョブも走らせないシナリオだけを変えた場合も同様です。

- `codegen` ジョブは、`components.yaml`（`make -C demos/showcase ui-test`）から、ネイティブ XCUITest をビルドして走らせます。あわせて、`text_editing.yaml`、`gestures.yaml`、`gestures_multitouch.yaml`、`codegen_extra.yaml` の 4 つのカバレッジシナリオも走らせます（`make ui-test-coverage`）。
- `visual` ジョブは、コミット済みのピクセル視覚回帰テスト（VRT）を `visual/visual_ios.yaml` に対して走らせます（`make e2e-visual`）。

たとえば、どちらのジョブも走らせない `smoke.yaml` を変えても、両方がシミュレータを起動してネイティブテストを再ビルドします。変更が影響しえない作業です。

[BE-0322](../BE-0322-e2e-scenario-scoped-filter/BE-0322-e2e-scenario-scoped-filter-ja.md) がこの 2 つのジョブに手を伸ばさなかった理由は、その絞り込みを安全にしている性質そのものです。[BE-0322](../BE-0322-e2e-scenario-scoped-filter/BE-0322-e2e-scenario-scoped-filter-ja.md) の対応表は、各ジョブが共有アクション `bajutsu-e2e` にすでに渡している `scenarios:` 入力から読まれます。対応表は、ジョブ自身による実行内容の宣言であり、そこから乖離しません。

`codegen` ジョブと `visual` ジョブは、代わりに `demos/showcase/Makefile` のターゲットでシナリオを宣言しています。ワークフローだけを読む [`job_scenario_map`](../../scripts/e2e_changes.py) は、このターゲットを一切見ません。したがって [BE-0322](../BE-0322-e2e-scenario-scoped-filter/BE-0322-e2e-scenario-scoped-filter-ja.md) からは、この 2 つは何も宣言しないディメンションジョブに見えます。何も宣言しないジョブは、安全側に倒す過剰選択として、関連する変更すべてで走らなければなりません。

この 2 つを絞り込む価値があるのは、対応表を、今日アクション入力に結び付いているのと同じ強さで `Makefile` の実体に結び付けられる場合だけです。`Makefile` の編集が黙って古くしうる手書きのシナリオ一覧は、実際に走らせる変更からジョブを外してしまいます。変更が壊しうるジョブをスキップするこの挙動こそ、[BE-0322](../BE-0322-e2e-scenario-scoped-filter/BE-0322-e2e-scenario-scoped-filter-ja.md) の設計が防ぐために存在する fail-closed 違反です。

## 詳細設計

作業は、`codegen` ジョブと `visual` ジョブのシナリオを、それらが名指しされる唯一の場所である `Makefile` のターゲットからジョブへ対応づけることです。その対応づけを、乖離しないよう機械的に検証したうえで、フィーチャージョブがすでに使うシナリオ単位の条件に 2 つのジョブを載せます。以下の内訳は、*進捗* の 1 ボックスにつき 1 ユニットに対応します。

- **`Makefile` からの実体取得（ユニット 1）**：ディメンションジョブごとに、その `Makefile` ターゲットが実際に codegen または実行するシナリオファイルを抽出するリーダーを追加します。`codegen` では `components.yaml` と 4 つのカバレッジシナリオ、`visual` では `visual/visual_ios.yaml` です。リーダーはコミット済みのターゲットのレシピを解析します。集合はレシピの写しではなく、レシピ自体に追随します。

- **乖離ガード（ユニット 2）**：`e2e_changes` のテストスイートに、テストを 1 つ追加します。ワークフローが `codegen` と `visual` のそれぞれに対応づけるシナリオ集合が、その `Makefile` ターゲットの走らせる集合（ユニット 1）と等しいことを表明するテストです。このテストは、絞り込みが [BE-0322](../BE-0322-e2e-scenario-scoped-filter/BE-0322-e2e-scenario-scoped-filter-ja.md) の不変条件を保つための要です。`Makefile` の編集がどちらかのターゲットからシナリオを足したり減らしたりした日には、対応づけも一緒に動かない限り、テストが `make check` を落とします。このテストがなければ、対応づけは [BE-0322](../BE-0322-e2e-scenario-scoped-filter/BE-0322-e2e-scenario-scoped-filter-ja.md) が禁じる乖離そのものです。このテストがあれば、対応づけはアクション入力の対応表と同じくらい実体に縛られます。

- **シナリオの対応づけ（ユニット 3）**：`e2e_changes.py` に、`codegen` と `visual` が `Makefile` で宣言するシナリオを、`affected` の計算がすでに使うジョブとシナリオの対応表へ畳み込ませます。これにより、どちらかのシナリオへの変更が、そのジョブを `affected` に載せます。モジュールの docstring は、今日 `codegen` / `conformance` / `visual` を、関連する変更すべてで走るディメンションジョブとして記録しています。この docstring を、シナリオ単位になった 2 つのジョブの新しい規則を述べるよう更新します。

- **ジョブの配線（ユニット 4）**：[`ios-e2e.yml`](../../.github/workflows/ios-e2e.yml) の `codegen` と `visual` の `if:` を、`needs.changes.outputs.relevant == 'true'` から、フィーチャージョブが使うシナリオ単位の形へ変えます。`relevant` かつ（`shared` または `contains(fromJSON(… affected), '<job>')`）の形です。各ジョブは、共有コードの変更、または自分のシナリオへの変更で走り、それ以外では外れます。

- **ドキュメント（ユニット 5）**：どのジョブが変更で起動するかを説明する日英の CI ドキュメントを更新し、本項目と [BE-0322](../BE-0322-e2e-scenario-scoped-filter/BE-0322-e2e-scenario-scoped-filter-ja.md) を双方向にリンクします。

`conformance` はディメンションジョブのままです。シナリオの部分集合ではなく、ドライバ適合性ハーネス全体を駆動します。絞り込みの鍵にできるシナリオを宣言していないので、関連する変更すべてで走り続けなければなりません。

本項目は iOS 専用です。Android と web のレーンは、ジョブをシナリオで絞っていません。その `codegen` と `visual` に相当するものは、シナリオ単位ジョブを持たないレーンについて [BE-0322](../BE-0322-e2e-scenario-scoped-filter/BE-0322-e2e-scenario-scoped-filter-ja.md) が定めるレーン全体の挙動に、すでにフォールバックしています。

## 検討した代替案

**乖離ガードなしでワークフローにシナリオを宣言する。** 各ジョブに素朴な `scenarios:` 一覧を足し、今日と同じく読むだけなら、`Makefile` パーサーもなく、はるかに少ないコードでジョブを絞れます。この案は、[BE-0322](../BE-0322-e2e-scenario-scoped-filter/BE-0322-e2e-scenario-scoped-filter-ja.md) の設計が取り除いた乖離を呼び戻すため却下します。一覧と `Makefile` ターゲットは、同じ事実の独立した 2 つの写しになります。あるターゲットのシナリオを変える `Makefile` の編集が、一覧を黙って古くし、走らせる変更からジョブを外します。乖離ガード（ユニット 2）こそが、この絞り込みを安全に足せる理由のすべてです。

**ワークフローから `Makefile` ターゲットへシナリオ一覧を渡す。** シナリオを `make` 変数（`make ui-test SCENARIOS=…`）として渡せば、ワークフローの宣言がターゲットの走らせる実際の入力になります。宣言が生きたアクション入力を裏付けるフィーチャージョブと、揃います。より整った最終形ですが、今日シナリオをレシピ内に名指ししている `ui-test`、`ui-test-coverage`、`e2e-visual` のレシピを作り直す必要があります。これらのレシピはローカルでも走るため、リーダーとガードによる案よりも影響範囲とリスクが大きくなります。絞り込み自体が入ったあとの、望ましい後続作業として記録します。

**`codegen` と `visual` をディメンションジョブのままにする。** 現状は、関連する変更すべてで両方を起動します。却下する理由は 2 つあります。乖離ガードが対応づけを `Makefile` に縛れば、絞り込みは安全だと示せます。また、この 2 つはシミュレータを起動しネイティブテストをビルドする、レーン随一の高コストのジョブであり、無駄な起動を取り戻す価値があります。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] ユニット 1 — `codegen` と `visual` のシナリオ集合を取る `Makefile` 実体リーダー。
- [x] ユニット 2 — 対応づけを `Makefile` ターゲットに縛る乖離ガードのテスト。
- [x] ユニット 3 — `e2e_changes.py` で 2 つのジョブのシナリオを対応づけ、docstring を更新。
- [x] ユニット 4 — `codegen` と `visual` の `if:` をシナリオ単位の条件へ配線。
- [x] ユニット 5 — 日英の CI ドキュメントと [BE-0322](../BE-0322-e2e-scenario-scoped-filter/BE-0322-e2e-scenario-scoped-filter-ja.md) との相互リンク。

## 参考

- [BE-0322 — シナリオ単位の E2E 絞り込み](../BE-0322-e2e-scenario-scoped-filter/BE-0322-e2e-scenario-scoped-filter-ja.md)
  — 本項目が広げる絞り込みであり、`relevant` / `shared` / `affected` 出力と、乖離しない不変条件の出所。
- [`scripts/e2e_changes.py`](../../scripts/e2e_changes.py) — `changes` ジョブの判定モジュール。
  `job_scenario_map` と `affected` の計算を含みます。
- [`.github/workflows/ios-e2e.yml`](../../.github/workflows/ios-e2e.yml) — 本項目がシナリオで絞り込む
  `codegen` ジョブと `visual` ジョブを持つ iOS レーン。
- [`demos/showcase/Makefile`](../../demos/showcase/Makefile) — 各ジョブの走らせるシナリオを名指しする
  `ui-test`、`ui-test-coverage`、`e2e-visual` の各ターゲット。
