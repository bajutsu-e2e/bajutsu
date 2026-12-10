[English](BE-0492-worker-command-execution-policy.md) · **日本語**

# BE-0492 — 設定が宣言したコマンドを実行するかを worker が判断する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0492](BE-0492-worker-command-execution-policy-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0492") |
| 実装 PR | [#2494](https://github.com/bajutsu-e2e/bajutsu/pull/2494)（単位 1〜8） |
| トピック | セキュリティ強化 |
| 関連 | [BE-0063](../BE-0063-git-config-source/BE-0063-git-config-source-ja.md)、[BE-0073](../BE-0073-serve-zip-bundle-upload/BE-0073-serve-zip-bundle-upload-ja.md)、[BE-0090](../BE-0090-uploaded-config-command-execution/BE-0090-uploaded-config-command-execution-ja.md)、[BE-0121](../BE-0121-serve-csrf-host-allowlist/BE-0121-serve-csrf-host-allowlist-ja.md)、[BE-0166](../BE-0166-capability-routed-queues/BE-0166-capability-routed-queues-ja.md)、[BE-0449](../BE-0449-server-runs-no-jobs/BE-0449-server-runs-no-jobs-ja.md)、[BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability-ja.md) |
<!-- /BE-METADATA -->

## はじめに

本提案では、設定が宣言したコマンドを実行するかどうかの判断を、サーバーから worker に移します。
設定は、ランを実行するマシンの上で Bajutsu に走らせるコマンドを宣言できます。現在は
`services.server.cmd`、`subject.build`、`driver.runner.build` がそれにあたります。今は `serve` の
2つのオプションが、そうしたコマンドを実行するかを決めています。`--upload-exec` はアップロードされた
バンドルのサーバーのコマンドを統制し、`--allow-remote-build` は Web UI から結び付けた Git の設定に
ビルドを許します。本提案は、この2つのオプションを worker の capability ファイル `worker.yaml` の
`commandExecution` ブロックで置き換えます。このブロックは、設定の信頼の度合い（アップロードされたバンドル、
Web UI から結び付けた Git の設定、運用者が選んだ設定）ごとに1つずつモードを決めます。

信頼の度合いがもっとも低い出どころに対しては、worker がさらに踏み込んで、*名前付きコマンド*だけを
実行させることもできます。名前付きコマンドは、worker の運用者が worker 上に置き、`worker.yaml` に
列挙したスクリプトです。設定はコマンドラインを書く代わりに名前でコマンドを選ぶので、実行される
コードは設定ではなく worker のものになります。

worker は受け付ける出どころを申告し、`serve` はコマンドを宣言したジョブを、そのジョブの出どころを
受け付ける worker に振り分けます。ランは、実行したすべてのコマンドを、実行を許した判断とともに
記録します。運用者は、実行されるべきでなかったコマンドを後から見つけられます。

## 動機

[BE-0090](../BE-0090-uploaded-config-command-execution/BE-0090-uploaded-config-command-execution-ja.md)
は、`serve` がまだ自分でジョブを実行していた時期に、コマンドの方針を `serve` に置きました。
[BE-0449](../BE-0449-server-runs-no-jobs/BE-0449-server-runs-no-jobs-ja.md) 以降、`serve` は
すべてのジョブをキューに積み、`bajutsu worker` が実行します。方針とリスクが、別々のマシンに
分かれています。

- **リスクを負うのは worker です。** 設定のコマンドは worker のホストの上で動き、worker の
  ファイル、ネットワーク、資格情報に触れられます。署名鍵を持つ worker には、使い捨ての Linux
  コンテナより厳しい方針が要ります。サーバー全体で1つの値では、この違いを表せません。
- **サーバーからは worker のホストが見えません。** `sandbox` モードには、コンテナを動かすマシンに
  Docker が必要です。`serve` は、ある worker に Docker があるかを確かめないまま、モードを決めています。
- **worker の運用者は断れません。** worker は実行できるジョブを取り、そのコマンドをサーバーの方針の
  下で実行します。マシンを運用する人には、断るための設定がありません。

2つのオプションは、1つの判断を信頼の度合いではなくコマンドの種類で分けています。Web UI の利用者が
起動後に結び付けた Git の設定
（[BE-0063](../BE-0063-git-config-source/BE-0063-git-config-source-ja.md)）は、運用者が自分で
指定した設定より信頼の度合いが低い扱いです。クロスサイトのリクエストで結び付けられた可能性が
あるからです（[BE-0121](../BE-0121-serve-csrf-host-allowlist/BE-0121-serve-csrf-host-allowlist-ja.md)）。`serve` は、運用者が `--allow-remote-build` を渡さない限り、
その設定のビルドを止めます。ところが、同じ設定のサーバーのコマンドはホスト上でそのまま実行します。
そうした設定が何を実行できるかを知るには、運用者は2つのオプションと2つの文書を読む必要があります。

さらに、記録が残るのは、アップロードされたバンドルのサーバーのコマンドだけです。[BE-0090](../BE-0090-uploaded-config-command-execution/BE-0090-uploaded-config-command-execution-ja.md) はその
判断を manifest の来歴 `uploadExec` に記録しますが、実行した内容のハッシュは残しません。Git や
ローカルの設定のコマンドは、何も記録されません。リポジトリ内のスクリプトが
書き換えられた場合のような意図しないコマンドは、ランの証跡に痕跡を残しません。

本提案が入った後は、次の2つの違いを観察して確かめられます。`worker.yaml` で `uploaded: deny` を
指定した worker は、アップロードされた設定がコマンドを宣言しているジョブを取りません。各ランの
`manifest.json` には、ランが実行または拒否したコマンドを記録します。記録には、出どころ、モード、
実行した内容のハッシュを含めます。

## 詳細設計

### `worker.yaml` の `commandExecution` ブロック

[BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability-ja.md) の worker の capability
ファイルに、省略できるブロックを1つ加えます。

```yaml
version: 1
environment: local
drivers: [playwright]
commandExecution:
  uploaded: sandbox
  remote: sandbox
  operator: allow
```

各キーは設定の出どころを、各値はモードを表します。

| モード | その出どころのコマンドの扱い |
|---|---|
| `allow` | worker のホスト上で実行します。 |
| `sandbox` | worker のホスト上の使い捨ての Docker コンテナで実行します。現在の [BE-0090](../BE-0090-uploaded-config-command-execution/BE-0090-uploaded-config-command-execution-ja.md) の `sandbox` モードと同じです。 |
| `named` | worker が `namedCommands` に列挙した名前付きコマンドだけを、worker のホスト上で実行します。設定が自分で書いたコマンドラインは実行せず、2つのビルドも飛ばします。 |
| `deny` | その出どころのコマンドは実行しません。その出どころの設定が、下の「振り分け」で必要なトークンを加えるコマンドを宣言していれば、worker はそのジョブを取りません。2つのビルドはランの中で実行しません。 |

ブロックやキーを省略すると、デフォルト値の `uploaded: sandbox`、`remote: sandbox`、
`operator: allow` になります。現在の扱いとの違いは、厳しくなる1点だけです。`remote` の設定の
サーバーのコマンドは、ホスト上ではなくコンテナで動くようになります。現在の規則がその設定のビルドを
すでに止めているのと、扱いをそろえるためです。

キーを明示的に `sandbox` にした worker は、起動時に Docker の有無を確かめます。Docker がなければ、
そのキーを示すメッセージを出して終了します。デフォルト値で `sandbox` になった出どころについては、
Docker があるときだけ `command-execution:<source>` を申告します。どちらの場合も、worker が
後で失敗するジョブを取ることはありません。`named` は、運用者が先にスクリプトを置く必要があるので、
どのデフォルト値にも使いません。秘密の情報を持つ worker で信頼の低い設定を動かす運用者は、その
worker で `uploaded: named` と `remote: named` を指定します。

### 名前付きコマンド

`worker.yaml` の `namedCommands` ブロックには、worker の運用者が保証するコマンドを列挙します。

```yaml
commandExecution:
  uploaded: named
  remote: named
  operator: allow
namedCommands:
  seed-users:
    path: /opt/bajutsu/hooks/seed-users.sh   # worker 上のファイル。バンドルやチェックアウトの外に置く
    env: [SEED_COUNT]                        # 設定がこのコマンドに渡してよい環境変数
```

設定は、姉妹提案が定めるフックのエントリの `use` フィールドで、名前付きコマンドを名前で指します。
次の規則によって、何が実行されるかを設定から操れないようにします。

- **コードは worker のものです**：`path` は worker 上の絶対パスです。設定のディレクトリ内を指す
  パスを拒否するので、バンドルがファイルを差し替えられません。
- **コマンドラインを渡せません**：設定から引数を足す手段がありません。Bajutsu は、シェルを介さずに `path` を
  直接実行します。
- **渡せるのは列挙した環境変数だけです**：設定が指定できるのは `env` に挙げた変数だけです。
  Bajutsu は `BAJUTSU_OUTPUT` などの文脈を表す変数を加え、設定からはそれ以外を何も渡しません。
- **ローダーに関わる変数は列挙できません**：`PATH`、`LD_*`、`DYLD_*`、`NODE_OPTIONS`、
  `PYTHONPATH` のように、プロセスがコードを読み込む方法を変える変数を `env` に挙げると、
  `worker.yaml` の検証で失敗します。

名前付きコマンドは、コードが運用者自身のものなので、`deny` 以外のどのモードでも worker のホスト上で
実行します。出力ファイル、`${hooks.<name>.<key>}` トークン、ログは、ほかのフックのエントリと
同じく使えます。

### 統制の対象になるコマンド

このブロックは、Bajutsu に実行させる目的で設定が宣言するコマンドを、すべて統制します。

| コマンド | `allow` | `sandbox` | `named` | `deny` |
|---|---|---|---|---|
| `services.server.cmd` | ホスト上で実行します | 現在と同じくコンテナで実行します | 実行しません | 実行しません |
| `subject.build` | バイナリがないとき、ホスト上で実行します | 実行しません | 実行しません | 実行しません |
| `driver.runner.build` | ランナーがないとき、ホスト上で実行します | 実行しません | 実行しません | 実行しません |
| `use` を持つフックのエントリ | ホスト上で実行します | ホスト上で実行します | ホスト上で実行します | 実行しません |

`sandbox` でどちらのビルドも実行しないのは、iOS のビルドに macOS のツールチェインが必要で、
Linux のコンテナにはないからです。この扱いは、
[BE-0073](../BE-0073-serve-zip-bundle-upload/BE-0073-serve-zip-bundle-upload-ja.md) が
アップロードに適用している規則とも一致します。アップロードされたバンドルは、ビルド済みのバイナリを
同梱しているからです。バイナリがないランは失敗し、ビルドを止めたモードを示します。

姉妹提案は「ターゲット設定から、ランと各シナリオの前後に外部コマンドを実行する」です。
姉妹提案は `targets.<name>.hooks` に4つのフックのリストを加え、`services.server` を削除します。姉妹提案が
入った後は、上の表の `services.server.cmd` の位置に、`cmd` を持つフックのエントリが入ります。
それまでは名前でコマンドを指す設定がないので、`use` の行は姉妹提案が入ってから効きます。

### 設定の出どころ

`serve` は、各ジョブに、そのジョブが実行する設定の出どころを示すラベルを付けます。

| 出どころ | 設定の出元 |
|---|---|
| `uploaded` | ブラウザの利用者がアップロードしたバンドル（[BE-0073](../BE-0073-serve-zip-bundle-upload/BE-0073-serve-zip-bundle-upload-ja.md)） |
| `remote` | `serve` の起動後に Web UI の利用者が結び付けた、Git リポジトリと ref（[BE-0063](../BE-0063-git-config-source/BE-0063-git-config-source-ja.md)、[BE-0121](../BE-0121-serve-csrf-host-allowlist/BE-0121-serve-csrf-host-allowlist-ja.md)） |
| `operator` | 運用者自身が選んだ設定。`serve` の起動時の設定（ローカルでも Git でも）や、端末や CI のランが指定した設定です。 |

ラベルは、現在の `upload_exec` フィールドに代わってジョブの intent に載ります。設定の側から自分の
ラベルを指定する手段はありません。端末や CI から始めた `bajutsu run` は、設定に `operator`
を付けます。ランを始めた人が設定を選んだからです。worker は、起動するコマンド（`run`、`record`、
`crawl`）に、`--upload-exec` に代わるオプションでジョブのラベルを渡します。ラベルを受け取った
コマンドは、自分で決めずにそのラベルを使います。worker は自分の `worker.yaml` も3つのコマンドに
渡します。そのため、ランの中での確認は、worker が申告したのと同じ `commandExecution` ブロックを読みます。

### 振り分け

worker は、受け付ける出どころごとに capability のトークンを1つ申告します。モードが `deny` でない
出どころについて、`command-execution:uploaded`、`command-execution:remote`、`command-execution:operator` を申告します。`serve` は、
統制の対象になるコマンドを1つ以上宣言した設定のジョブについて、必要なトークンの集合に
`command-execution:<source>` を加えます。
[BE-0166](../BE-0166-capability-routed-queues/BE-0166-capability-routed-queues-ja.md) の振り分けは、
必要なトークンがすべてそろっているかを確かめる部分集合の判定です。そのため、コマンドを宣言した
ジョブは、その出どころを受け付ける worker にだけ届きます。

名前付きコマンドのために、トークンを2種類加えます。worker は、モードが `deny` でない出どころごとに
`named-execution:<source>` を、`namedCommands` の各エントリについて `named-command:<name>` を申告します。
名前付きコマンドを使う設定のジョブは、`named-execution:<source>` と、使う名前ごとの `named-command:<name>` を
必要とします。名前付きコマンドだけを使うジョブは、そのスクリプトを置いた `named` の worker に
届きます。

`command-execution:`、`named-execution:`、`named-command:` は予約済みのルーティング接頭辞に加わります。そのため、
worker が手で書いたトークンの上書きで、`commandExecution` ブロックが `deny` にした出どころを申告できません。接続中のどの worker とも合わないジョブは
待ち続け、利用できる worker がないという既存の通知が付きます。

worker を `serve` より先に更新します。本提案より前の worker は `command-execution:` のトークンを申告しないので、
統制の対象になるコマンドを宣言したジョブを取りません。そうしたジョブは、更新済みの worker が
接続するまで待ちます。古い worker に振り分けるのは危険です。新しい `serve` は `--upload-exec` を
渡さないので、古い worker はアップロードされたコマンドをホスト上でそのまま実行してしまいます。

`subject.build` と `driver.runner.build` は、必要なトークンを加えません。worker がビルド済みの
バイナリやランナーをすでに持っているかを、
`serve` は知り得ないからです。ビルドするかどうかは、上の表に従って worker がランの中で決めます。

### ランの中での確認

`bajutsu run` は、デバイスの作業より前に、読み込んだ `worker.yaml` に照らして方針をもう一度
確かめます。方針が拒否するコマンドがあれば、ランは終了コード2で失敗します。
方針が拒否するのは、`named` か `deny` の下で設定が直接書いたコマンドライン（`services.server.cmd` と、
`cmd` を持つフックのエントリ）と、`deny` の下で `use` を持つフックのエントリです。モードが実行しない
ビルドは、上の表のとおり飛ばすだけです。バイナリがすでにあるランはそのまま進み、バイナリがないランは
モードを示して失敗します。
メッセージは、コマンド、出どころ、モードを示します。この2度目の確認は、`serve` を通さずに始めた
ランと、申告がファイルとずれた worker の両方を受け止めます。
ランは、拒否したエントリを含む `manifest.json` を書いてから終了します。

端末や CI から始めたランは、`--worker-config` オプションが指定する `worker.yaml` を読みます。
オプションがなければ、同梱のデフォルトを読みます。これは現在の `run` と同じ動きです
（[BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability-ja.md)）。worker のファイルを
ディスク上で探すことはしません。同梱のデフォルトは `operator: allow` なので、通常のローカルのランは
これまでどおり動きます。あるマシンの CLI のランに厳しい方針をかけたい運用者は、そのマシンの
ファイルを `--worker-config` で渡します。

### コマンドの記録

各ランは、`manifest.json` に `commandExecutions` のリストを加えます。各エントリは、ランが出会った統制対象の
コマンドを1つずつ記録します。

| フィールド | 意味 |
|---|---|
| `field` | 設定がコマンドを宣言した場所（`services.server.cmd` など） |
| `cmd` | 宣言どおりのコマンドライン。`${secrets.*}` の値はマスクします。 |
| `source`、`mode` | 設定の出どころと、適用したモード |
| `decision` | `ran`、`sandboxed`、`refused` のいずれか |
| `exitCode` | 実行した場合の終了コード |
| `sha256` | コマンドラインのハッシュ。実行ファイルが設定のディレクトリ内にあるか、名前付きコマンドの `path` であれば、そのファイルのハッシュも記録します。 |

レポートは、このリストをランのほかの来歴と並べて示します。コマンドラインが同じでも、2つのランの
あいだでスクリプトが書き換えられていれば、ハッシュの違いとして表れます。このリストは、来歴の `uploadExec` を置き換えます。

### `--upload-exec` と `--allow-remote-build` の削除

次の4つは削除します。

- `serve --upload-exec` と `$BAJUTSU_UPLOAD_EXEC`
- `serve --allow-remote-build` と `$BAJUTSU_ALLOW_REMOTE_BUILD`

どれかを受け取った `serve` は起動を拒み、メッセージは
`worker.yaml` の `commandExecution` ブロックを示します。`--allow-remote-build` を渡していた運用者は、
代わりに worker で `remote: allow` を指定します。
`serve --emit-launchagent` が出力する launchd の plist も、`--upload-exec` を渡さなくなります。
`serve` がランに渡していた `run`、`record`、`crawl` の `--upload-exec` オプションも、あわせて
削除します。

`reuse` モードは引き継ぎません。`reuse` の下では、アップロードされた `services.server.cmd` は
実行されず、ランは準備完了の URL にすでに応答しているサーバーを使っていました。姉妹提案のフックは
その URL を廃止するので、URL を前提にしたモードには確かめるものが残りません。`reuse` を使っていた
運用者は、`sandbox` か `deny` を選びます。なお、`deny` は、設定がサーバーのコマンドを宣言している
ランを失敗させます。現在の `deny` は、準備完了の URL にすでに応答しているサーバーがあれば、
ランをそのまま続けます。この点で挙動が変わります。

### 移行

- `bajutsu/common/capability/` は、`commandExecution` ブロックを読み、検証し、申告します。
- `bajutsu/serve/server/worker_job.py` と `bajutsu/serve/commands.py` は、`upload_exec` に代えて
  出どころのラベルを運びます。
- `bajutsu/common/runner/launch_server.py` と `sandbox.py` は、ランの方針の確認からモードを
  受け取ります。`--upload-exec` オプションからは受け取りません。
- `bajutsu/serve/operations/dispatch.py` は、`_build_trusted` による判断をやめます。その判断は
  worker の方針が受け持ちます。`Job.withhold_runner_build` と、それをランに運ぶ環境変数も、
  あわせて削除します。
- `docs/self-hosting.md`（「Remote-config command execution ([BE-0121](../BE-0121-serve-csrf-host-allowlist/BE-0121-serve-csrf-host-allowlist-ja.md))」の節を含みます）、
  `docs/cli.md`、`docs/drivers.md`、`DESIGN.md`、`docs/architecture.md` を、振る舞いの変更に
  あわせて日本語版とともに更新します。

### プライムディレクティブとの関係

- **AI は判定しません。** 方針は worker 上の表の参照であり、振り分け、ラン、ゲートのどれにも
  大規模言語モデル（LLM）の呼び出しは入りません。
- **決定性を優先します。** ファイル、出どころ、コマンドが同じなら、判断も常に同じです。
- **アプリに依存しません。** 方針はマシンの運用者が持つ `worker.yaml` に置き、アプリの設定は
  変わりません。

## 検討した代替案

- **方針を `serve` に残す**：採りません。`serve` はジョブを実行せず、worker のホストも見えず、
  worker の運用者に断る手段を与えません。
- **両方に置き、厳しいほうを採る**：採りません。サーバー全体の上限があると方針の置き場所が2つになり、
  片方だけを読んだ運用者には、実際に効くモードがわかりません。
- **コマンドのパスの許可リスト**：採りません。パスはファイルの中身を保証しません。バンドルは、
  許可された名前で有害なスクリプトを同梱できます。`node` や `sh` のようなインタプリタを許可すると、
  引数が指す内容を何でも実行します。名前付きコマンドは許可リストの考え方を残しつつ、worker が
  所有するファイルを列挙するので、この2つの穴を塞げます。
- **コマンドの実行を名前付きコマンドに限る**：採りません。運用者が選んだ設定は現在も信頼されており、
  すべてのスクリプトをすべての worker に置くよう求めると、日常の開発が遅くなります。`named` モードは、
  運用者が選んだ出どころにだけ適用します。
- **承認済みハッシュの許可リスト**：見送ります。書き換えられたスクリプトの実行は止められますが、
  新しいハッシュを誰かが確認して承認する流れが必要です。上のコマンドの記録が、その流れの出発点となる
  ハッシュを用意します。
- **`reuse` モードを残す**：採りません。`reuse` が前提とする準備完了の URL は、姉妹提案のフックで
  Bajutsu からなくなります。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] `worker.yaml`：`commandExecution` ブロック、デフォルト値、検証、起動時の Docker の確認。
- [x] 出どころのラベル：`upload_exec` に代えて `uploaded` / `remote` / `operator` をジョブの intent で運び、ラベルを運ぶオプションで、worker の `worker.yaml` とともに `run`・`record`・`crawl` に渡し、CLI のランにもラベルを付ける。
- [x] 名前付きコマンド：`named` モード、`namedCommands` ブロックとその検証、名前付きコマンドの実行。
  - `named` モード、ブロック、その検証、そしてスクリプトを実行する前にランナーが呼ぶ解決処理（`resolve_named_command`）は、この項目で入りました。フックのエントリの `use` フィールドは [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md) が加えます。それまでは名前付きコマンドを指定できる config がないため、解決したスクリプトを実行するのは [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md) のフックの実行部です。
- [x] 振り分け：`command-execution:<source>`、`named-execution:<source>`、`named-command:<name>` のトークンを申告し、コマンドを宣言したジョブに必要なトークンを加える。
  - worker は 3 種類のトークンをすべて申告します。config が `services.server.cmd` を宣言したジョブは `command-execution:<source>` を必要とします。ジョブ側の `named-execution:` と `named-command:` の要件は、[BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md) の `use` フィールドを待ちます。それまでは、名前付きコマンドを指定する config がないためです。worker が `command-execution:<source>` を申告するのは、直接書いたコマンドラインを実行するモード（`allow`、または Docker がある場合の `sandbox`）の出どころに限ります。`named` の出どころには申告しません。拒否するジョブを借り受けないようにするためです。
- [x] ランの中での確認：モードが実行しないコマンド（`named` か `deny` の下で直接書いたコマンドライン、`deny` の下の `use` のエントリ）を、デバイスの作業より前に拒否し、モードが実行しないビルドを飛ばす。
- [x] コマンドの記録：`manifest.json` の `commandExecutions` のリストと、レポートでの表示。
- [x] `serve --upload-exec`、`$BAJUTSU_UPLOAD_EXEC`、`serve --allow-remote-build`、`$BAJUTSU_ALLOW_REMOTE_BUILD`、`run`・`record`・`crawl` の `--upload-exec` オプションを削除する。
- [x] ドキュメント、`DESIGN.md`、`docs/architecture.md` を両言語で更新する。

ログ：

- 2026-11-20 — 8 つの単位をまとめて実装しました（[#2494](https://github.com/bajutsu-e2e/bajutsu/pull/2494)）。
  - `worker.yaml` に `commandExecution` と `namedCommands` を加えました。worker は受け付ける出どころを申告し、`services.server.cmd` を宣言した config のジョブは、その出どころのコマンドを実行する worker にだけ振り分けられます。
  - `serve` は各ジョブに `uploaded`・`remote`・`operator` のラベルを付けます。worker はラベルと自身の `worker.yaml` を、起動する `run`・`record`・`crawl` に渡し、ラン前のビルドも自身で判断します。
  - ランはデバイスの作業より前にポリシーを確認します。`named` か `deny` の下では、サーバーがすでに応答していても、直接書いたサーバーコマンドを拒否します。実行または拒否したコマンドは、すべて `manifest.json` の `commandExecutions` に記録し、レポートにも表示します。
  - `serve --upload-exec`、`--allow-remote-build`、それぞれの環境変数、`run`・`record`・`crawl` の `--upload-exec` オプション、`BAJUTSU_WITHHOLD_RUNNER_BUILD` を削除しました。削除したオプションを渡すと、`serve` は名前を挙げて起動を拒否します。
  - 信頼できない出どころのビルドは `governed_build` で運び、従来の `withhold_runner_build` フラグも引き続き送ります。そのため、この項目より前の worker がそのビルドを実行することはありません。

## 参考

- [BE-0063](../BE-0063-git-config-source/BE-0063-git-config-source-ja.md)：Git リポジトリからの設定の
  読み込み。
- [BE-0073](../BE-0073-serve-zip-bundle-upload/BE-0073-serve-zip-bundle-upload-ja.md)：アップロード
  されたバンドル。その `build` は実行しません。
- [BE-0090](../BE-0090-uploaded-config-command-execution/BE-0090-uploaded-config-command-execution-ja.md)：
  本提案が置き換える `serve --upload-exec` の方針。
- [BE-0121](../BE-0121-serve-csrf-host-allowlist/BE-0121-serve-csrf-host-allowlist-ja.md)：Web UI から結び付けた Git の設定の信頼の扱いと、本提案が置き換える
  `--allow-remote-build`。
- [BE-0166](../BE-0166-capability-routed-queues/BE-0166-capability-routed-queues-ja.md)：capability の
  トークンによるジョブの振り分け。
- [BE-0449](../BE-0449-server-runs-no-jobs/BE-0449-server-runs-no-jobs-ja.md)：`serve` はすべての
  ジョブをキューに積み、worker が実行します。
- [BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability-ja.md)：worker の capability
  ファイル。
- `bajutsu/common/runner/launch_server.py` と
  [`sandbox.py`](../../bajutsu/common/runner/sandbox.py)：現在の統制されたサーバーの起動。
- [`bajutsu/serve/server/worker_job.py`](../../bajutsu/serve/server/worker_job.py)：worker がジョブの
  intent からランのコマンドを組み立てる箇所。
