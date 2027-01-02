[English](BE-0151-screenshot-secret-capture-warning.md) · **日本語**

# BE-0151 — スクリーンショットと動画が画面上の秘密情報を捉えうることを警告する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0151](BE-0151-screenshot-secret-capture-warning-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0151") |
| 実装 PR | [#664](https://github.com/bajutsu-e2e/bajutsu/pull/664) |
| トピック | セキュリティ強化 |
<!-- /BE-METADATA -->

## はじめに

`record`、`enrich`、`triage` の実行中に撮られるスクリーンショットと動画は、redact されません。入力された
パスワードや OTP、画面上の個人情報は、画像の中にそのまま残り、`runs/` 配下のディスクに書き出されます。
また、各ターンのスクリーンショットは、設定済みの AI プロバイダーへ画像として送信されます。

本項目は、secrets がバインドされているときに、明確な事前警告を表示します。ピクセルを黙って隠すのではなく、
著者がこの事実を先に知れるようにします。

## 動機

AI による authoring・調査エージェントは、毎ターンの user content の一部として、現在のスクリーンショットを
送信しています。`_user_content`（`bajutsu/claude_agent.py:381`）は、スクリーンショットを base64 の `image`
ブロックとして、「そのまま。画像はピクセル単位で redact できない」という理由で付加します。このブロックは、
redact 済みのテキスト形式の要素ツリーと並びます。要素ツリーを redact する `Redactor`
（`bajutsu/redaction.py:7`）は、テキストに対してのみ動作します。対象はフリーテキストの証跡と構造化された
要素値で、画像のバイト列には一切触れません。同じスクリーンショットと、録画された動画は、証跡アーティファクト
として `runs/` 配下のディスクにも残り続けます。

これは redaction の仕組み自体の不具合ではありません。画像は、どのピクセルが秘密情報かを知らない限り、
選択的に隠すことができません。また「アプリが実際に何を描画したか」を見ることこそが、スクリーンショットの
存在意義だからです。

ただし、この性質には帰結があります。scenario が `secrets:`（[BE-0032](../BE-0032-secret-variables/BE-0032-secret-variables-ja.md)）をバインドするとします。その対象は、
多くの場合、テスト対象アプリがログインフローで表示または部分的にマスク解除する、パスワードや OTP の
フィールドです。このとき、画面上の生の値は、次の 2 か所に残る可能性があります。

1. `runs/` 配下のローカルディスク上の、スクリーンショットと動画のファイル。
2. Anthropic の API（または設定されている他のプロバイダー）。アプリが画面に表示されている `record`、
   `enrich`、`triage` の各ターンで、画像コンテンツとして送信されます。

ログインフローのために secrets をバインドする著者は、「secrets」という言葉から、「値がマシンの外に出る
ことはない」あるいは「値はどこでも隠される」ことを期待するかもしれません。画面上のピクセルに関しては、
どちらも成り立ちません。

ここでの解決策は、ピクセル単位の redaction を試みることではありません。それはスコープ外であり、信頼性高く
実現するのはおそらく不可能です。解決策は、露出そのものを見える化することです。secrets がバインドされた
時点で、画面上の秘密情報が証跡ファイルや AI プロバイダーに漏れうることを、明確に警告します。

スコープは、AI による authoring・調査の経路（`record`、`enrich`、`triage`）だけです。決定的な `run`・CI
ゲートは LLM を排したまま、影響を受けません。AI を合否判定の経路に置かないという prime directive のとおりです。

## 詳細設計

1. **AI を使い、かつ secrets をバインドするコマンドの開始時に警告する。** `record`、`enrich`、`triage` で、
   解決済みの `Effective.secrets` リスト（`bajutsu/cli/_shared.py:37`）が空でないことがあります。その場合、
   コマンドは AI ループが始まる前に、一度だけ明示的な警告を表示します。警告は次の 3 点を述べます。
   - 画面上の秘密情報（入力されたパスワード、OTP、アプリが表示する個人情報）は、スクリーンショットや動画から
     redact されないこと。
   - その秘密情報が `runs/` 配下のディスクに残ること。
   - 各ターンのスクリーンショットが、設定済みの AI プロバイダーへ画像コンテンツとして送信されること。
2. **「secrets」の redaction が何をカバーし、何をカバーしないかを明記する。** 警告は、境界を正確に述べます。
   `${secrets.*}` の値は、`Redactor` によって*テキスト*形式の証跡（ネットワーク、要素ツリー、ログ）からは
   redact されますが、*画像*からは決して redact されません。スクリーンショットはそのまま AI プロバイダーへ
   送信され、スクリーンショットと動画はそのまま保存されます。
3. **挙動を黙って変えない。** スクリーンショットの撮影や AI 呼び出しを抑制する新しいフラグは、追加しません。
   本項目は、根本的な露出を緩和するものではなく、開示するものです。視覚的な証跡が得られること自体が、本来の
   価値だからです。露出を完全に避けたい著者は、すでにその手段を持っています。secrets を扱うフローでは AI 主導
   の authoring を使わないか、テスト対象のアプリで秘密情報を画面に表示しないようにします。警告は、その判断を
   暗黙のものから、見える形のトレードオフに変えるものです。
4. **テスト。** `secrets:` をバインドした状態での `record`、`enrich`、`triage` 実行で警告が出ることを検証
   します。secrets をバインドしていない実行では警告が出ないことも検証します。
5. **ドキュメント。** スクリーンショットと動画の redaction の境界を、既存の secret variables および
   AI data sovereignty のドキュメント（`docs/` と `docs/ja/` の両方）に併記します。

## 検討した代替案

- **ピクセル単位の redaction（ぼかしや黒塗り領域）を試みる。** 却下しました。アプリ固有の計装なしには、
  スクリーンショットのどの領域が秘密情報の値を保持しているかを、信頼できる形で知る方法がありません。
  accessibility label は、任意の UI 上のピクセル領域に対応しません。誤った推定は、むしろ偽の安心感を与えます。
  ピクセル単位の redaction は、明確にスコープ外です。視覚的な証跡は、設計上 redact されない性質を持ちます。
  緩和策ではなく警告こそが正しい解決策である理由は、そこにあります。
- **secrets がバインドされているときにスクリーンショット撮影を黙ってスキップする。** 却下しました。
  authoring・調査の体験を損ない、しかもそれは著者自身が選んだトレードオフではありません。影響を受けるのは、
  ログインや OTP のように、UI が正しく振る舞ったかを確認するうえで、視覚的な証跡が最も役立つことが多い
  フローです。
- **何も言わず、AI data sovereignty に関する一般的なドキュメント（[BE-0047](../BE-0047-ai-data-sovereignty/BE-0047-ai-data-sovereignty-ja.md)）に委ねる。** 却下しました。
  [BE-0047](../BE-0047-ai-data-sovereignty/BE-0047-ai-data-sovereignty-ja.md) は、AI プロバイダーとの関係全般を扱うものです。この露出は、見落としやすい固有の問題です。
  スクリーンショットは「単なる UI の証跡」に見えて、「入力した秘密情報を共有する経路」だとは意識されにくい
  ためです。そのため、利用のまさにその瞬間に表示される、専用の明示的な警告に値します。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] `secrets:` がバインドされているとき、`record` と `triage --ai` の開始時に警告を出す
- [x] 警告文がスクリーンショットと動画の redaction の境界を正確に述べる
- [x] スクリーンショット撮影や AI 呼び出し自体の挙動は変えない
- [x] テスト：secrets バインド時に警告が出ること、バインドなしでは出ないこと
- [x] ドキュメント更新（日英両方）

スコープに関する注記：`enrich` には CLI コマンドがなく、serve の Web UI 経由（`bajutsu/serve/operations/enrich.py`）でのみ到達できます。そこでは `with_screenshot=False` で呼ばれるため、enrich の経路はスクリーンショットを AI プロバイダへ送らず、本項目が警告する「画面上の秘密が AI へ露出する」問題は当てはまりません。したがって警告は、実際にスクリーンショットを送る 2 つの AI CLI 経路（`record` と `triage --ai`）に置き、`enrich` は意図的にスコープ外としました。

- [#664](https://github.com/bajutsu-e2e/bajutsu/pull/664)：[`_warn_onscreen_secrets`](../../bajutsu/cli/_shared.py)。`Effective.secrets` が非空のとき、一度だけの告知を stderr へ出力する共有ヘルパー。`record`（作成ループの前）と `triage --ai`（AI 対象の解決後）に組み込みました。ドキュメントは `docs/configuration.md` と `docs/ja/configuration.md` を更新。テストは `tests/scenario/test_secret_capture_warning.py`。

## 参考

- `bajutsu/claude_agent.py:381`：`_user_content`。redact 済みテキストと並べてスクリーンショットを
  そのまま送信している。
- `bajutsu/redaction.py:7`：`Redactor` のモジュール docstring。「画像（スクリーンショット・動画）は
  マスクできず、そのまま残る」との記載。
- `bajutsu/cli/_shared.py:37`：`Effective.secrets` を環境変数に対して解決している箇所。
- [BE-0047 — AI data sovereignty](../BE-0047-ai-data-sovereignty/BE-0047-ai-data-sovereignty-ja.md)
- [BE-0097 — Crawl AI data sovereignty](../BE-0097-crawl-ai-data-sovereignty/BE-0097-crawl-ai-data-sovereignty-ja.md)
- [BE-0032 — Secret variables](../BE-0032-secret-variables/BE-0032-secret-variables-ja.md)
- 2026-07-02 のコードベース分析レポート（セキュリティ）に由来します。
