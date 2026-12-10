[English](BE-0551-run-set-check-evidence-links.md) · **日本語**

# BE-0551 — GitHub の check から各シナリオの証跡と run-set の一覧へリンクする

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0551](BE-0551-run-set-check-evidence-links-ja.md) |
| 提案者 | [@paihu](https://github.com/paihu) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0551") |
| 実装 PR | [#2715](https://github.com/bajutsu-e2e/bajutsu/pull/2715) |
| トピック | 外部サービスとの連携 |
| 関連 | [BE-0500](../BE-0500-run-set-github-check/BE-0500-run-set-github-check-ja.md), [BE-0544](../BE-0544-serve-evidence-share-url/BE-0544-serve-evidence-share-url-ja.md), [BE-0241](../BE-0241-stats-run-drilldown/BE-0241-stats-run-drilldown-ja.md) |
<!-- /BE-METADATA -->

## はじめに

この項目は、`run-set` のグループを表す GitHub の check run から、`serve` の証跡へのリンクを張ります。check の表に並ぶ各シナリオは、Evidence タブで開く自分の run へリンクします。合格したシナリオにもリンクが付きます。check には、グループのすべての run を並べる一覧ページへのリンクも付きます。

リンクを有効にするには、オペレーターが `serve` に公開アドレスを教えます。公開アドレスは環境変数 `BAJUTSU_PUBLIC_URL` に書きます。この環境変数がなければ、check は今の形のままです。

## 動機

[BE-0500](../BE-0500-run-set-github-check/BE-0500-run-set-github-check-ja.md) により、`serve` は `run-set` のグループを、プルリクエスト上の1つの GitHub の check run として公開できます。check の表は、合格しなかった各シナリオを挙げます。各行には結果と、理由の1行目が載ります。

その1行より詳しく知りたいレビュアーは、プルリクエストを離れる必要があります。`serve` を開き、シナリオ名と時刻を手がかりに履歴を探します。合格したシナリオは、check の上では件数としてしか現れません。合格したシナリオの証跡には、check からまったくたどり着けません。

`serve` には、証跡ごとのアドレスがすでにあります。[BE-0544](../BE-0544-serve-evidence-share-url/BE-0544-serve-evidence-share-url-ja.md) の共有用の Uniform Resource Locator (URL) は、1つの run を Evidence タブで開きます。[BE-0241](../BE-0241-stats-run-drilldown/BE-0241-stats-run-drilldown-ja.md) のディープリンクは、History タブを run id の集合で絞り込みます。check に欠けているのは、これらのアドレスの起点です。check を書き込む配信ループは、どのリクエストとも切り離されて動きます。また、`serve` には自分の公開アドレスを表す設定がありません。OAuth のサインイン用の設定 `BAJUTSU_OAUTH_GITHUB_REDIRECT_URI` は公開アドレスを含みます。ただし、サインインを使わない構成ではこの設定がありません。

実装後に観察できる違いは、次の2点です。

| 場所 | 変わる点 |
|---|---|
| check の表の各行 | そのシナリオの run を Evidence タブで開くリンクが付く。合格した行にも付く |
| check の **Details** リンク | グループの run だけに絞った History タブを開く |

## 詳細設計

### 公開アドレス

`serve` は、自分の公開アドレスを `BAJUTSU_PUBLIC_URL` から読みます。たとえば `https://bajutsu.example.com` です。公開アドレスの条件は次の表のとおりです。

| 条件 | 内容 |
|---|---|
| 形式 | `http` か `https` で始まり、サーバー名を含む絶対アドレス |
| パス | オリジンだけを指し、`/` 以外のパスを持たない。`serve` の Web UI は `/api/runs` のような絶対パスを呼ぶので、`serve` はパスの接頭辞の下では動かさない |
| クエリとフラグメント | 含めない |
| 末尾のスラッシュ | `serve` が取り除く |

sink ファイルに `github-check` の sink があるとき、`serve` は起動時に公開アドレスを検査します。条件を破る公開アドレスでは、`serve` は終了コード2で止まります。形式の誤った sink ファイルと同じ扱いです。環境変数がなければ、check にリンクは付きません。その場合の出力は、[BE-0500](../BE-0500-run-set-github-check/BE-0500-run-set-github-check-ja.md) が書くものと変わりません。

### スナップショット

[BE-0500](../BE-0500-run-set-github-check/BE-0500-run-set-github-check-ja.md) の `completed` スナップショットは、合格しなかったシナリオごとに1行を持ちます。この項目は、合格したシナリオの行も加えます。合格した行の結果は `passed` で、理由は空です。

各行には、ジョブが run を生んだ場合に、その run id も加わります。run を持たないまま終わるジョブもあります。利用者が取り消したジョブ、`failFast` が飛ばしたジョブ、worker がいなくなったジョブです。

スナップショットは `total` と `passed` の件数を保ちます。今の check のタイトルは行の数を数えます。これを `total` から `passed` を引いた数に変えます。合格した行が失敗として数えられることはありません。全件合格のグループでも表は描かれるので、合格した行のリンクが現れます。この変更より前に保存されたスナップショットには、合格した行がありません。そのためタイトルは以前と同じです。

### check の出力

公開アドレスがあるとき、check の summary の先頭には run-set の一覧へのリンクが付きます。表には **Evidence** 列が加わります。run id を持つ行は、その run へリンクします。

```text
<公開アドレス>/?tab=evidence&run=<run id>&org=<グループの org>
```

リンクにはグループの org を含めます。複数の org に属するサインイン済みの利用者には、その org への切り替えが提示されます。共有リンクの scenario パラメーターは付けません。グループの run は1つにつき1つのシナリオを持つので、run だけでシナリオが決まるからです。

表は、合格しなかったシナリオを [BE-0500](../BE-0500-run-set-github-check/BE-0500-run-set-github-check-ja.md) と同じ順で先に並べます。合格したシナリオはその後に続きます。GitHub は summary を 65,535 文字までに制限します。リンク付きの1行はおよそ200文字なので、300前後のシナリオまでなら全行が収まります。

それより大きいグループは上限に達します。既存の切り詰めは表の下から行を落とすので、合格した行から先に消えます。最後の行は、省いた行の数を示し、run-set の一覧へリンクします。グループの大きさにかかわらず、レビュアーはすべての run にたどり着けます。

公開アドレスがなければ、表は [BE-0500](../BE-0500-run-set-github-check/BE-0500-run-set-github-check-ja.md) の形を保ちます。Evidence 列も、合格した行も、一覧へのリンクも付きません。

### Details リンク

GitHub は、check run の `details_url` を check の **Details** リンクとして表示します。公開アドレスがあるとき、check run を扱うすべての呼び出しが `details_url` に run-set の一覧を設定します。作成、引き継ぎ、更新の呼び出しがすべて対象です。

このため **Details** リンクは、check が queued として現れた時点から使えます。後のグループが check run を引き継ぐと、リンクも新しいグループを指します。

### run-set の一覧

run-set の一覧は、1つのグループの run だけに絞った History タブです。

```text
<公開アドレス>/?tab=history&group=<グループ id>
```

ページは `GET /api/run-set/<グループ id>` でグループを読みます。このエンドポイントは、呼び出し元が属する org だけに読み取りを制限しています。ページは次に、グループのジョブが持つ run id で履歴を絞り込みます。絞り込みは [BE-0241](../BE-0241-stats-run-drilldown/BE-0241-stats-run-drilldown-ja.md) の仕組みを使い、**clear** でこれまでどおり解除できます。

グループ id はリクエストのパスに入ります。そのためページは、共有リンクが run id に課すのと同じ文字種でグループ id を先に検査します。グループの読み取りに失敗したときは、一覧にエラーを表示します。壊れたリンクが、run のないグループに見えることはありません。

History タブは、通常、利用者が選んだラベルの区画にある run を読みます。run-set は別のラベルで動くことがあります。絞り込みがグループのリンクに由来する間、ページは選択中のラベルではなくすべてのラベル（`*` の区画）を読みます。別のラベルで動いたグループも表示されます。ラベルは制約ではありません。

History タブは、利用中の org の最新200件の run を並べます。このため run-set の一覧には2つの制約があります。

| 制約 | 起きること |
|---|---|
| 件数の範囲 | run が最新200件の外に出たグループは、実際より少ない行しか表示しない |
| org の違い | 利用中の org がグループの org と異なる利用者には、切り替えるまで行が出ない |

[BE-0241](../BE-0241-stats-run-drilldown/BE-0241-stats-run-drilldown-ja.md) のディープリンクにも同じ2つの制約があります。この項目は、履歴の読み取り範囲を広げません。

### 公開アドレスをリクエストから読まず、設定で持つ理由

`serve` へのリクエストは `Host` ヘッダーを運びます。`POST /api/run-set` のリクエストの `Host` を、グループと一緒に保存する方法も考えられます。それでも設定で持つほうを選ぶ理由は3つあります。

| 観点 | リクエストの `Host` を使うと起きること |
|---|---|
| プロトコル | Transport Layer Security (TLS) を終端するプロキシは `http` で転送する |
| 到達性 | プライベートネットワーク内の CI ランナーは、内部名で `serve` を呼ぶことがある |
| 信頼 | ワイルドカードで bind すると、`Host` の許可リストが無効になる |

`serve` は `X-Forwarded-Proto` ヘッダーを読まないので、`https` と `http` を区別できません。また、プライベートネットワークの外にいるレビュアーは、内部名を開けません。

もっとも重いのは信頼の観点です。今は、呼び出し元から来た値はすべて、無害なコードスパンとして check に載ります。呼び出し元の `Host` からリンクを作ると、この前提が崩れます。グループを登録できる呼び出し元なら誰でも、好きなアドレスをクリックできるリンクとして check に置けてしまいます。しかも GitHub は、その check を App の名前で表示します。

### 基本原則

| 原則 | この項目での扱い |
|---|---|
| 判定にモデルを置かない | リンクは、グループの結論も各行の結果も変えない。check を書くのも読むのも言語モデルではない |
| 決定性 | スナップショットと出力は、引き続きジョブの状態、終了コード、マニフェストから作る。配信ループが判定の後に作る |
| アプリ非依存 | 公開アドレスは `serve` に対するオペレーターの設定であり、runner、ドライバー、worker は変わらない |

### ドキュメント

`docs/self-hosting.md` では、1つの節が GitHub の check run を扱います。その節に、環境変数、リンク、run-set の一覧を書き足します。英語と日本語の両方を更新します。

## 検討した代替案

| 案 | 採らない理由 |
|---|---|
| 登録するリクエストから公開アドレスを読む | 上の表の3つの理由による |
| `BAJUTSU_OAUTH_GITHUB_REDIRECT_URI` から公開アドレスを導く | トークンだけの構成には、この環境変数がない。パスもアプリではなく OAuth のコールバックを指す |
| 公開アドレスを sink に持たせる | `github-check` の sink に `serveUrl` を足せば、設定をこの機能に閉じられる。しかし公開アドレスは1つの宛先ではなく `serve` に属する。sink が2つあれば同じ値を繰り返すことにもなる |
| run-set のリンクに run id を並べる | [BE-0241](../BE-0241-stats-run-drilldown/BE-0241-stats-run-drilldown-ja.md) の `?tab=history&runs=…` ならページの変更は要らない。ただしリンクは run 1件ごとに約30文字伸び、500シナリオのグループでは約15 KB になる。そこまで長いリンクを拒むプロキシもある。グループ id なら、大きさによらずリンクは短い |
| 合格しなかったシナリオだけにリンクを付ける | どの大きさのグループでも summary の上限に収まる。しかし、レビュアーが見たい合格したシナリオの証跡を隠してしまう。合格した行から落とす方式なら、大きいグループでは同じ結果になり、小さいグループでは合格した行も残る |

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] `BAJUTSU_PUBLIC_URL` と起動時の検査
- [x] `completed` スナップショットへの合格した行と run id の追加
- [x] Evidence 列、一覧へのリンク、合格した行から落とす切り詰め
- [x] check run のすべての呼び出しへの `details_url`
- [x] Web UI の `?tab=history&group=` リンク
- [x] 英語と日本語のドキュメント

ログ：

- 2026-12-02 — [#2715](https://github.com/bajutsu-e2e/bajutsu/pull/2715) で項目を提案し、6つの単位をすべて実装しました。`BAJUTSU_PUBLIC_URL` を設定するとリンクが有効になり、オリジンでない値では `serve` が起動を拒否します。スナップショットは、すべてのシナリオを run id とともに並べます。check は各 run へリンクし、要約の先頭と `details_url` から run-set の一覧へリンクします。要約の上限では、合格した行から落とします。History タブは `?tab=history&group=` をすべてのラベルにわたって読みます。

## 参考

- [BE-0500 — run-set のグループを GitHub の check run として公開する](../BE-0500-run-set-github-check/BE-0500-run-set-github-check-ja.md)：check run とその出力
- [BE-0544 — serve の run、シナリオ、ステップを URL で共有](../BE-0544-serve-evidence-share-url/BE-0544-serve-evidence-share-url-ja.md)：1つの run を Evidence タブで開くアドレス
- [BE-0241 — Stats ダッシュボードから対象の run へドリルダウンする](../BE-0241-stats-run-drilldown/BE-0241-stats-run-drilldown-ja.md)：History タブの絞り込み
- [GitHub のドキュメント：check runs](https://docs.github.com/en/rest/checks/runs)：`details_url` と出力の上限
