[English](BE-0135-module-naming-debt.md) · **日本語**

# BE-0135 — トップレベルモジュールの命名の負債を解消する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0135](BE-0135-module-naming-debt-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0135") |
| 実装 PR | [#640](https://github.com/bajutsu-e2e/bajutsu/pull/640) |
| トピック | コードベース品質・技術的負債 |
| 関連 | [BE-0063](../BE-0063-git-config-source/BE-0063-git-config-source-ja.md)、[BE-0044](../BE-0044-scenario-provenance/BE-0044-scenario-provenance-ja.md) |
<!-- /BE-METADATA -->

## はじめに

`bajutsu/` 直下の 6 つのモジュールは、互いに名前が重複しているか、実際の役割とは違う仕事を
名前が約束しているかのどちらかです。どちらも機能上のバグではありません。各モジュールは docstring に
書かれているとおりに正しく動作します。しかし、新しいコントリビュータが名前から中身を推測すると、
外れることのほうが多くなります。本提案は、これらのモジュールを意図が伝わる名前にリネームします。

## 動機

4 つのモジュールがいずれも「environment」または「config」の何らかの一部を名乗っていますが、
その意味は互いに重なりません。

- `bajutsu/env.py`（338 行）は、`simctl` のコマンドビルダーをラップするモジュールです。
  「Command builders are pure and unit-tested. Execution goes through an injectable runner」
  （`env.py:1-5`）とあるとおり、一般的な意味での「environment」とは無関係です。実体は iOS Simulator を
  制御する面そのものです。
- `bajutsu/environment.py`（686 行）は、「Per-platform app lifecycle behind one Protocol」
  （[BE-0009](../BE-0009-cross-platform-abstractions/BE-0009-cross-platform-abstractions-ja.md) Phase 0）です。プラットフォームごとにアプリを新しい起動済み状態へ持っていく
  `Environment` Protocol を持ちます（`environment.py:1-11`）。`type: ignore` によるライフサイクルの
  エスケープが集中している箇所でもあります。そのため、将来のフォローアップ項目として想定している
  「backend のライフサイクルを型システムに載せる」（TBD）でも、手を入れる可能性があります。
- `bajutsu/dotenv.py`（55 行）は、「Minimal .env loader: read KEY=VALUE lines into the
  environment」（`dotenv.py:1`）です。`.env` ファイルのシークレットを `os.environ` に読み込みます。
- `bajutsu/config_source.py`（243 行）は、「Acquire a config (and its scenario tree) from a Git
  source」（`config_source.py:1`、[BE-0063](../BE-0063-git-config-source/BE-0063-git-config-source-ja.md)）です。`github:owner/repo` や `git+https://...` の指定から
  config を取得し、実体化します。

「環境変数の扱いはどこにあるか」「アプリの起動シーケンスはどこか」と尋ねられたコントリビュータには、
それらしい名前のファイルが 4 つあります。名前だけでは、そのうち 3 つを除外する手掛かりがありません。
中でも紛らわしいのは `env.py` と `environment.py` の組です。ファイル名の 2 文字の違いが、互いに
無関係な 2 つの関心事（simctl のコマンドと、プラットフォーム横断のライフサイクル）に対応しています。
オートコンプリートやあいまい検索で、誤ったファイルを選んでしまう典型的な原因になります。

さらに 2 つのモジュールは、本来別のモジュールが担うはずの仕事を名前として約束しています。

- `bajutsu/capture.py`（180 行）は、名前とは裏腹に、画面キャプチャやネットワークキャプチャのことでは
  ありません。`record` のアクションキャプチャであり、「proxy-actuation capture of tap / type /
  swipe」（`capture.py:1`）です。ヒットテストした座標から安定した selector を解決し、scenario の
  step を生成します。一方で「capture」は、スクリーンショット、動画、ネットワークのキャプチャを指す
  語としても、読み手が真っ先に思い浮かべる一般的な語です。この 3 つはコードベースの別の場所に別名で
  存在するので、名前だけではどの capture を指すのか決まりません。
- `bajutsu/provenance.py`（20 行）は、6 つの中で最も小さく、最も狭い役割を持つモジュールです。
  「Display grouping for the `from:` provenance field」（`provenance.py:1`、[BE-0044](../BE-0044-scenario-provenance/BE-0044-scenario-provenance-ja.md)）、つまり
  timeline とレポートが連続する同一の `from:` の値を 1 つのラベル付きグループへまとめる処理だけを
  担っています。

しかし「provenance」という語は、コードベースの他の箇所でもっと広い意味で使われています。

- 実行マニフェストの `provenance.scenarioHash`（`audit.py:351,368,374,383,393`）
- Git config source の `source_provenance()`（`config_source.py:127-128`）
- idb のバージョンのスタンプ（`idb_version.py:7,31,95`）

3 つとも一般的な意味での「provenance」であり、この 20 行のモジュールとは何の関係もありません。
これらのいずれかを探している読み手にも、まず `provenance.py` を開いてみる理由が等しくあります。
開いてみると、`from:` の表示グルーピングのヘルパーしか見つかりません。

これはオンボーディング時の負荷の負債であり（コードベース分析レポートによれば深刻度は**小**）、
機能上のバグではありません。各モジュールは内部的には正しく、冒頭の docstring もきちんと書かれて
います。コストは、目当てのモジュールではないと知るために誰かがモジュールを開くたびに、少しずつ
繰り返し支払われます。

## 詳細設計

リネームは互いに独立しており（モジュールごとに MECE）、個別のコミットとしても 1 つの PR にまとめても
着地できます。各リネームは、挙動を変えない純粋な `git mv` とインポートパスの更新です。

1. **`bajutsu/env.py` → `bajutsu/simctl.py`。** モジュールが実際にラップしている対象、すなわち
   `simctl` CLI をそのまま名前にします。`environment.py` との 2 文字違いの衝突も解消します。
2. **`bajutsu/environment.py` → `bajutsu/lifecycle.py`**（モジュール一覧を並べたときに
   `lifecycle.py` が汎用的に見えすぎる場合は `platform_lifecycle.py`）。モジュールの実際の仕事、
   すなわちプラットフォームごとの `Environment` Protocol とその実装を名前にします。この名前の決定は、
   将来のフォローアップ項目として想定している「backend のライフサイクルを型システムに載せる」
   （TBD）と調整する必要があります。その項目がこのモジュール内に `Lifecycle` という Protocol を導入
   すると、モジュール名と Protocol 名が衝突し、`bajutsu.lifecycle.Lifecycle` は読みづらい書き方に
   なります。2 つの項目のうち先に着地したほうが、もう一方の余地を残す名前を選びます。例えば、
   モジュールが `lifecycle.py` を名乗るなら Protocol は `BackendLifecycle` にします。Protocol が
   `Lifecycle` を名乗るなら、モジュールは `platform_lifecycle.py` にします。
3. **`bajutsu/dotenv.py`**：そのまま残します。「dotenv」は `.env` ファイルの慣習を指す、確立された
   固有の用語であり、他の 3 つと衝突しません。リネームすると、正確で広く通用している名前を、より
   標準的でない名前と引き換えることになります。
4. **`bajutsu/config_source.py`**：そのまま残します。「config source」は、その仕事（ある source から
   config を取得すること）を正確に名指ししています。`env.py` と `environment.py` をリネームした後は、
   衝突もありません。重なっていたのは名前に「config」が含まれているという表面上の一致だけで、
   説明と実態が食い違っていたわけではありません。
5. **`bajutsu/capture.py` → `bajutsu/record_capture.py`**（または `action_capture.py`）。モジュールが
   担う具体的な種類のキャプチャ、すなわち `record` 中のアクションの記録であることを名前にします。
   コードベースの他の箇所にあるスクリーンショット、ネットワーク、動画のキャプチャと区別できます。
6. **`bajutsu/provenance.py` → `bajutsu/from_grouping.py`**（または `provenance_display.py`）。
   モジュールの実際の狭い仕事、すなわち表示のために連続する `from:` の値をグルーピングすることを
   名前にします。コードベースの他の無関係な部分でも正当に使われている「provenance」という広い用語は、
   使いません。

ステップ 3 と 4 は「リネームしない」という結論です。それでも、MECE を満たすために、動機で挙げた
6 つのモジュールすべてを網羅する目的で含めています。検討した上でリネームは不要だと判断したことを
記録しておけば、将来の読み手が同じ疑問を再び持ち出さずに済みます。

## 検討した代替案

- **最も紛らわしい `env.py` と `environment.py` の衝突だけをリネームし、残りはそのままにする。**
  あいまい検索で誤ったファイルを選んでしまうという、最も気付きやすい間違いは解消します。しかし、
  `capture.py` と `provenance.py` が誤った仕事を約束したままになります。こちらは気付きにくい
  半分の負債です。「provenance」を検索したコントリビュータには、`provenance.py` を開くまで、
  それが目当てのファイルではないという手掛かりがありません。
- **リネームの代わりに、モジュール docstring の索引（例えば `docs/` のテーブル）を追加する。**
  導入コストは低くなりますが、コードとずれうる第 2 の情報源が増えます。さらに、ドキュメントを
  先に読まず、grep やあいまい検索でファイル名から辿るコントリビュータの助けにもなりません。
  レポートが述べている実際の失敗の形は、まさにこの後者です。
- **何もしない。** 何も壊れていない以上、最もリスクの低い選択ではあります。しかしレポートは、
  このコストを新しいコントリビュータが来るたびに繰り返し支払われるものだと明言しています。
  先送りを続ければ、一度限りのリネームのコストを避ける代わりに、このコストを払い続けることに
  なります。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] `bajutsu/env.py` → `bajutsu/simctl.py` にリネームする。
- [x] `bajutsu/environment.py` → `bajutsu/platform_lifecycle.py` にリネームする。姉妹項目の [BE-0141](../BE-0141-backend-lifecycle-protocol/BE-0141-backend-lifecycle-protocol-ja.md)（まだ提案の段階です）に `Lifecycle` という Protocol 名を残すため、素の `lifecycle.py` ではなく `platform_lifecycle.py` を選び、本項目を先に反映しました。
- [x] `bajutsu/dotenv.py` と `bajutsu/config_source.py` はリネーム不要であることを確認する（記録のみ、対応なし）。
- [x] `bajutsu/capture.py` → `bajutsu/record_capture.py` にリネームする。
- [x] `bajutsu/provenance.py` → `bajutsu/from_grouping.py` にリネームする。

ログ：

- 4 つのリネームは、挙動を変えない純粋な `git mv` とインポートパスの更新としてまとめて反映しました。
- 対応するテストファイルも名前を揃えました。`test_env.py` を `test_simctl.py` へ、`test_capture.py` を `test_record_capture.py` へ、`test_provenance.py` を `test_from_grouping.py` へ、`test_environment_seam.py` を `test_platform_lifecycle_seam.py` へ変更しています。
- 注入可能なランナーの引数名が `simctl` である `serve` の 3 ファイルでは、`simctl` モジュールを `_simctl` として別名で取り込みました。
- あわせて `docs/`（両言語）と `DESIGN.md`、および [BE-0038](../BE-0038-autonomous-crawl-exploration/BE-0038-autonomous-crawl-exploration-ja.md) にある唯一の実リンクの参照も更新しました。

## 参考

- `bajutsu/simctl.py:1-5`（旧 `bajutsu/env.py`）：モジュール docstring：`simctl` コマンドビルダーのラッパー。
- `bajutsu/platform_lifecycle.py:1-11`（旧 `bajutsu/environment.py`）：モジュール docstring：プラットフォームごとの `Environment`
  Protocol。
- `bajutsu/dotenv.py:1-7`：モジュール docstring：`.env` ローダー。
- `bajutsu/config_source.py:1-11`：モジュール docstring：Git からの config 取得（[BE-0063](../BE-0063-git-config-source/BE-0063-git-config-source-ja.md)）。
- `bajutsu/record_capture.py:1-5`（旧 `bajutsu/capture.py`）：モジュール docstring：record 時のアクションキャプチャ
  （[BE-0012](../BE-0012-action-capture-record/BE-0012-action-capture-record-ja.md)）。
- `bajutsu/from_grouping.py:1-7`（旧 `bajutsu/provenance.py`）：モジュール docstring：`from:` の表示グルーピング
  （[BE-0044](../BE-0044-scenario-provenance/BE-0044-scenario-provenance-ja.md)）。
- `bajutsu/audit.py:351,368,374,383,393`、`bajutsu/config_source.py:127-128`、
  `bajutsu/idb_version.py:7,31,95`：`provenance.py` の名前と衝突する、コードベースの
  他の箇所での無関係な「provenance」の使用。
- 関連するロードマップ項目：[BE-0063](../BE-0063-git-config-source/BE-0063-git-config-source-ja.md)
  （Git config source：`config_source.py` を名指しする項目）、
  [BE-0044](../BE-0044-scenario-provenance/BE-0044-scenario-provenance-ja.md)
  （scenario provenance：`provenance.py` を名指しする項目）。
- 2026-07-02 のコードベース分析レポート（design）に由来します。
