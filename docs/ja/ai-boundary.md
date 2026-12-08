[English](../ai-boundary.md) · **日本語**

# Claude を使う機能と使わない機能

> 「Bajutsu のどの部分がモデルに到達し、どの部分が何も設定せずに動くのか」に対する正本です。この
> 分離は、ツールの一級の性質であり、テストで保証されています
> （[BE-0101](../../roadmaps/BE-0101-ai-free-zero-config/BE-0101-ai-free-zero-config-ja.md)）。
> 同じ線の反対側にある「あなたの AI、あなたのキー、あなたのデータ」という保証
> （[self-hosting](self-hosting.md)、[BE-0047](../../roadmaps/BE-0047-ai-data-sovereignty/BE-0047-ai-data-sovereignty-ja.md)）
> に対して、開発体験の面で対をなします。

関連: [cli](cli.md) · [concepts](concepts.md) · [recording](recording.md) · [self-hosting](self-hosting.md)

---

## 肝心の一線

Bajutsu はアーキテクチャに明確な線を引いています。決定論的な `run` と CI ゲートはモデルを一切
呼ばず、Claude に到達するのは Tier 1 の作成と調査の経路だけです。軸は、特定の資格情報があるか
どうかではなく、経路がそもそも Claude を呼ぶかどうかにあります。

Claude へは四つの方法で到達できます。

- Anthropic API
- Amazon Bedrock
- ブラウザ経由の OAuth（SSO）でサインインする Anthropic CLI `ant`
- Claude の Pro / Max / Console のシートを使う Claude Code CLI `claude`

そのため、「API キーが要る」という捉え方は、区切りの軸として誤りです。正しい軸は「Claude を使う」
であり、プロバイダが増えても正しいままです。

Claude を使わない側のすべては、設定ゼロで動きます。資格情報も `.env` もログインも、いかなる AI の
ランタイムも要りません。リポジトリをクローンした直後からそのまま動きます。

## 分離

| | コマンド / 経路 | 何をするか |
|---|---|---|
| **Claude 不要**（設定ゼロ） | `run` | シナリオを決定論的に実行する。合否は機械判定のみで、モデルは関与しない |
| | `doctor` | 環境が実行可能かを確認し、現在の画面を採点する |
| | `repl` | 起動中のアプリに対する手動シェルを開き、要素ツリーを読んで id を指定して操作する |
| | `codegen` | シナリオからネイティブの XCUITest ソースを生成する |
| | `runner` | 汎用の XCUITest runner を、実機の iPhone や iPad 向けに署名してビルドする |
| | `trace` | 保存済みの実行をテキストのタイムラインとして表示する |
| | `lint` / `schema` | 実行せずにシナリオを検証する、または JSON Schema を出力する |
| | `approve` | 実行のスクリーンショットを視覚ベースラインに昇格させる |
| | `audit` / `coverage` / `impact` / `flakiness` | シナリオの決定論性を採点する、id 名前空間の網羅状況を調べる、ソースの変更が影響しそうなステップを示す、検証結果のブレでシナリオを順位付けする（いずれも助言的） |
| | `report` / `export` / `stats` | 完了した実行を再描画する、アーカイブする、実行ディレクトリ全体をスイート全体の傾向に集計する |
| | `mcp` / `worker` | run / doctor を MCP ツールとして提供する、またはバックグラウンドのジョブワーカーを動かす |
| | `serve` | ローカルの Web UI。何も設定せずに起動し、Claude のタブは無理なく縮退する |
| | `triage` | ルールベースのエージェントで失敗した実行を診断する（`--ai` なし） |
| | `skill install` | シナリオ執筆スキルを Claude Code 用にプロジェクトへコピーする |
| **Claude を使う** | `record` | Claude でアプリを操作しながらシナリオを作成する |
| | `crawl` | Claude で自律的にアプリを探索し、画面マップを作る |
| | `triage --ai` | ルールベースの代わりに Claude で失敗した実行を診断する |

`skill install` はファイルをコピーするだけなので、Claude-free の列に入ります。インストールされた
スキルがシナリオを下書きする場所は、`bajutsu` ではなく外部のコーディングエージェントである Claude Code です。
その下書きの作業は、ほかの利用者と同じように Claude-free のコマンド `lint`、`audit`、
`trace --explain`、`doctor` を呼びます。下書きの作業は `bajutsu` のコード経路ではないため、
表に独自の行を持ちません。

分類はコマンド名ではなく経路の粒度で行います。`triage` は Claude を使わず、`--ai` フラグ一つで
Claude の経路に切り替わります。

`run` は
[BE-0402](../../roadmaps/BE-0402-run-alert-guard-drop-vision-fallback/BE-0402-run-alert-guard-drop-vision-fallback-ja.md)
以降、**フラグで開く例外を1つも持たない**まま Claude を使いません。アラートガード
（`--system-alert-handling`。既定で有効）がかつての例外でした。ネイティブの SpringBoard 経路が
プロンプトを名指しできないとき、ガードがスクリーンショットをモデルに読ませ、返ってきた座標を
タップしていたからです。

そのフォールバックは `run` から取り除かれたため、ガードは資格情報を必要とせず、参照もせず、名指し
できないプロンプトには手を触れません。代わりに、ブロックされたステップ自身の失敗理由でそのプロンプトを
名指しします。

この分離により、[Tier 1 と Tier 2 の境界](concepts.md)が目に見えるようになります。`run` や CI
ゲートへモデルを持ち込む変更はありません。

## どこで見えるか

分類は `bajutsu/common/capability/capabilities.py` に一度だけ定義し、あらゆる表示面がその定義を
参照します。そのため、表示面が食い違うことはありません。

- **`bajutsu --help`** は、各トップレベルコマンドを *Claude-free (zero-config)* か *Uses Claude*
  のいずれかにまとめて表示します。
- **`doctor`** は、Claude の準備状況を独立した明らかに任意の節として報告します。AI の準備が無い
  ホストでも決定論的な経路については `Ready` と採点され、Claude は別立ての「not configured (optional)」の
  行として示されます。阻害要因と混同されることはありません。
- **`serve`** は Claude のタブ（`record` と `crawl`）を見せたうえで、Claude に到達できないときは
  インラインの説明とともに無効化し、UI 内のキー入力欄へ誘導します。キーを設定するか、Bedrock を
  構成するか、`ant` CLI か `claude` CLI にサインインした時点で、タブはすぐに有効へ戻ります。

## Claude の経路をインストールする

この分離は実行時だけでなく、パッケージングの境界でもあります
（[BE-0111](../../roadmaps/BE-0111-ai-sdk-optional-dependency/BE-0111-ai-sdk-optional-dependency-ja.md)）。
AI のソフトウェア開発キット（SDK）は任意インストールの extra なので、基本インストールは AI の依存を
一切含みません。

- `pip install bajutsu`：決定論的なオーサリングと実行の経路（`run`、`doctor`、`lint`、`codegen`、
  `trace`、`approve` など、上記の Claude-free 列すべて）です。AI SDK はインストールされず、ここから
  モデルに到達することはありません。
- `pip install bajutsu[ai]`：Claude の経路（`record`、`crawl`、`triage --ai`）を
  API キー・Bedrock・`ant` の各プロバイダで使うために、Anthropic の SDK を追加します。Amazon
  Bedrock プロバイダを使う場合は、代わりに `bajutsu[bedrock]` を指定します。これは同じ SDK の上に
  Bedrock 版を重ねます。`claude-code` プロバイダはどちらの extra も不要です。SDK ではなく外部の
  `claude` CLI を呼び出すためです。

コントリビュータは `uv sync --group dev` ですべての extra をまとめて導入するため、ゲートは変わらず
Claude の経路をテストし続けます。AI-free の保証はあくまで**基本**インストールに関するものであり、
テストの網を外すという意味ではありません。

## 使いたいときに Claude へ到達する

次のいずれか一つで「Claude を使う」経路が満たされます（詳細は [self-hosting](self-hosting.md) と
[recording](recording.md) にあります）。

- **Anthropic API**：`ANTHROPIC_API_KEY`（または `ai.keyEnv` が指す環境変数）を設定します。
- **Amazon Bedrock**：標準の AWS 資格情報チェーンに加え、プロバイダ接頭辞つきのモデル id（`ai.model`
  または `$BAJUTSU_BEDROCK_MODEL`）を用意します。
- **Anthropic CLI（`ant`）**：`ai.provider: ant` を設定して `ant auth login` を実行します。キーの
  代わりに Claude の Pro / Max / Console のシートを使います（BE-0163）。
- **Claude Code CLI（`claude`）**：`ai.provider: claude-code` を設定してサインインします
  （`claude setup-token`、または対話的なログイン。ブラウザのないホストでは代わりに
  `CLAUDE_CODE_OAUTH_TOKEN` を設定します）。こちらもキーの代わりに Claude の Pro / Max / Console の
  シートを使います（BE-0176）。

どの手段で認証するかは設定で決まります（[BE-0047](../../roadmaps/BE-0047-ai-data-sovereignty/BE-0047-ai-data-sovereignty-ja.md)、
[BE-0053](../../roadmaps/BE-0053-bedrock-ai-provider/BE-0053-bedrock-ai-provider-ja.md)、
[BE-0163](../../roadmaps/BE-0163-ant-cli-oauth-provider/BE-0163-ant-cli-oauth-provider-ja.md)、
[BE-0176](../../roadmaps/BE-0176-claude-code-ai-backend/BE-0176-claude-code-ai-backend-ja.md)
に従います）。どれを選んでも、上記の分類は変わりません。

## AI 経路を一行で止める

上に挙げた手段はどれも任意導入なので、何も設定しなければモデルには到達しません。ただしその沈黙は、
リポジトリ上の表明ではなく環境の偶然です。意図はレビュアーが読める場所のどこにも残りません。
しかも、1つのシナリオを `record` で書くために export したキーは、以後のどのシェルでも `record` と
`crawl` をモデルに接続したままにします。プロバイダを `none` に設定すると、この方針を
表明できます（[BE-0394](../../roadmaps/BE-0394-ai-provider-none-kill-switch/BE-0394-ai-provider-none-kill-switch-ja.md)）。

```yaml
defaults:
  ai:
    provider: none      # このリポジトリでは AI 経路を一切走らせない
```

この一行をコミットすると、執筆と調査の 3 つのコマンド（`record`、`crawl`、`triage --ai`）は
起動せずに設定名を告げて終了し、どのコード経路も AI バックエンドを構築できなくなります。
`run` はどちらの向きにも無関係です。BE-0402 がモデルへ到達しうる唯一の経路を取り除いたため、
無効にすべき AI 経路をそもそも持ちません。

config の `ai.provider` は `$BAJUTSU_AI_PROVIDER` より優先されるため、環境を誰も管理していない
継続的インテグレーション（CI）のランナーでもこの設定は効きます。優先順位の詳細と、`none` を提示しない
`serve` の Settings のドロップダウンという唯一の例外は、
[設定](configuration.md#ai-プロバイダaibe-0047)にあります。
