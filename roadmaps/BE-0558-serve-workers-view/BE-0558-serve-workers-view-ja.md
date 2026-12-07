[English](BE-0558-serve-workers-view.md) · **日本語**

# BE-0558 — serve の Web UI で server が認識している Worker を一覧する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0558](BE-0558-serve-workers-view-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0558") |
| 実装 PR | [#2803](https://github.com/bajutsu-e2e/bajutsu/pull/2803) |
| トピック | Hosting the web UI |
<!-- /BE-METADATA -->

## はじめに

本項目は、serve の Web UI に Workers タブを加えます。タブは、server が認識している Worker をすべて並べます。
各行には、Worker が広告する capability、最後の poll の時刻、保持している job を示します。

server は、この情報をすでに workers テーブルに持っており、job の routing に使っています。ただし、
テーブルを運用者に見せるページはなく、読み出す route もありません。Worker が動いているかを知りたい admin は、
`/metrics` の出力を読むか、queued のまま動かない job から推測するしかありません。

タブは admin だけに見せます。Worker はどの org にも属さず、capability にはそれを動かす
マシンが現れるためです。

## 動機

server は、`workers` テーブルへ Worker 1 台につき 1 行を保存します。
行には、Worker の id、capability の token、最後に poll した時刻が入ります。lease の poll のたびに行が更新され、
実行中の job が lease を更新するたびにも行が更新されます。このテーブルは
[BE-0166](../BE-0166-capability-routed-queues/BE-0166-capability-routed-queues-ja.md)
で導入されました。

行が lease timeout より新しいあいだ、その Worker は live です。期限切れの lease を回収する sweep が、
それより古い行を削除します。すでに 3 つの判断がこのテーブルを読んでいます。1 つ目は、queued の job が
unroutable かどうかの判断です。2 つ目は、no-worker notice を出すかどうかの判断です。3 つ目は、Replay タブが
どの device-cloud 環境を選択肢に出すかの判断です
（[BE-0465](../BE-0465-serve-ui-device-farm-fan-out/BE-0465-serve-ui-device-farm-fan-out-ja.md)）。

server は、もう job を自分では実行しません
（[BE-0449](../BE-0449-server-runs-no-jobs/BE-0449-server-runs-no-jobs-ja.md)）。
job が走る場所は Worker だけなので、運用者は Worker を見られなければなりません。
しかしテーブルの行を返す読み出し口はなく、既存の読み出しが返す情報はテーブルの中身より少なくなっています。

`GET /api/environments` は、device-cloud 環境ごとの live な Worker の数を返します。Worker 自体は返しません。
`/metrics` は、Worker ごとに最新の lease 更新からの経過時間を返します。job を持たない Worker には
lease 更新がないので、待機中の Worker は現れません。no-worker notice は、ある job を処理できる live な
Worker がいないことを伝えます。どんな Worker が存在するか、各 Worker に何が足りないかは伝えません。

job が queued のまま動かないとき、admin は 3 つの場合を区別できません。1 つ目は、Worker が 1 台も動いていない場合です。
2 つ目は、Worker は動いているものの、job が要求する capability をどれも広告していない場合です。
3 つ目は、すべての Worker が使用中の場合です。確かめるには、各 Worker のマシンにログインするしかありません。

本項目の出荷後は、admin が Workers タブを開き、1 つの表から答えを読み取れます。誤った platform で起動した Worker は、
誤った capability を表示します。落ちた Worker は、行が lease timeout を過ぎたあとの次の取得で、表から消えます。

結果は 2 か所で確認できます。タブには、`bajutsu_unroutable_jobs` が live と数えるのと同じ Worker が並びます。
admin 以外の role には、タブは表示されず、route は 403 を返します。

## 詳細設計

### 変更前と変更後

| 観点 | 現状 | 本項目の後 |
|---|---|---|
| server が認識している Worker | どこにも表示されない | live な Worker を 1 行ずつ並べた Workers タブ |
| Worker が実行できるもの | queued のまま動かない job から推測する | Worker の capability token を軸ごとにまとめた表示 |
| Worker が待機中か使用中か | 待機中の Worker は表示されない | Worker が保持している job の id |
| 閲覧できる人 | 誰もいない（テーブルを読む route がない） | admin だけ |

lease の protocol、routing の規則、スキーマは変えません。追加するのは次の 4 つです。repository の読み出し、route、認可の項目、ページを 1 つずつ加えます。

### repository の読み出し

repository に `list_live_workers()` を加えます。このメソッドは、live な Worker ごとに 1 件を返します。
`last_seen` が lease timeout の範囲内にある Worker が live です。`lacks_live_worker` と
`live_environments` も同じ範囲を使うので、3 つのメソッドは live の定義で一致します。

各件は、次の 4 つのフィールドを持ちます。

| フィールド | 内容 |
|---|---|
| Worker の id | `workers.id` |
| capability の token | `workers.capabilities` |
| `last_seen` の経過秒数 | server の時計で計算する |
| 保持している job の id | `leased` 状態で、`leased_by` が Worker の id と等しい job |

メソッドが jobs テーブルから読むのは、id、status、`leased_by` の列です。run の materials を含みうる
`spec` と `result` は読みません。repository protocol のすべての実装にこのメソッドを加えます。

timeout より古い行は、sweep がまだ削除していなくても一覧に含めません。sweep は lease の poll で動くので、
すべての Worker が止まると poll がなくなり、古い行がテーブルに残ることがあります。live な行だけを
並べれば、ページは unroutable の件数と食い違いません。

### route と認可

新しい route `GET /api/workers` が、次の形で返します。

```json
{
  "workers": [
    {
      "id": "worker-4821",
      "capabilities": ["platform:ios", "kind:simulator", "host:darwin", "machine:3f2a"],
      "lastSeenSecondsAgo": 4.2,
      "leasedJobs": ["17"]
    }
  ],
  "leaseTimeoutSeconds": 120
}
```

route は、Worker の id の順に並べて返します。`required_role` では `/api/orgs` の項目の隣に置き、`admin` を返します。
editor と viewer には 403 を返します。

理由は `/api/orgs` と同じです。答えには、特定のテナントのものではないインフラの情報が含まれます。
token には `machine:<id>` と、接続中の device の family が入ります。

パスは意図して複数形にします。Worker の protocol は `/api/worker/` の下にあり、共有の Worker token で認証します。
`_is_worker_route` は、末尾のスラッシュを含めてこの接頭辞に一致させます。新しいパスは一致しません。
サインイン済みの運用者は新しい route に届きます。GitHub OAuth を設定した後は、Worker の token は届きません。
トークン 1 つで運用する構成では、共有 token が全 endpoint に届きます。`/api/orgs` と同じ扱いです。

queue を持たない server には workers テーブルがありません。その場合、route は、store のない `/api/orgs` と
同じ拒否を返します。

boot の読み出しの capability ブロックには、`orgs` の項目に倣った `workers` の項目を加えます。項目は、
呼び出し元が admin かどうかと、server が queue を持つかどうかを報告します。どちらかが欠けるときは理由を添えます。
ページは、項目が利用可能と答えたときに一覧を取りに行きます。

### Workers タブ

タブは Orgs タブに倣います。トップバーには、初期状態で隠したボタンを加えます。新しいセクションには、
更新ボタンと表を置きます。新しい ES モジュール `serve.workers.mjs` が一覧を取得して描画します。
モジュールは、Worker の id と token を、ほかのモジュールと同じ `esc` ヘルパーでエスケープします。
どちらの値も Worker 自身の lease body から届き、server は文字列化するだけだからです。
ほかのセクションと同じく、すべてのセクションの評価が終わった後に、エントリモジュールがこのモジュールの
init 関数を呼びます。

タブは、開いたときに一覧を取得します。更新ボタンを押すと、もう一度取得します。ボタンの隣に取得時刻を表示するので、止まった経過時間が live に見えることはありません。ページは poll しません。
admin がこのページを読むのは、その場の 1 つの問いに答えるためです。

各行には 4 つの列があります。

| 列 | 内容 |
|---|---|
| Worker | Worker の id |
| Capabilities | 最初のコロンより前の文字列（`platform` や `device` など）ごとにまとめた token |
| Last seen | 経過時間（「4 s ago」など） |
| Jobs | 保持している job の id。保持していなければ「idle」 |

token をまとめるのは、server ではなくブラウザです。そうすれば、新しい routing の軸が増えても、
server を変えずに表示できます。まとめ方はコロンだけに依存するためです。

live な Worker がいないときは、空の状態を表示します。lease timeout のあいだに poll した Worker がいないこと、
Worker が起動するまで queued の job は待つことを伝えます。timeout はレスポンスから読むので、文面は server の
設定と一致します。

### テストとドキュメント

repository の読み出しには、規則ごとに 1 つずつテストを書きます。古い行は含めません。leased の job は
Worker に紐づけます。完了した job は紐づけません。

route には、role ごとのテストを書きます。admin は一覧を受け取ります。editor と viewer は 403 を受け取ります。
queue を持たない server のテストも別に書きます。

ページには、run-set のテストの型に倣ったブラウザ水準のテストを書きます。admin にはタブと行が見え、
admin 以外にはタブが見えないことを確かめます。

`docs/` の Web UI のページとその `docs/ja/` の対訳に、タブの説明を加えます。`docs/architecture.md` の
モジュール一覧とその対訳には、新しいモジュールと新しい route を加えます。

### 作業分解

| 単位 | 作業 | 前提 |
|---|---|---|
| 1 | repository の protocol とすべての実装に `list_live_workers()` を加え、テストを書く | なし |
| 2 | `GET /api/workers`、`required_role` の admin 項目、`workers` capability を加え、テストを書く | 1 |
| 3 | Workers タブ（ボタン、セクション、`serve.workers.mjs`、ブラウザ水準のテスト）を加える | 2 |
| 4 | Web UI とアーキテクチャのドキュメントを両言語で更新する | 3 |

## 検討した代替案

| 代替案 | 採らなかった理由 |
|---|---|
| サインイン済みのすべての role に一覧を見せる | editor や viewer に、どの org にも属さないマシンの識別子と device の family が見えてしまいます。あるテナントが、別のテナントの Worker が何の上で動くかを読めることになります。 |
| 呼び出し元の org の job を処理した Worker だけを見せる | 待機中の Worker は org を持たないので、一覧に載せられません。ページが答えるべき問いに答えられなくなります。 |
| 古い行を stale の印つきで並べる | 停止した Worker の行は、次の lease の poll まで残ります。同じ構成でも admin ごとにページが変わり、一覧が unroutable の件数と食い違います。 |
| Usage タブに一覧を加える | Usage は消費量を示し、run のたびに変わります。Worker の一覧は構成に応じて変わり、Usage にはない admin の制限が必要です。 |
| 各行にマシン名、バージョン、device の一覧を加える | lease の request に新しいフィールドを、テーブルに新しい列を加える必要があります。スキーマと protocol の変更なので、既存のデータでは答えられないことがページで見えてから、別の項目で扱います。 |
| タブを開いているあいだ一覧を poll する | 手動の更新で問いには答えられます。poll は、開いているタブの数だけ query を増やします。admin から要望があれば、別の項目で加えます。 |

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 単位 1 — repository の `list_live_workers()`
- [x] 単位 2 — `GET /api/workers`、admin の制限、`workers` capability
- [x] 単位 3 — Workers タブ
- [x] 単位 4 — 両言語のドキュメント

ログ：

- [#2803](https://github.com/bajutsu-e2e/bajutsu/pull/2803)：4 単位すべてを実装しました。Workers は、Orgs と同じ Admin 画面の項目にしました。実際のワーカーは 100 を超える
  トークンを広告するため、行はプラットフォームとデバイスの要約にして、トークンは横のパネルに
  表示します。軸には名前を付け、`cap:` と `setting:` は名前と経路の対応表にします。

## 参考

- [BE-0166](../BE-0166-capability-routed-queues/BE-0166-capability-routed-queues-ja.md)：workers テーブルと live な Worker の範囲
- [BE-0449](../BE-0449-server-runs-no-jobs/BE-0449-server-runs-no-jobs-ja.md)：job が走る唯一の場所としての Worker
- [BE-0465](../BE-0465-serve-ui-device-farm-fan-out/BE-0465-serve-ui-device-farm-fan-out-ja.md)：`GET /api/environments`、既存でもっとも近い読み出し
- [BE-0375](../BE-0375-serve-org-lifecycle-management/BE-0375-serve-org-lifecycle-management-ja.md)：admin の制限とタブの出し分けを本項目が踏襲する Orgs タブ
