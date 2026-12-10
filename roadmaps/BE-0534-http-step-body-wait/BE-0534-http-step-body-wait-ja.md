[English](BE-0534-http-step-body-wait.md) · **日本語**

# BE-0534 — `http` ステップの応答本文を待ち、失敗状態で即座に打ち切る

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0534](BE-0534-http-step-body-wait-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0534") |
| 実装 PR | [#2742](https://github.com/bajutsu-e2e/bajutsu/pull/2742) |
| トピック | シナリオ記述機能 |
| 関連 | [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait-ja.md)、[BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step-ja.md)、[BE-0522](../BE-0522-parallel-http-requests/BE-0522-parallel-http-requests-ja.md)、[BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence-ja.md) |
<!-- /BE-METADATA -->

## はじめに

`http` ステップは、状態コードを待てます（[BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait-ja.md)）。
本項目では、この待機が応答本文を読めるようにします。失敗が確定した状態に達したら、待たずに打ち切れます。加えて、送り直す間隔と 1 回のリクエストの上限時間を、ステップの指定で変えられます。シナリオは、非同期のジョブの完了を待てるようになり、ジョブが失敗したときは、どの条件で打ち切ったかを報告できます。

## 動機

サービスは、処理を始めてから、結果を後で返すことがよくあります。開始の呼び出しは、ジョブ ID と 202 を返します。続く状態の呼び出しは、毎回 200 を返し、本文の項目だけが `running` から `done` に変わります。[BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait-ja.md) の状態コード待機は、この変化を見られません。状態コードが変わらないからです。

`http` ステップには、次の 3 つの制約があります。

| 制約 | 内容 |
|---|---|
| 本文の条件がない | `state` が `done` になるまで待てない |
| 早期の失敗がない | 本文を待てたとしても、`failed` に達したジョブを `timeout` が尽きるまで問い合わせ続ける。継続的インテグレーション（CI）の時間を数分無駄にし、報告は期限切れだけを述べて、ジョブの状態を示さない |
| 時間が固定 | 繰り返しは 1 秒間隔で、レート制限に当たることがある。1 回のリクエストは最長 30 秒で、30 秒を超えて答える Application Programming Interface（API）は `timeout` なしでも呼べない |

実装後は、次の 3 点で変化を確かめられます。`state: done` を待つシナリオが通ります。`failed` に達したジョブは、1 回分の間隔のうちにステップが失敗し、報告には最後の状態コードと、満たした条件が載ります。90 秒かかって答える API は、シナリオに `requestTimeout: 120` を付ければ成功します。

## 詳細設計

### 追加するフィールド

```yaml
- http:
    url: "${secrets.API}/jobs/${vars.job_id}"
    status: 200
    until:  { json: { path: state, equals: done } }
    failOn: { json: { path: state, in: [failed, cancelled] } }
    timeout: 600          # 待機全体の秒数（BE-0515）
    interval: 10          # 試行の間隔（秒）
    requestTimeout: 120   # 1 回のリクエストにかけてよい秒数
    saveBody: job
```

| フィールド | 意味 | デフォルト | 範囲 |
|---|---|---|---|
| `until` | 成功に必要な本文の条件 | なし | 下記 |
| `failOn` | 満たした時点でステップを失敗させる本文の条件 | なし | 下記 |
| `interval` | 試行の間隔（秒） | 1 | 0.5 以上 60 以下 |
| `requestTimeout` | 1 回のリクエストにかけてよい時間（秒） | 30 | 1 以上 300 以下 |

範囲の外の値は、シナリオの読み込みエラーです。

### 条件の書き方

`until` と `failOn` は、同じ形を取ります。1 つの条件は、次のキーのうちちょうど 1 つを持ちます。

| キー | 満たす場合 |
|---|---|
| `bodyMatches` | 正規表現が本文のテキストに一致する |
| `json` | `path` の値が演算子（`equals`、`in`、`matches` のどれか 1 つ）を満たす |

`json` は、本文を JavaScript Object Notation（JSON）として読みます。`path` の文法は、`parseJson` ステップ（[BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step-ja.md)）と同じで、オブジェクトのキーと 0 始まりの `[n]` を使います。置換した値は、`path` の 1 区間だけを埋めます。そのため `parseJson` と同じく、置換した値には `.`、`[`、`]` の文字を含められません。比較の相手は、`parseJson` が保存するのと同じ形の値のテキストです。文字列はそのままで、ほかの値は圧縮した JSON テキストになります。そのため `equals: 3` は、数値の 3 に一致します。`in` は、そのようなテキストの一覧を取ります。シナリオ側の数値、`true`、`false`、`null` のオペランドも、同じ方法でテキストにします。そのため `equals: true` は JSON の true に一致します。`matches` は、正規表現でテキストを検索します。

`path` の書式の誤りと、コンパイルできない正規表現は、シナリオの読み込みエラーです。`parseJson` は同じ文法をステップの実行時にしか検査しませんが、本項目は読み込み時に検査します。書き誤りで `failOn` が黙って効かなくなることを防ぐためです。`${...}` のトークンを含むパターンは、読み込み時のコンパイル検査を省き、置換の後にステップがコンパイルします。読み込み時の `path` の検査は、`${...}` のトークンを 1 区間として扱うため、`items[${vars.i}]` も読み込めます。本文が JSON でない場合や、正しい書式の `path` が本文の中で解決できない場合、`json` の条件は満たさないものとして扱います。デプロイ中のゲートウェイが HTML の 502 を返しても、`json` の条件はステップを失敗させず、次の試行に進みます。

一方、`bodyMatches` は届いたテキストをそのまま読みます。`failed` のような緩いパターンは、ゲートウェイのエラーページに一致してステップを止めかねません。`bodyMatches` を `failOn` に使うときは、サービス自身の本文だけが一致するパターンを選びます。

条件が読む本文は、`parseJson` の入力上限と同じ 1,048,576 文字までです。上限を超える本文は、どちらの条件も満たさないものとして扱い、JSON でない本文と同じく次の試行に進みます。最後の本文が上限を超えていた場合は、期限切れの報告に上限を示します。上限は `bodyMatches` にも適用するので、1 回の試行で照合するテキストの量が抑えられます。`until` と `failOn` のどちらもないステップには、この上限はありません。

オペランドには、ほかのステップのフィールドと同様に `${vars.*}` と `${secrets.*}` を使えます。置換には固有の規則が要ります。ランナーは、置換後のフィールドからステップを組み直し、もう一度検証します。その時点で条件を検査すると、置換後の値がエラーに載り、秘密も漏れます。そこでランナーは、`parseJson` と同じく記述どおりの条件を保ちます。置換と検査は、`parseJson` と同じくステップ自身が行います。値が割り当てられていないトークンがあれば、ステップを失敗させます。置換後の `path` や正規表現の書式が誤っている場合も同じです。メッセージにはトークンかフィールドの名前を載せ、値は載せません。

`bodyMatches` と `matches` のパターンに埋め込む値は、ステップがエスケープします。値は文字そのものとして一致するため、応答に由来する値がパターンの意味を変えることはありません。変数でパターンそのものを渡すことはできません。

### 応答ごとの確認の順序

応答が届くたびに、次の順で確認します。

| 順 | 確認 | 結果 |
|---|---|---|
| 1 | `failOn` を満たすか | 満たせば、状態コードにかかわらずステップを即座に失敗させる |
| 2 | 成功の条件を満たすか | `status` を指定していれば状態コードが等しく、`until` を指定していれば満たす。その場合は `saveBody` にこの本文を保存して終了する |
| 3 | どちらでもない | `interval` だけ待つ。残り時間のほうが短ければ、その時間だけ待って次の試行に進む |

`timeout` は、`status` か `until` のどちらかを必要とします。この規則は、`status` のない `timeout` を読み込みエラーとする [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait-ja.md) の規則を置き換えます。そのため作業 1 で `http_request.py` の検査を書き換えます。作業 5 では、`docs/scenarios.md`、`docs/dsl-grammar.md`、`docs/ja/` の対応ページに残る旧規則の記述を直します。`until`、`failOn`、`interval` は、`timeout` を必要とします。繰り返しは、従来どおり `GET` か `HEAD` のメソッドに限ります。ほかのメソッドを繰り返すと、データが二重にできることがあるためです。`until` と `failOn` は `GET` を必要とします。`HEAD` の応答には、読む本文がないためです。`requestTimeout` にはその制限がなく、どのメソッドにも効きます。

`parallel` ステップ（[BE-0522](../BE-0522-parallel-http-requests/BE-0522-parallel-http-requests-ja.md)）の子に `requestTimeout` を指定すると、読み込みエラーです。[BE-0522](../BE-0522-parallel-http-requests/BE-0522-parallel-http-requests-ja.md) が子ごとに定める 30 秒の上限は、そのまま保たれます。この検査は、2 つの項目のうち後に実装するほうが追加します。デーモンスレッドで送る処理は、先に実装したものを再利用します。

### 時間の上限

待機の中では、各リクエストに `requestTimeout` と残り時間の短いほうを割り当てます。割り当てた時間を使い切ったリクエストは、[BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait-ja.md) と同じく次の試行に進みます。それより早く失敗したリクエストは、ステップを失敗させます。待機の外では、`requestTimeout` を超えたリクエストがステップを失敗させ、超えた上限を報告に示します。

各リクエストはワーカースレッドで実行し、ステップは結果を短い区切りで待ちます。そのため `requestTimeout` は、リクエスト全体の上限として効きます。現在の 30 秒の上限は、ソケットの操作 1 回ごとに適用されるものです。

区切りごとに、キャンセルを確認します（[BE-0370](../BE-0370-graceful-run-cancel/BE-0370-graceful-run-cancel-ja.md)）。試行の合間の待ちも、`sleep` ステップと同じように `interval` を区切ります。キャンセルされた実行は、リクエストの実行中でも、1 区切り以内にステップを抜けます。そのため実行は、[BE-0370](../BE-0370-graceful-run-cancel/BE-0370-graceful-run-cancel-ja.md) のキャンセル猶予時間（デフォルト 90 秒）の内にレポートを書けます。現在は、`timeout` のないステップにキャンセルの確認が渡りません。そのため、すべての `http` ステップがランナーのループからクロックとキャンセルの確認を受け取るようにします。1 回だけのリクエストも、キャンセルに従います。

ステップは、待つのをやめたリクエストの完了を待ちません。ワーカーはデーモンスレッドで、ソケットのタイムアウトには、そのリクエストに割り当てた時間を使います。ワーカーは本文を少しずつ読み、割り当てた時間を過ぎたら接続を閉じます。結果は捨てます。`POST` で依頼した処理は、サーバー側で完了する可能性があります。

待機が同時に持つリクエストは 1 つです。次の試行は、直前のリクエストのスレッドが終了してから始めます。その間も、ステップは期限とキャンセルを確認し続けます。そのため、1 つのステップが残すスレッドは最大 1 本です。

1 回の応答に 5 分を超える時間がかかる API は、ジョブを開始する形に変えてください。シナリオ側では、そのジョブの状態を問い合わせます。

### 失敗の報告

失敗した待機は、原因を示します。

| 場合 | 報告に含める内容 |
|---|---|
| `failOn` を満たした | 試行の番号、最後の状態コード、記述どおりの `failOn` の条件 |
| 期限が過ぎた | 最後の状態コード、試行の回数、最後の本文が `until` を満たさなかった理由 |

`until` を満たさなかった理由は、次のいずれかです。

- 本文が JSON でなかった
- 本文に `path` がなかった
- `path` に別の値があった
- `bodyMatches` の正規表現が一致しなかった
- 本文が上限を超えていた

報告には、応答本文を引用しません。[BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence-ja.md) は、`http` ステップごとの通信を `network.json` に記録し、ステップの行に表示します。[BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence-ja.md) は、本文を失敗理由に載せないと決めています。失敗理由は、通信の記録よりも多くの書き出し先を通るためです。本項目はこの決定に従います。ジョブの状態は、通信の記録を開いて確認します。試行の回数は [BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence-ja.md) の `attempts` を使い、両方の項目で 1 つのカウンターを共有します。そのため失敗の報告は、[BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence-ja.md) の実装を先に必要とします。

### 最優先原則との関係

| 原則 | 本設計での守り方 |
|---|---|
| 合否の判定にモデルを使わない | 条件は、正規表現、パスの読み取り、等値または包含の判定 |
| 決定性 | 待機は、条件、失敗状態、必須の `timeout` のどれかで終了 |
| アプリ非依存 | 接続先、パス、値はシナリオに書き、ランナーはアプリごとに変えない |

### 作業手順

| # | 作業 | 主なファイル | 完了条件 | 前提 |
|---|---|---|---|---|
| 1 | 条件のモデル、4 つのフィールド、読み込み検査を追加 | `bajutsu/common/scenario/models/actions/http_request.py`、`bajutsu/common/orchestrator/substitution.py`、`bajutsu/common/orchestrator/actions/handlers/parse_json.py` から `bajutsu/common/scenario/` へ移すパスの解析器 | 規則か範囲に反するシナリオが読み込みに失敗し、`status` がなく `until` と `timeout` を持つシナリオは読み込め、`parseJson` と `http` が 1 つのパスの解析器を共有する | なし |
| 2 | 待機で条件、`interval`、`requestTimeout` を評価 | `bajutsu/common/orchestrator/actions/handlers/http.py`、`bajutsu/common/orchestrator/loop/_functions.py` | スタブサーバーとフェイクのクロックを使うテストで、成功、早期の失敗、JSON でない本文、本文の上限、エスケープ、`parallel` の子の検査、待機の中と外での `requestTimeout` 超過、リクエスト全体の上限を確認し、リクエスト中と合間の待ちのキャンセルで、`timeout` の有無にかかわらずステップがすぐ終わることを確認 | 1 |
| 3 | 失敗の報告を作成 | `handlers/http.py` | 報告が記述どおりの条件を示し、本文を引用しないことをテストで確認 | 2、[BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence-ja.md) |
| 4 | スキーマの出力とコード生成を確認 | `bajutsu/codegen/` | `bajutsu schema` が各フィールドを一覧し、各生成器が `timeout` と同じ扱いにする | 1 |
| 5 | 日英の文書を更新 | `docs/scenarios.md`、`docs/dsl-grammar.md`、`docs/architecture.md` と日本語版 | フィールド、範囲、キャンセル時の動作を 3 ページに記載 | 3 |

## 検討した代替案

| 代替案 | 採用しなかった理由 |
|---|---|
| `beforeScenario` フックのスクリプトで待つ | 条件と結果がシナリオの外に出るため、レポートに残せない |
| `http` と `sleep` のステップを並べる | 固定の待ちは決定性の原則に反し、`sleep` は 30 秒までしか待てない |
| assertion に待機を入れる | 待つことと検査することは役割が違う。[BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait-ja.md) は、待機をステップの一部にしている |
| 状態コードの一覧でも失敗させる | 求められたのは本文の条件だった。状態コードは、後続の項目で `failOn` に加えられる |
| `interval` の指数バックオフ | 固定の間隔で、挙げた必要は満たせる。コストが現れたサービスが出てから足せる |
| `POST` の繰り返し | 繰り返した `POST` はデータを二重に作りかねないため、[BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait-ja.md) の規則を保つ |
| キャンセル時に実行中のリクエストの完了を待つ | 300 秒のリクエストは猶予時間を超え、実行がレポートを残さず終了する |
| `requestTimeout` の上限を猶予時間の内に下げる | 上限が 60 秒程度になり、90 秒かかって答える API を呼べない |

## 進捗

> 作業の進行に合わせて更新します。チェックリストは *詳細設計* の MECE な作業分解に対応し（作業単位ごとに
> 1 項目）、ログは変更内容と時期を（古い順に）記録して PR にリンクします。

- [x] 条件のモデル、フィールド、読み込み検査
- [x] 待機での本文の条件、`interval`、`requestTimeout`
- [x] 失敗の報告
- [x] スキーマの出力とコード生成
- [x] 日英の文書

ログ：

- [#2742](https://github.com/bajutsu-e2e/bajutsu/pull/2742)、2026-12-03：`http` ステップに `until`、`failOn`、`interval`、`requestTimeout` を追加しました。読み込み時の検査、デーモンスレッドで送信してキャンセルに応じる本文の条件とリクエスト全体の上限、停止時の報告、日英の文書を含みます。JSON パスのパーサーは [BE-0541](../BE-0541-var-assertion-http-status-list/BE-0541-var-assertion-http-status-list-ja.md) ですでに共有されており、コード生成の各ターゲットも `http` ステップを未対応ステップのコメントとして出力するため、単位 1 と単位 4 は既存のものを再利用して固定するにとどめました。

## 参考

- [BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps-ja.md)：`http` ステップの起点
- [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait-ja.md)：本項目が拡張する状態コード待機
- [BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step-ja.md)：パスの文法と、値の保存形
- [BE-0451](../BE-0451-explicit-sleep-step/BE-0451-explicit-sleep-step-ja.md)：本項目が避ける、上限付きの固定の待ち
- [BE-0370](../BE-0370-graceful-run-cancel/BE-0370-graceful-run-cancel-ja.md)：待機が従うキャンセル
- [BE-0522](../BE-0522-parallel-http-requests/BE-0522-parallel-http-requests-ja.md)：子が `requestTimeout` を受け付けない `parallel` ステップ
- [BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence-ja.md)：失敗の報告が頼る応答本文の記録
