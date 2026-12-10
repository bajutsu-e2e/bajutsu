[English](BE-0185-record-human-takeover-step.md) · **日本語**

# BE-0185 — record 中の人による操作の引き取り（CAPTCHA・生体認証・解決できないジェスチャ）

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0185](BE-0185-record-human-takeover-step-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0185") |
| 実装 PR | [#1210](https://github.com/bajutsu-e2e/bajutsu/pull/1210), [#1212](https://github.com/bajutsu-e2e/bajutsu/pull/1212) |
| トピック | オーサリング体験 |
| 関連 | [BE-0012](../BE-0012-action-capture-record/BE-0012-action-capture-record-ja.md), [BE-0015](../BE-0015-web-ui-public-hosting/BE-0015-web-ui-public-hosting-ja.md), [BE-0016](../BE-0016-web-ui-self-hosting/BE-0016-web-ui-self-hosting-ja.md), [BE-0026](../BE-0026-shrink-unsupported-syntax/BE-0026-shrink-unsupported-syntax-ja.md), [BE-0035](../BE-0035-device-control-primitives/BE-0035-device-control-primitives-ja.md), [BE-0052](../BE-0052-device-state-timezone-clipboard-shake/BE-0052-device-state-timezone-clipboard-shake-ja.md), [BE-0179](../BE-0179-record-human-handoff/BE-0179-record-human-handoff-ja.md) |
<!-- /BE-METADATA -->

## はじめに

本項目は、record の human-in-the-loop ハンドオフの土台
（[BE-0179](../BE-0179-record-human-handoff/BE-0179-record-human-handoff-ja.md)）の上に乗ります。
扱うのは、詰まりが値ではなく、AI が実行または解決できない操作であるケースです。CAPTCHA、生体認証の
プロンプト、あるいはエージェントが繰り返し解決に失敗するジェスチャやターゲットなどが該当します。
`record` は一時停止し、人がデバイスを直接操作し、bajutsu はその結果の状態を観測して再開します。
こうした操作の一部には決定論的な実行時の等価物が存在しないため、本項目は、生成される成果物を再実行
時にどう扱うかも、正直に定めます。すべての引き取りが再生できると装うことはしません。

## 動機

record の詰まりのすべてが値の欠落とは限りません。AI が実行できない操作もあります。CAPTCHA を解く、
生体認証のプロンプトを通す、あるいはエージェントの提案が繰り返しターゲットの解決に失敗するジェスチャ
を行う、などです（[`bajutsu/record.py`](../../bajutsu/record) の
`could not resolve that target on the live screen; stopping`）。現状の `record` はそこで停止し、著者は記録を諦めます。

対処の骨子は値のケースと同じ精神です。一時停止し、人が操作し、再開する、という流れです。ただし難所は
異なり、操作に固有です。実際の CAPTCHA を解くような操作には、決定論的な実行時の等価物がそもそも
存在しません。橋渡しできる `${vars}` の値もありません。ですから設計は、記録された flow が再生できる
と装うわけにはいきません。成果物の実行時の挙動を正直に定義し、決定論的にできる操作（テストビルドで
のバイパス経由）と、本当にできない操作とを区別し、後者を、CI での合格を装うことなく目印として残す
必要があります。

## 詳細設計

本項目は土台の上に構築し、引き取りの挙動と、繊細な部分である成果物の実行時の扱いを定めます。

**引き取りの契機。** 土台の「人が必要」という結果は、既存のリカバリ（アラートガード）を経てもなお
ターゲットが解決できないとき、または著者が明示的に引き取りを要求したときに立ち上がります。ツールは、
どの要素を操作すべきかを推測しません。

**人が実際のデバイスを操作する。** 引き取りの間、人はシミュレータやデバイス上で直接タップ、入力、
ジェスチャを行い、bajutsu は駆動しません。これは
[BE-0012](../BE-0012-action-capture-record/BE-0012-action-capture-record-ja.md) のキャプチャモードと
同じ「人が操作を行う」立場を、AI 記録の中の一つの塞がる操作に限って適用したものです。

**観測し直して再開する。** 「完了」を受けると、ループは問い合わせ直し、観測した画面から続行します
（土台の再開の意味論）。bajutsu が記録するのは、観測した**状態遷移**であって、不透明な手動の
ジェスチャではありません。つまりシナリオに残るのは、アプリが次の画面へ達したという事実であり、人の
手の動きをピクセル単位で再生したものではありません。

**生成される成果物と、その実行時の扱い。** 引き取りはそれぞれ分類します。

- **テストビルドでバイパス可能**（テストフラグの後ろの生体認証、テストビルドで無効化された CAPTCHA
  など）：プレースホルダのステップに、バイパスを配線する TODO を添えて出力します。多くはデバイス制御
  やデバイス状態のプリミティブ
  （[BE-0035](../BE-0035-device-control-primitives/BE-0035-device-control-primitives-ja.md)、
  [BE-0052](../BE-0052-device-state-timezone-clipboard-shake/BE-0052-device-state-timezone-clipboard-shake-ja.md)）、
  あるいはビルドが提供するバイパスです。これにより `run` は決定論的になります。
- **人なしには再現できない**（テストバイパスの無い実際の CAPTCHA など）：**CI 経路に静かに載らない、
  明示的でラベル付きの手動ステップ**を出力します。codegen はこれをラベル付きの `// TODO` として描画し
  （[BE-0026](../BE-0026-shrink-unsupported-syntax/BE-0026-shrink-unsupported-syntax-ja.md) に従う）、
  `run` 時には明確なメッセージつきの、目に見えるスキップまたは失敗になります。静かな合格にも、ハングにも
  なりません。これが正直な境界です。ツールは決定性を装うことを拒みます。

**ゲートに人も LLM も置かない。** 手動ステップが、決定論的な `run` の判定に人を置くことは決してあり
ません。決定論的なバイパスへ解決されるか、明示的で目に見える CI 非対象の目印として残るかのいずれか
であり、directive 1 と 2 に沿います。

**CLI と `serve`。** 両インターフェースは土台から得ますが、引き取りは値パターンとは違う使い方を
します。そしてその違いは Web UI で最もはっきりします。ブラウザはデバイスを**駆動しません**。`serve`
のハンドオフのペインは調整のための面にすぎず、AI に何ができなかったかを説明し、「デバイスを操作した。
再開する」というコントロールを一つ示すだけです。実際のタップ、生体認証の承認、CAPTCHA の解決は
デバイス自身の上で行われ、bajutsu はその後で画面を読み直します。

このため、ここではデバイスへ**手が届くこと**が実際の前提条件になります。ブラウザの中だけで完結する
値入力とは異なります。`serve` がシミュレータと同じマシンで動いていれば、著者はそれを直接操作し、
ペインは一時停止と再開を調整するだけです。しかし**リモートやセルフホスト**の `serve`
（[BE-0015](../BE-0015-web-ui-public-hosting/BE-0015-web-ui-public-hosting-ja.md) / [BE-0016](../BE-0016-web-ui-self-hosting/BE-0016-web-ui-self-hosting-ja.md)）では、デバイスは著者の目の前にありません。ですから引き取りには、そこへ手を
届かせる方法が要ります。ブラウザ内の対話的でミラーリングされたデバイスビュー、あるいは文書化された
代替手段（デバイスのある場所で記録し直す、またはライブ引き取りなしにテストビルドのバイパスを配線
する）です。本提案は、このリモートのケースを都合よく無視するのではなく、第一級の制約として明示
します。対話的なミラーリング面そのものは本項目のスコープ外で、独立した項目になるでしょう。

## 検討した代替案

- **手動ステップを静かな no-op や自動合格として出力する。** 却下します。静かな合格は、その flow が
  実際には行使されていないことを隠します。これは directive 1 の精神（ゲートに隠れた判定を置かない）に
  反します。再現できない操作は、そうであると**見える**必要があります。
- **本項目を値入力の項目に畳み込み、あらゆる引き取りを値として扱う。** 却下します。操作には橋渡しできる
  `${vars}` の値がありません。その決定性の筋立て（テストビルドでのバイパス、または明示的な CI 非対象の
  目印）は値のケースと根本的に異なります。だからこそ、一つの共有された土台の上で二つの別項目にして
  います。
- **人の生のジェスチャを画面録画し、ピクセルを再生する。** 却下します。決定論的でなく、デバイスや画面
  サイズをまたぐと脆く、レポートからは不透明です。レビュー可能な YAML の原則にも、アプリ非依存にも
  反します。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 未解決ターゲットでの引き取りの契機。エージェントの提案したターゲットが解決できないとき、ループ（LLM ではない）が引き取りを申し出る。どの要素を操作するかは推測しない。（ループが順調に進んでいる最中に著者が能動的に割り込む「著者の明示的要求」の変種は、record ループへの生の制御チャネルを要し、動機となる場面には必須でないため、意図的に後続へ回します。）
- [x] 人がデバイスを操作し、bajutsu は駆動しないハンドオフ。`serve` のペインは一時停止と再開の調整だけを担う。
- [x] リモートの `serve`: 引き取りにデバイスへの到達を要求し、到達できないときの代替手段を文書化する。ホスト型の server バックエンド（[BE-0015](../BE-0015-web-ui-public-hosting/BE-0015-web-ui-public-hosting-ja.md)）は拒否を*強制*します——これが「デバイスが作者の手元にない」ことを確実に示す唯一のシグナルだからです。ネットワーク越しに公開したセルフホストの `serve`（[BE-0016](../BE-0016-web-ui-self-hosting/BE-0016-web-ui-self-hosting-ja.md)）も同じくリモートですが、ある接続クライアントがデバイスの手元にいるかを serve が確実に判定する術はなく（loopback bind は健全な代理になりません）、そこでは同じ代替手段を文書化した取り決めとして適用し、強制シグナル化は後続とします。
- [x] 観測した状態遷移を記録して再開する（生のジェスチャは記録しない）。
- [x] 成果物の分類: バイパス可能 → プレースホルダとバイパスの TODO（[BE-0035](../BE-0035-device-control-primitives/BE-0035-device-control-primitives-ja.md) / [BE-0052](../BE-0052-device-state-timezone-clipboard-shake/BE-0052-device-state-timezone-clipboard-shake-ja.md)）。
- [x] 成果物の分類: 再現不可 → 明示的な CI 非対象の手動目印（codegen の `// TODO`、[BE-0026](../BE-0026-shrink-unsupported-syntax/BE-0026-shrink-unsupported-syntax-ja.md)。`run` 時は明示的なスキップまたは失敗）。

**ログ**

- [#1210](https://github.com/bajutsu-e2e/bajutsu/pull/1210)：成果物のコアスライス。`record` 中の人による操作の引き取り（`acted` ハンドオフ）を、観測
  した遷移の目印として記録する `manual` ステップ種別を追加しました。分類はバイパス可能（エージェント
  が提案する `bypass` → 配線の TODO）か再現不可（既定）で、どの codegen ターゲットもラベル付きの
  `// TODO` として描画し、`run` 時にはパスを偽装せず明示的に失敗します（`ManualStepRequired`）。未解決
  ターゲットの自動契機とリモート `serve` の到達性は後続スライスに残しています。
- [#1212](https://github.com/bajutsu-e2e/bajutsu/pull/1212)：契機と到達性のスライスで、本項目を完了します。record ループは、エージェントの提案した
  ターゲットが実際の画面で解決できないとき（動機となった「could not resolve that target; stopping」の
  行き止まり）に、録画を投げ出すのではなく引き取りを*申し出る*ようになりました。これを起こすのは
  LLM ではなくループであり、どの要素を操作するかは推測しません。ホスト型／リモートの `serve` では
  デバイス操作の引き取りを拒否し（`respond-human` が明確な代替手段を返します：デバイスのある場所で
  録り直すか、テストビルドの迂回路を配線する）、デバイスへの到達性を第一級の前提として保ちます。値入力と
  取り消しはリモートでも引き続き機能します。ドキュメント（`recording.md`、両言語）は契機とリモートの
  制約の双方を記載します。拒否はホスト型のシグナルをキーにします。これは「デバイスが手元にない」ことを確実に
  示す唯一の指標だからです。ネットワーク越しのセルフホスト（[BE-0016](../BE-0016-web-ui-self-hosting/BE-0016-web-ui-self-hosting-ja.md)）は、同じ文書化した代替手段を取り決めと
  して用い、強制シグナル化は後続に残します。

## 参考

土台: [BE-0179](../BE-0179-record-human-handoff/BE-0179-record-human-handoff-ja.md)。姉妹パターン:
`record-human-value-prompt`（値）。関連する既存項目:
[BE-0026 — 未対応構文の縮小](../BE-0026-shrink-unsupported-syntax/BE-0026-shrink-unsupported-syntax-ja.md)、
[BE-0035 — デバイス制御ステップ](../BE-0035-device-control-primitives/BE-0035-device-control-primitives-ja.md)、
[BE-0052 — デバイス状態プリミティブ: タイムゾーン・クリップボード・シェイク](../BE-0052-device-state-timezone-clipboard-shake/BE-0052-device-state-timezone-clipboard-shake-ja.md)、
[BE-0012 — 操作キャプチャ record](../BE-0012-action-capture-record/BE-0012-action-capture-record-ja.md)。
[`bajutsu/record.py`](../../bajutsu/record)。
