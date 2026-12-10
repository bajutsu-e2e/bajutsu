[English](BE-0532-web-app-version-provenance.md) · **日本語**

# BE-0532 — web の実行がテストしたデプロイ済みアプリの版を記録する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0532](BE-0532-web-app-version-provenance-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0532") |
| 実装 PR | [#2781](https://github.com/bajutsu-e2e/bajutsu/pull/2781) |
| トピック | Verification & coverage |
<!-- /BE-METADATA -->

## はじめに

web の実行の `manifest.json` には、どのシナリオをどのツールで走らせたかが残ります。しかし、テストしたデプロイ済みサイトのどの版かは残りません。[BE-0506](../BE-0506-run-code-identity/BE-0506-run-code-identity-ja.md) はモバイルターゲットのアプリバイナリを記録しましたが、web ターゲットは対象外にしました。web ターゲットが指すのは Uniform Resource Locator (URL) で、ハッシュを取れるバイナリがないためです。

そこで、web ターゲットに任意の `subject.version` ブロックを加えることを提案します。ブロックは、デプロイ済みの版をどこから取るかを示します。取り先は、サイトが返す小さな JSON か、`beforeRun` フックが書いた値です。ランナーは run ごとに一度だけ版を読み、`provenance.targets.<name>.app.version` に記録します。読めなかった場合は、理由つきの欠落として残し、判定は変えません。

## 動機

web の回帰テストは、ステージングなどのデプロイ済み環境に対して走るのが普通です。シナリオが失敗したとき、最初に知りたいのは、どの版のサイトで失敗したかです。いまの `provenance` には web ターゲットのアプリ情報がないため、実行の証跡からは答えられません。レビュアーはデプロイ用のチャンネルで尋ねることになり、その答えが古くなっていることもあります。

同じ欠落は、複数の run をまたぐ見方もぼかします。`bajutsu flakiness` は `scenarioHash` で run をまとめます。デプロイの前は通り、後に失敗するシナリオは、サイトが退行したのに不安定に見えます。各 run に版が残っていれば、テストの不安定さと退行を区別できます。テストした版の記録は、監査が求める証跡にもなります。

値そのものは、すでに手元にあります。デプロイ済みサイトは、`/version.json` のようなパスで版を返すことが多いです。`beforeRun` フックなら、チームが好む方法で同じ値を読めます。[BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md) により、フックはシナリオへ値を `${hooks.<name>.<key>}` として渡せます。ところが、その値を証跡へ載せる経路はありません。

変更後は、次の 4 点で成果を確かめられます。

- 版 `2026.11.3` を返すサイトへの web の run が、manifest の `provenance.targets.web.app.version` に同じ版を持つこと
- `report.html` のターゲットの見出し行に版が出て、`ctrf.json` の `environment` にも版が入ること
- serve の run 履歴で、1 つの版の run を一覧できること
- エンドポイントが落ちていても、run の合否が本来のままであること（manifest には `version: null` と、理由を示す `unavailable.version` を記録）

## 詳細設計

### 設定

web ターゲットに、任意の `subject.version` ブロックを加えます。置き場所は `subject.url` の隣です。ブロックには 2 つの形があり、`from` で選びます。最初の形は URL を読みます。

```yaml
targets:
  web:
    platform: web
    subject:
      url: https://app.example.test/
      version:
        from: url
        url: https://app.example.test/version.json
        jsonPath: version        # JSON 本文の中を指すドット区切りのパス
        commitPath: commit       # 任意
```

2 つ目の形は、`beforeRun` エントリの出力を読みます。

```yaml
      version:
        from: hook
        hook: env                # このターゲットの hooks.beforeRun のエントリ名
        key: app_version         # そのエントリが $BAJUTSU_OUTPUT に書くキー
        commitKey: app_commit    # 任意
```

ターゲットの設定グループ `app` は、[BE-0470](../BE-0470-subject-group-rename/BE-0470-subject-group-rename-ja.md) で `subject` に改名されました。設定の読み込みは、デバイスの操作が始まる前に、次の 4 つの誤りを拒否します。

- `web` 以外のプラットフォームに置いた `subject.version` ブロック
- 同じターゲットの `beforeRun` のどのエントリも指さない `hook` を持つ `from: hook` ブロック（解決できない `${hooks.*}` のトークンを run が拒否するのと同じ規則）
- `subject.url` とスキーム、ホスト名、ポートのいずれかが異なる `url` を持つ `from: url` ブロック
- `mask: true` のエントリを指す `from: hook` ブロック（スタンプは平文のメタデータで、マスクした値の置き場ではないため）

### 版の読み取り

ランナーは、値を run ごとに一度だけ読みます。読むのは、そのターゲットの `beforeRun` フックが終わった後で、最初のシナリオのリースより前です。フックが応答するサーバーを起動する場合があるためです。

`from: url` では、ランナーは `GET` を 1 回送ります。リダイレクトを含む読み取り全体のタイムアウトは 10 秒です。資格情報は送りません。リダイレクトは、同じオリジンの中でだけ、最大 5 回まで辿ります。本文は最大 64 KiB まで読み、JSON として解析します。入れ子が深すぎる場合を含め、解析できない本文はすべて `version-body-unparsable` として記録します。`jsonPath` の値を取ります。`commitPath` を指定した場合は、そのパスの値を取ります。値は文字列か数値でなければなりません。数値の場合は本文に書かれた数字をそのまま保つので、`1.10` は `1.10` のままです。前後の空白を除いたテキストで保存します。空になった値は欠落とみなし、`json-path-missing` を記録します。再試行や待機はしないので、run に増えるのは最大でも 6 回のリクエストです。

`from: hook` では、指定された `beforeRun` エントリがすでに書いた出力から値を取ります。取り先は、そのエントリの `$BAJUTSU_OUTPUT` ファイルだけです。ランナーは、フックの値からも前後の空白を除きます。空になった値は欠落とみなし、`hook-output-missing` を記録します。

どちらの読み取りにも、Large Language Model (LLM) は関わりません。値はメタデータで、判定には入りません。

### 記録する内容

ランナーは、`provenance.targets` にある web ターゲットのエントリへ `app` グループを加えます。コミットを設定した場合は、`appSource` グループも加えます。[BE-0506](../BE-0506-run-code-identity/BE-0506-run-code-identity-ja.md) は、読む元を何も設定していないターゲットからグループを省きます。本項目もその規則を保ちます。`subject.version` のない web ターゲットには、これまでどおりどちらのグループもありません。

| キー | 内容 |
|---|---|
| `app.version` | サイトまたはフックから読んだテキスト |
| `appSource.commit` | デプロイされたコミット。`commitPath` か `commitKey` を指定したときだけ入る |

読めなかった値は [BE-0506](../BE-0506-run-code-identity/BE-0506-run-code-identity-ja.md) に従います。キーは `null` のままスタンプに残り、隣の `unavailable` マッピングが固定の集合から理由を示します。生のエラーメッセージはスタンプに入れません。ホスト名やトークンを含むことがあるためです。コミットには、[BE-0506](../BE-0506-run-code-identity/BE-0506-run-code-identity-ja.md) がアプリのビルド元のコミットに使うキーをそのまま使います。読み手は、どのプラットフォームでも同じキーでその事実を探せます。デプロイ済みのサイトには比べる作業ツリーがないので、このグループに `uncommitted` キーは入りません。同じく、`app` グループが持つのは `version` だけです。デプロイ済みのサイトにはハッシュを取るバイナリがないので、`hash`、`hashKind`、`buildNumber` のキーは入りません。キーがないのは欠落ではなく省略であり、どの出力も理由を表示しません。

本項目は次の 5 つのコードを加えます。理由は、読めなかったキーごとに記録します。`jsonPath` を読めて `commitPath` に値がない本文では、版は記録されます。

| コード | 意味 |
|---|---|
| `version-fetch-failed` | 接続に失敗した、タイムアウトした、オリジン外へ転送された、またはリダイレクトの上限を超えた |
| `version-http-error` | 応答のステータスが 2xx ではなかった |
| `version-body-unparsable` | 本文が大きすぎる、JSON ではない、または値が文字列でも数値でもない |
| `json-path-missing` | JSON 本文の指定パスのいずれかに値がないか、値が空 |
| `hook-output-missing` | 指定したフックが、設定したキーの値を書かなかったか、空の値を書いた |

これらのキーがない run は、[BE-0506](../BE-0506-run-code-identity/BE-0506-run-code-identity-ja.md) と同じく古い run として扱います。manifest の `schemaVersion` は、その項目に倣って 1 つ上げます。

### 版の URL をサイトと同じオリジンに限る理由

設定した URL へランナーがリクエストを送ること自体は、新しくありません。[`http` ステップ](../../docs/reference/scenario/README.md) は、すでにランナーからリクエストを送っています。ブラウザも、すでに `subject.url` を訪れています。

`from: url` を同一オリジンに限る規則は、この形がランナーの届く範囲を、run がすでに持つ範囲より広げないことを保証します。ブラウザはすでに `subject.url` のオリジンを読み込み、run はその内容を証拠として記録します。同じオリジンから取る版は、新しいものを何も晒しません。

版を別のホストで配信するチームは、代わりに `from: hook` を使います。フックの場合は、ワーカーのコマンド実行ポリシー ([BE-0492](../BE-0492-worker-command-execution-policy/BE-0492-worker-command-execution-policy-ja.md)) が、そのコマンドを実行するかどうかをすでに決めています。アップロードされた設定が発するランナー側のリクエスト全般（`http` ステップを含む）への防御は、別の課題であり、本項目では扱いません。

### スタンプの表示先

[BE-0506](../BE-0506-run-code-identity/BE-0506-run-code-identity-ja.md) は、`report.html` の見出しにターゲットごとの 1 行を出し、欠落は `unavailable` の項目として示します。web ターゲットの行には、版と、設定した場合はコミットが加わります。ハッシュと未コミットの印は出しません。web ターゲットはどちらも設定しないので、いまの代替表示では、読み取りが終わらなかったかのように「unknown」が出てしまうためです。版の欠落は、理由つきで「unknown」と読めます。`ctrf.json` も、`environment` に `app.version` と `appSource.commit` を同じ形で載せます。

現在、`_run_provenance` はスタンプの 3 つのスカラー値（`scenarioHash`、`toolVersion`、`gitRevision`）を serve のジョブ記録へ写しています。データベースのマイグレーションで、ジョブとターゲット名をキーとして、web ターゲットごとの 1 行を持つ子テーブルを加えます。run 履歴の一覧は、このテーブルで絞り込めます。web ターゲットが複数ある run では、いずれかのターゲットの版が指定した値に等しいとき、絞り込みに一致します。読み手は、特定のデプロイ版の run だけを一覧できます。

### 対象外

**版によるグルーピング。** `bajutsu flakiness` と `stats` は、これまでどおり `scenarioHash` でまとめます。`app.version` でグループを分けるのは、[BE-0506](../BE-0506-run-code-identity/BE-0506-run-code-identity-ja.md) が `app.hash` について挙げる後続作業と同じものです。本項目はフィールドを記録するだけで、グルーピングは変えません。

**応答ヘッダーを取り先にすること。** デプロイ済みサイトが版をヘッダーで返す場合があります。`from: header` の形は、スタンプを変えずに後から加えられます。

**ページから読む版。** Document Object Model (DOM) を読むステップが得る版は、シナリオごとの別の事実です。本項目では記録しません。

### 作業の分解

1. ターゲットのスキーマへの `subject.version` ブロックの追加（読み込み時の 4 つの検査と、スキーマのテスト付き）
2. 2 つの形の読み取り処理の追加（戻り値は、値か、固定の集合のコード）
3. web ターゲットごとの版の計算（run ごとに一度、`beforeRun` のエントリの後で。[BE-0506](../BE-0506-run-code-identity/BE-0506-run-code-identity-ja.md) の識別情報へ統合し、`schemaVersion` を上げる）
4. `ctrf.json`、`report.html`、serve の記録への版の表示と、履歴の絞り込み、および serve の記録の新しい子テーブルとそのマイグレーションの追加
5. `docs/` と `docs/ja/` へのキーの記載と、`provenance` を述べる `DESIGN.md`、`docs/architecture.md` の更新

各単位に、それぞれのユニットテストを付けます。読み取りのテストは、ローカルのテストサーバーから小さな JSON を返し、値、任意のコミット、5 つのコードを確かめます。コードの内訳は、閉じたポート、500 応答、JSON ではない本文、存在しないパス、キーを書かなかったフックです。本文 `{"version": 1.10}` が `"1.10"` として記録されることも確かめます。64 KiB を超える本文と、`jsonPath` にオブジェクトを持つ本文も確かめます。どちらも `version-body-unparsable` になります。パーサーの許す深さを超えて入れ子になった本文も同じコードになり、run の合否は変わりません。空の値は、それぞれの形の欠落コードになります。スキーマのテストは、マスクしたエントリを指す `from: hook` ブロックが拒否されることを確かめます。リダイレクトのテストは、オリジン外への転送が `version-fetch-failed` になることを確かめます。リダイレクトのループも同じコードになります。欠落のテストは、落ちているエンドポイントを指すターゲットで run を走らせます。その合否が、`subject.version` のない同じ run の合否と等しいことを確かめます。

## 検討した代替案

### 版を run の `label` に入れる

`label` は自由記述なので、統計や絞り込みは形に頼れません。`provenance` の下の構造化されたキーなら、文章を解析せずに読み、比べ、絞り込めます。

### 版を `notify` のメッセージに書く

通知はチャンネルに届きますが、run 自身の記録には何も残りません。後から `manifest.json` や履歴を読む人は、どの版が走ったかを知れないままです。

### フックだけを許し、URL は取得しない

フックなら、ランナーはネットワークに出ず、オリジンの規則も要りません。ただし、`/version.json` を読む同じ小さなスクリプトを、どのチームも書くことになります。同一オリジンの規則なら、よくある場合を 3 行の設定で済ませられ、ランナーはすでに訪れているサイトの中にとどまります。規則が除く場合のために、フックの形は残します。

### `from: url` に任意の URL を許す

別のホストが配信する版も取れるようになります。一方で、`subject.version` の届く範囲が、テスト対象のサイトの外へ広がります。オリジンをまたぐ場合は、フックの形がすでに扱えます。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] `subject.version` ブロックと読み込み時の検査を加える
- [x] `url` と `hook` の読み取り処理を加える
- [x] web ターゲットを run ごとに一度だけスタンプし、`schemaVersion` を上げる
- [x] `ctrf.json`、`report.html`、serve の履歴に版を表示する
- [x] 日英のドキュメント、`DESIGN.md`、`docs/architecture.md` を更新する

ログ：

- 2026-12-06 — [#2781](https://github.com/bajutsu-e2e/bajutsu/pull/2781) で 5 つの単位をまとめて実装

設計から踏み込んだ点は次のとおりです。

- プラットフォームの検査に専用のバリデータは要りませんでした。iOS と Android の `subject` モデルはすでに未知のキーを拒否するため、どちらでも `subject.version` は読み込みで失敗します。テストでそれを固定しました。
- クレデンシャルを含む URL は、読み込みで拒否します。読み取りはクレデンシャルを送らないためです。
- ランナーは `beforeRun` の出力を識別情報の読み取りへ渡します。`hooks` コンポーネントが持ち込んだエントリは、まずそのターゲットのスコープで探します（[BE-0512](../BE-0512-reusable-hook-components/BE-0512-reusable-hook-components-ja.md)）。
- 履歴の絞り込みは `GET /api/runs` の `appVersion` クエリです。UI にコントロールはありません。データベース経路は子テーブルを引き、アーティファクトストア経路は run の要約の `appVersions` を読みます。
- `DESIGN.md` はビルドの識別情報を述べていないため、変更は不要でした。

## 参考

- [BE-0506](../BE-0506-run-code-identity/BE-0506-run-code-identity-ja.md)：`provenance` のスタンプにアプリの情報を加え、web ターゲットを対象外にしました。
- [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md)：`beforeRun` フックと、`hook` の形が読む出力を定めました。
- [BE-0392](../BE-0392-scenario-before-after-hooks/BE-0392-scenario-before-after-hooks-ja.md)：シナリオ単位のフックの段階を導入しました。
- [BE-0492](../BE-0492-worker-command-execution-policy/BE-0492-worker-command-execution-policy-ja.md)：ワーカーが設定のコマンドを走らせるかどうかの決定。
- [BE-0470](../BE-0470-subject-group-rename/BE-0470-subject-group-rename-ja.md)：`app` グループを `subject` に改名しました。
- [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit-ja.md)：`provenance` のスタンプを導入しました。
