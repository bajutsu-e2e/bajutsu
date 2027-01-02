[English](BE-0295-record-crawl-real-model-verification.md) · **日本語**

# BE-0295 — record と crawl の propose ループに対する実モデル検証

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0295](BE-0295-record-crawl-real-model-verification-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0295") |
| 実装 PR | [#1344](https://github.com/bajutsu-e2e/bajutsu/pull/1344), [#1357](https://github.com/bajutsu-e2e/bajutsu/pull/1357) |
| トピック | オーサリング体験 |
| 関連 | [BE-0104](../BE-0104-vendor-neutral-ai-backend/BE-0104-vendor-neutral-ai-backend-ja.md)、[BE-0282](../BE-0282-real-backend-network-coverage/BE-0282-real-backend-network-coverage-ja.md) |
<!-- /BE-METADATA -->

## はじめに

`record` の observe → propose → execute ループ（`agents/claude.py` の `ClaudeAgent.next_action`）と、
`crawl` の自律探索（`crawl/guide.py`、`crawl/tabs.py`）は、どちらも同じ処理に依存しています。
実モデルが返す構造化された tool-use の提案を、Bajutsu 自身のアクションスキーマへパースする処理です。

このパース処理に触れるテストは、すべて `ClaudeAgent` や crawl のエージェントを
`FakeBackend(FakeBlock(...))` で構築しています。レスポンスは、テスト作者が期待する形に整えられた
ものです。実モデルが実際に生成したレスポンスではありません。本項目は、このパース処理自体に対する
実モデル検証を追加します。[PR #1233](https://github.com/bajutsu-e2e/bajutsu/pull/1233)で提案する
transport 水準のアダプタ検証とは異なり、それを補完する位置づけです。

## 動機

[PR #1233](https://github.com/bajutsu-e2e/bajutsu/pull/1233) の提案が扱うのは、transport の問いです。
アダプタは実サービスとそもそも往復できるのか、という問いです。本項目が扱うのは意味論的な問いです。
本物の record/crawl プロンプトを与えたとき、実モデルのレスポンスは propose ループのアクション
スキーマへパースできるのでしょうか。これは `record` と `crawl` が使う具体的なプロンプトとスキーマに
関する問いであり、手組みの `FakeBlock` では構造上どうしても再現できません。

`tests/crawl/test_crawl_lanes.py` と `tests/crawl/test_crawl.py` は、実際の認証情報にもっとも近づいています。
しかし、やっていることは逆です。`ANTHROPIC_API_KEY` を削除して、認証情報が欠落したときの
エラーメッセージを検証するだけです。キーを渡して実際の提案経路を検証することはありません。
`record` や `crawl` を実デバイスに対して実際の API キーで走らせる CI ジョブも、どこにも存在しません。

このギャップは、一般的な AI 呼び出しよりも重い意味を持ちます。`record` の出力は、
[シナリオファイル](../../docs/reference/glossary.md)そのものです。決定的な `run`
ゲートは、いったん書き込まれたシナリオファイルを完全に信頼します（prime directive 1：AI は著者で
あって判定者ではない）。実モデルが出す提案を、パーサが静かに落とす、あるいは誤った形にマッピング
することがありえます。その場合、信頼される成果物の質が劣化しますが、現行のテストスイートは
それに気付きません。

## 詳細設計

提案の粒度です。作業は以下の単位に沿って MECE に分かれます。

- **実レスポンスを一度捕捉し、回帰用フィクスチャとして再生する**：ショーケースの画面に対して、
  `record` の propose ステップと `crawl` のナビゲーションステップを実モデルで実行します。
  生の応答ペイロードを保存し、既存の fake-backend テストもパースできるフィクスチャとして追加します。
  これにより、捕捉した実際の形は一度きりの確認ではなく、恒久的な回帰スイートの一部になります。
- **各ループに API キーで gate したライブ smoke テストを追加する**：再生用のフィクスチャに加えて、
  `record` と `crawl` のそれぞれに、`pytest.mark.skipif` で gate したテストを1つずつ追加します。
  各テストは、実際のショーケース画面に対して実際の認証情報で propose/navigate ステップを実行し、
  結果が妥当なアクションへパースできることを検証します。
  [BE-0282](../BE-0282-real-backend-network-coverage/BE-0282-real-backend-network-coverage-ja.md)
  と同じ、まずゲート対象外のシグナルとして着地させる前例に従います。
- **認証情報が欠落したときのテストはそのまま残す**：`tests/crawl/test_crawl_lanes.py` と
  `tests/crawl/test_crawl.py` は、キー欠落時のエラー経路をすでにカバーしています。本項目はこれらを
  置き換えず、キーが存在する場合の経路をその隣に追加します。
- **判定の境界には手を入れない**：どちらの追加も、AI が*著者として*生成した出力がパースできることを
  検証します。`run` の決定的な判定にモデル呼び出しを近づけることはありません（prime directive 1）。
  新規テストは、`record` と `crawl` がすでに占めている periphery のテスト範囲を出ません。

## 検討した代替案

- **スキーマ自体が文書化されていることを根拠に、fake-backend のテストで十分とする**：スキーマが
  文書化されていても、実モデルの出力が実際にそれへ準拠する保証にはなりません。プロンプトの
  ドリフト、モデルの更新、実際のショーケース画面の要素ツリーに含まれるエッジケースは、いずれも
  fake が想定していないレスポンスを生みえます。
- **ライブ smoke テストだけを追加し、フィクスチャの捕捉は省く**：smoke テスト単体でも、その時点で
  経路が動くことは証明できます。ただし、将来の回帰のための成果物が残りません。捕捉した
  フィクスチャがあれば、ライブ実行の合間でも実際の形の検証を続けられます。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 実際の `record` propose ステップのレスポンスを回帰用フィクスチャとして捕捉する。
- [x] 実際の `crawl` ナビゲーションステップのレスポンスを回帰用フィクスチャとして捕捉する。
- [x] `record` の propose ループ向けに、API キーで gate したライブ smoke テストを追加する。
- [x] `crawl` のナビゲーションループ向けに、API キーで gate したライブ smoke テストを追加する。

**ログ**

- API キーで gate したライブ smoke テスト 2 本を、signal-first の方針（[BE-0282](../BE-0282-real-backend-network-coverage/BE-0282-real-backend-network-coverage-ja.md) の前例）で先に着地
  させました。`tests/agents/test_real_model_smoke.py` は、コミット済みのショーケース golden 画面に対して
  `ClaudeAgent.next_action` と `ClaudeActionProposer.propose` を実モデルで実行し（Simulator は不要で、
  ライブなのはモデル呼び出しだけです）、実レスポンスが propose ループのアクションスキーマへパース
  できることを検証します。AI の認証情報が未設定のときはスキップするので、ゲートは密閉のままです。
  同じファイルの決定的な `FakeBackend` 自己検証テストがローダーと妥当性アサーションの健全さを保つ
  ため、ライブ実行は実際に検証を行います。フィクスチャ捕捉の 2 単位は、レスポンスを記録するのに実
  認証情報が要るため残します。
- フィクスチャ捕捉の 2 単位向けに、鍵なしで動く捕捉ハーネスを実装しました。`tests/real_model_support.py`
  に `RecordingBackend` を追加します。これはライブバックエンドをラップし、propose ループがパースして
  しまう前の、実モデルが返した生の tool-use をそのまま保持します。あわせて `save_fixture` と
  `load_fixture` を追加します。`save_fixture` はレスポンスの全 tool-use ブロックを直列化し、
  `load_fixture` は捕捉した全ブロックを1つの `MessageResponse` として再生する `_FixtureReplay` バックエンド
  を返します。これにより、実際のマルチアクションターンをそのまま保持します（[BE-0178](../BE-0178-record-multi-action-turn/BE-0178-record-multi-action-turn-ja.md) バッチアクション）。
  `tests/agents/test_real_model_fixtures.py` は、捕捉→保存→読み込み→再生の全経路を決定的に検証します（認証情報
  は不要です）。マルチブロック版の round-trip テストも含むため、`_FixtureReplay` 経路を鍵なしで検証できます。
  さらに、`tests/fixtures/be0295/` にコミット済みのフィクスチャがあれば再生し（signal-first の方針で、
  ない間はスキップします）、コミット用フィクスチャを書き出す API キーで gate したライブ捕捉も持ちます。
  2 つのチェックボックスは次のエントリで完了するまで未チェックのままでした。共有するショーケース画面の
  ローダー、認証情報のゲート、パース妥当性のアサーションは `real_model_support` へ移し、smoke テストと
  フィクスチャテストが単一の真実源を共有するようにしました。
- 両方のフィクスチャを、`claude-code` バックエンド（[BE-0176](../BE-0176-claude-code-ai-backend/BE-0176-claude-code-ai-backend-ja.md)）経由で実モデルから捕捉しました。この
  バックエンドは `claude` CLI 自身の認証情報で実モデルへ到達するため、`ANTHROPIC_API_KEY` は不要でした
  （`BAJUTSU_AI_PROVIDER=claude-code uv run pytest tests/agents/test_real_model_fixtures.py -m live -k capture`）。
  `tests/fixtures/be0295/record.json` と `crawl.json` には、各ループのプロンプトが実際に生んだ本物の
  tool-use が入っています（`crawl.json` は `propose_actions` ブロック 1 つで、その `input.actions` に
  実アクション 4 件が入った形です。fake では生成できない実際のフィクスチャですが、ToolUseBlock は
  1 つです）。コミット済みフィクスチャの再生テストは、認証情報なしで毎回のゲート
  で決定的に走るようになり、フィクスチャの 2 単位を完了しました。4 単位すべてが完了したので、本項目は
  **実装済み**です。API キーで gate したライブ捕捉は、プロンプトやモデルが変わったときの再録用に残します。

## 参考

- [BE-0104 — ベンダー中立な AI バックエンドインターフェース](../BE-0104-vendor-neutral-ai-backend/BE-0104-vendor-neutral-ai-backend-ja.md)
- [BE-0282 — ネットワークのキャプチャ・モック・アサーションを CI で実バックエンド検証する](../BE-0282-real-backend-network-coverage/BE-0282-real-backend-network-coverage-ja.md)
- [PR #1233 — AI backend アダプタの実 API 契約 smoke レーン](https://github.com/bajutsu-e2e/bajutsu/pull/1233)
- `bajutsu/agents/claude.py`、`bajutsu/crawl/guide.py`、`bajutsu/crawl/tabs.py`、
  `tests/conftest.py`(`FakeBackend` / `FakeBlock`)、`tests/agents/test_claude_agent.py`、
  `tests/crawl/test_crawl_guide.py`、`tests/crawl/test_crawl_tabs.py`、`tests/crawl/test_crawl_lanes.py`、
  `tests/crawl/test_crawl.py`
